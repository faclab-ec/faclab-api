"""The second factor of a user (S9.5): setup, codes once, recovery codes once,
and wrong codes counted toward the login lockout."""

from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

from src.auth.domain.entities import LoginFailure, LoginLockoutPolicy, Role, User
from src.auth.domain.exceptions import (
    InvalidTwoFactorCodeError,
    LoginLockedError,
    TwoFactorAlreadyEnabledError,
    TwoFactorNotEnabledError,
    TwoFactorSetupRequiredError,
)
from src.auth.domain.two_factor import TwoFactorPolicy
from src.tenancy.app.types import TenantAccess
from src.tenancy.domain.entities import Membership, Tenant
from tests.login_failures import InMemoryLoginFailures
from tests.operators import FakePlatformOperators
from tests.two_factor import (
    InMemoryTwoFactors,
    enabled_factor,
    totp_code,
    two_factor_service,
)

LOCKOUT = LoginLockoutPolicy(
    max_failures_per_user=3,
    max_failures_per_ip=5,
    window=timedelta(minutes=15),
    lockout=timedelta(minutes=15),
)
USER = User(id=1, username="ana", email="ana@example.com", password_hash="h")


def _service(**kwargs):
    failures = InMemoryLoginFailures()
    return two_factor_service(failures, LOCKOUT, **kwargs), failures


def test_the_setup_keeps_the_seed_encrypted_and_pending():
    service, _ = _service()

    setup = service.start(USER)

    factor = service.repo.get(1)
    assert factor is not None and not factor.is_enabled
    assert setup.secret not in factor.secret_ciphertext
    assert service.box.open(factor.secret_ciphertext) == setup.secret
    assert setup.otpauth_uri.startswith("otpauth://totp/Faclab:ana?")
    assert setup.qr_svg.startswith("data:image/svg+xml")


def test_a_new_setup_replaces_the_pending_one():
    service, _ = _service()
    first = service.start(USER)

    second = service.start(USER)

    assert first.secret != second.secret
    assert service.box.open(service.repo.get(1).secret_ciphertext) == second.secret


def test_a_code_turns_it_on_and_gives_ten_recovery_codes():
    service, _ = _service()
    setup = service.start(USER)

    codes = service.confirm(USER, totp_code(setup.secret), ip_address="1.2.3.4")

    assert len(codes) == 10
    factor = service.repo.get(1)
    assert factor.is_enabled and factor.last_used_step is not None
    assert service.status(1).recovery_codes_left == 10


def test_a_wrong_code_does_not_turn_it_on_and_is_a_failure():
    service, failures = _service()
    setup = service.start(USER)

    with pytest.raises(InvalidTwoFactorCodeError) as exc:
        service.confirm(USER, totp_code(setup.secret, offset=5), ip_address="1.2.3.4")

    assert exc.value.commit_transaction
    assert not service.repo.get(1).is_enabled
    [failure] = failures.failures
    assert (failure.username, failure.ip_address) == ("ana", "1.2.3.4")


def test_turning_on_needs_a_setup_and_happens_once():
    service, _ = _service()
    with pytest.raises(TwoFactorSetupRequiredError):
        service.confirm(USER, "123456", ip_address=None)

    secret = enabled_factor(service, 1)
    with pytest.raises(TwoFactorAlreadyEnabledError):
        service.confirm(USER, totp_code(secret), ip_address=None)
    with pytest.raises(TwoFactorAlreadyEnabledError):
        service.start(USER)


def test_a_code_works_once():
    service, failures = _service()
    secret = enabled_factor(service, 1)
    code = totp_code(secret)

    service.verify(USER, code=code)
    with pytest.raises(InvalidTwoFactorCodeError):
        service.verify(USER, code=code)

    assert len(failures.failures) == 1


def test_an_older_code_after_a_newer_one_is_refused():
    service, _ = _service()
    secret = enabled_factor(service, 1)

    service.verify(USER, code=totp_code(secret))
    with pytest.raises(InvalidTwoFactorCodeError):
        service.verify(USER, code=totp_code(secret, offset=-1))


def test_an_expired_code_is_refused():
    service, _ = _service()
    secret = enabled_factor(service, 1)

    with pytest.raises(InvalidTwoFactorCodeError):
        service.verify(USER, code=totp_code(secret, offset=-2))


def test_the_previous_step_is_still_accepted_for_the_phones_clock(monkeypatch):
    # A fixed clock: a step that ends between the code and the check would
    # make it two steps old
    now = 1_800_000_015.0
    monkeypatch.setattr("src.auth.infra.two_factor_codes.time.time", lambda: now)
    service, _ = _service()
    secret = enabled_factor(service, 1)

    service.verify(USER, code=totp_code(secret, offset=-1, at=now))


def test_a_recovery_code_works_once():
    service, _ = _service()
    enabled_factor(service, 1)
    codes = service.new_recovery_codes(1)

    service.verify(USER, recovery_code=codes[0].upper())
    with pytest.raises(InvalidTwoFactorCodeError):
        service.verify(USER, recovery_code=codes[0])

    assert service.status(1).recovery_codes_left == 9


def test_new_recovery_codes_replace_the_old_ones():
    service, _ = _service()
    enabled_factor(service, 1)
    old = service.new_recovery_codes(1)
    service.new_recovery_codes(1)

    with pytest.raises(InvalidTwoFactorCodeError):
        service.verify(USER, recovery_code=old[0])


def test_without_a_factor_on_there_is_nothing_to_verify():
    service, failures = _service()
    with pytest.raises(TwoFactorNotEnabledError):
        service.verify(USER, code="123456")

    service.start(USER)
    with pytest.raises(TwoFactorNotEnabledError):
        service.verify(USER, code="123456")
    assert failures.failures == []


def test_nothing_sent_is_a_wrong_code():
    service, failures = _service()
    enabled_factor(service, 1)

    with pytest.raises(InvalidTwoFactorCodeError):
        service.verify(USER)
    assert len(failures.failures) == 1


def test_wrong_codes_lock_the_user_and_then_not_even_the_right_one_works():
    service, failures = _service()
    secret = enabled_factor(service, 1)
    for _ in range(3):
        with pytest.raises(InvalidTwoFactorCodeError):
            service.verify(USER, code="000000", ip_address="1.2.3.4")

    with pytest.raises(LoginLockedError):
        service.verify(USER, code=totp_code(secret), ip_address="1.2.3.4")
    assert len(failures.failures) == 3
    assert service.repo.get(1).last_used_step is None


def test_wrong_passwords_and_codes_add_up():
    service, failures = _service()
    enabled_factor(service, 1)
    for _ in range(2):
        failures.add(LoginFailure(username="ana", attempted_at=datetime.now()))

    with pytest.raises(InvalidTwoFactorCodeError):
        service.verify(USER, code="000000")
    with pytest.raises(LoginLockedError):
        service.verify(USER, code="000000")


def test_removing_it_takes_the_recovery_codes_too():
    repo = InMemoryTwoFactors()
    service, _ = _service(repo=repo)
    enabled_factor(service, 1)
    service.new_recovery_codes(1)

    assert service.remove(1)
    assert repo.get(1) is None and repo.unused_count(1) == 0
    assert not service.remove(1)


def _accesses(*roles: Role):
    tenant = Tenant(ruc="1799999990001", legal_name="Empresa")
    return [
        TenantAccess(
            tenant=tenant,
            membership=Membership(tenant_id=tenant.id, user_id=1, role=role),
        )
        for role in roles
    ]


def test_it_is_required_of_an_admin_in_any_active_tenant():
    memberships = MagicMock()
    memberships.active_accesses.return_value = _accesses(Role.CASHIER, Role.ADMIN)
    service, _ = _service(memberships=memberships)

    assert service.required(1)
    assert not service.required(1, roles=[Role.CASHIER])
    assert service.status(1).required


def test_it_is_required_of_an_active_operator_only():
    memberships = MagicMock()
    memberships.active_accesses.return_value = []
    active, _ = _service(memberships=memberships, operators=FakePlatformOperators(1))
    inactive, _ = _service(
        memberships=memberships, operators=FakePlatformOperators(inactive=(1,))
    )

    assert active.required(1)
    assert not inactive.required(1)


def test_switched_off_nobody_must_have_it():
    memberships = MagicMock()
    memberships.active_accesses.return_value = _accesses(Role.ADMIN)
    service, _ = _service(
        memberships=memberships,
        operators=FakePlatformOperators(1),
        policy=TwoFactorPolicy(enabled=False),
    )

    assert not service.required(1)
