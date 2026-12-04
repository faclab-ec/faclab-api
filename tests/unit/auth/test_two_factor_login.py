"""A company's login with the second factor (S9.5): the password answers a
challenge, and the code (or the enrollment) ends the login."""

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest

from src.auth.app.commands.login import (
    LoginCommand,
    LoginCommandHandler,
    LoginCompletion,
)
from src.auth.app.commands.two_factor_login import (
    EnrollTwoFactorLoginCommand,
    EnrollTwoFactorLoginCommandHandler,
    StartTwoFactorEnrollmentCommand,
    StartTwoFactorEnrollmentCommandHandler,
    VerifyTwoFactorLoginCommand,
    VerifyTwoFactorLoginCommandHandler,
)
from src.auth.app.services.token_service import (
    SelectionToken,
    TokenPair,
    TwoFactorClaims,
    TwoFactorToken,
)
from src.auth.domain.entities import (
    AuthSession,
    LoginFailure,
    LoginLockoutPolicy,
    Role,
    SessionPolicy,
    User,
)
from src.auth.domain.exceptions import (
    InvalidTokenError,
    InvalidTwoFactorCodeError,
    LoginFailedError,
)
from src.auth.domain.two_factor import TwoFactorContext, TwoFactorPolicy, TwoFactorStep
from src.tenancy.app.types import TenantAccess
from src.tenancy.domain.entities import Membership, Tenant
from tests.login_failures import InMemoryLoginFailures
from tests.two_factor import enabled_factor, totp_code, two_factor_service

LOCKOUT = LoginLockoutPolicy(
    max_failures_per_user=3,
    max_failures_per_ip=5,
    window=timedelta(minutes=15),
    lockout=timedelta(minutes=15),
)


def _access(role: Role = Role.ADMIN, ruc: str = "1799999990001") -> TenantAccess:
    tenant = Tenant(ruc=ruc, legal_name=f"Empresa {ruc}")
    return TenantAccess(
        tenant=tenant,
        membership=Membership(tenant_id=tenant.id, user_id=1, role=role, id=5),
    )


class Login:
    """The two steps of the login over one set of fakes"""

    def __init__(
        self,
        accesses: list[TenantAccess] | None = None,
        policy: TwoFactorPolicy | None = None,
        **user: Any,
    ):
        self.user = User(
            id=1,
            username="ana",
            email="ana@example.com",
            password_hash="h",
            **user,
        )
        self.users = MagicMock()
        self.users.get_by_username.return_value = self.user
        self.users.get_by_id.return_value = self.user
        self.users.update.side_effect = lambda u: u
        self.hasher = MagicMock()
        self.hasher.verify_and_update.return_value = (True, None)
        self.sessions = MagicMock()
        self.sessions.create.side_effect = lambda s: AuthSession(
            id=42,
            user_id=s.user_id,
            tenant_id=s.tenant_id,
            expires_at=s.expires_at,
            refresh_jti=s.refresh_jti,
        )
        self.memberships = MagicMock()
        self.memberships.active_accesses.return_value = (
            accesses if accesses is not None else [_access()]
        )
        self.memberships.branch_ids.return_value = []
        self.tokens = MagicMock()
        self.tokens.refresh_ttl_seconds = 604800
        self.tokens.issue_pair.return_value = TokenPair(
            access_token="a", refresh_token="r", expires_in=900
        )
        self.tokens.issue_selection.return_value = SelectionToken(
            token="s", expires_in=300
        )
        self.tokens.issue_two_factor.side_effect = lambda user, *, context, step: (
            TwoFactorToken(token=f"2fa-{step}", expires_in=300, step=step)
        )
        self.tokens.decode_two_factor.side_effect = self._decode
        self.publisher = MagicMock()
        self.failures = InMemoryLoginFailures()
        self.policy = policy if policy is not None else TwoFactorPolicy()
        self.two_factor = two_factor_service(
            self.failures, LOCKOUT, policy=self.policy, memberships=self.memberships
        )
        self.completion = LoginCompletion(
            self.users,
            self.sessions,
            self.failures,
            self.memberships,
            SessionPolicy(),
            self.tokens,
            self.publisher,
        )

    def _decode(self, token: str, *, context: TwoFactorContext) -> TwoFactorClaims:
        assert context is TwoFactorContext.COMPANY
        if not token.startswith("2fa-"):
            raise InvalidTokenError("invalid token")
        return TwoFactorClaims(
            sub=1, username="ana", context=context, step=TwoFactorStep(token[4:])
        )

    def password(self, ip: str = "1.2.3.4"):
        handler = LoginCommandHandler(
            self.users,
            self.failures,
            self.memberships,
            LOCKOUT,
            self.hasher,
            self.tokens,
            self.policy,
            self.two_factor,
            self.completion,
        )
        return handler.handle(
            LoginCommand(username="ana", password="pw", ip_address=ip)
        )

    def code(self, token: str, code: str | None = None, recovery: str | None = None):
        handler = VerifyTwoFactorLoginCommandHandler(
            self.users, self.tokens, self.two_factor, self.completion
        )
        return handler.handle(
            VerifyTwoFactorLoginCommand(
                token=token, code=code, recovery_code=recovery, ip_address="1.2.3.4"
            )
        )

    def setup(self, token: str):
        handler = StartTwoFactorEnrollmentCommandHandler(
            self.users, self.tokens, self.two_factor
        )
        return handler.handle(StartTwoFactorEnrollmentCommand(token=token))

    def enroll(self, token: str, code: str):
        handler = EnrollTwoFactorLoginCommandHandler(
            self.users, self.tokens, self.two_factor, self.completion
        )
        return handler.handle(EnrollTwoFactorLoginCommand(token=token, code=code))


def test_an_admin_without_it_is_asked_to_enroll_and_gets_no_session():
    login = Login()

    result = login.password()

    assert result.two_factor is not None
    assert result.two_factor.step is TwoFactorStep.ENROLL
    assert result.session is None and result.selection is None
    login.sessions.create.assert_not_called()
    login.publisher.publish.assert_not_called()


def test_the_enrollment_ends_the_login_with_the_recovery_codes():
    login = Login()
    token = login.password().two_factor.token

    setup = login.setup(token)
    enrolled = login.enroll(token, totp_code(setup.secret))

    assert len(enrolled.recovery_codes) == 10
    assert enrolled.login.session is not None
    login.sessions.create.assert_called_once()
    factor = login.two_factor.get(1)
    assert factor is not None and factor.is_enabled


def test_with_the_factor_on_the_login_asks_for_a_code_and_opens_the_session():
    login = Login()
    secret = enabled_factor(login.two_factor, 1)

    challenge = login.password().two_factor
    assert challenge.step is TwoFactorStep.VERIFY
    result = login.code(challenge.token, code=totp_code(secret))

    assert result.session is not None
    assert result.session.pair.access_token == "a"


def test_a_user_with_several_tenants_chooses_after_the_code():
    login = Login(accesses=[_access(), _access(Role.VIEWER, "0999999999001")])
    secret = enabled_factor(login.two_factor, 1)

    result = login.code(login.password().two_factor.token, code=totp_code(secret))

    assert result.selection is not None and len(result.tenants) == 2


def test_a_recovery_code_ends_the_login_too():
    login = Login()
    enabled_factor(login.two_factor, 1)
    [code, *_] = login.two_factor.new_recovery_codes(1)

    result = login.code(login.password().two_factor.token, recovery=code)

    assert result.session is not None


def test_a_wrong_code_is_a_failure_and_the_password_does_not_clear_it():
    login = Login()
    enabled_factor(login.two_factor, 1)
    login.failures.add(LoginFailure(username="ana", attempted_at=datetime.now()))

    token = login.password().two_factor.token
    with pytest.raises(InvalidTwoFactorCodeError):
        login.code(token, code="000000")

    # The right password alone wiped nothing: the earlier failure and the code's
    assert len(login.failures.failures) == 2


def test_the_full_login_clears_the_failures():
    login = Login()
    secret = enabled_factor(login.two_factor, 1)
    token = login.password().two_factor.token
    with pytest.raises(InvalidTwoFactorCodeError):
        login.code(token, code="000000")

    login.code(token, code=totp_code(secret))

    assert login.failures.failures == []


def test_a_cashier_who_turned_it_on_is_asked_for_it_too():
    login = Login(accesses=[_access(Role.CASHIER)])
    enabled_factor(login.two_factor, 1)

    assert login.password().two_factor.step is TwoFactorStep.VERIFY


def test_a_cashier_without_it_logs_in_with_the_password():
    login = Login(accesses=[_access(Role.CASHIER)])

    result = login.password()

    assert result.two_factor is None and result.session is not None


def test_switched_off_the_password_is_enough():
    login = Login(policy=TwoFactorPolicy(enabled=False))
    enabled_factor(login.two_factor, 1)

    assert login.password().session is not None


def test_a_wrong_password_never_reaches_the_second_factor():
    login = Login()
    login.hasher.verify_and_update.return_value = (False, None)

    with pytest.raises(LoginFailedError):
        login.password()
    login.tokens.issue_two_factor.assert_not_called()


def test_the_rehash_is_saved_before_the_challenge():
    login = Login()
    login.hasher.verify_and_update.return_value = (True, "$bcrypt-sha256$new")

    login.password()

    [user] = login.users.update.call_args.args
    assert user.password_hash == "$bcrypt-sha256$new"


def test_each_token_is_good_for_its_own_step():
    login = Login()
    secret = enabled_factor(login.two_factor, 1)

    with pytest.raises(InvalidTokenError):
        login.setup("2fa-verify")
    with pytest.raises(InvalidTokenError):
        login.enroll("2fa-verify", totp_code(secret))
    with pytest.raises(InvalidTokenError):
        login.code("2fa-enroll", code=totp_code(secret))


def test_a_factor_reset_after_the_password_restarts_the_login():
    login = Login()
    enabled_factor(login.two_factor, 1)
    token = login.password().two_factor.token
    login.two_factor.remove(1)

    with pytest.raises(InvalidTokenError):
        login.code(token, code="123456")


def test_a_user_deactivated_after_the_password_gets_no_session():
    login = Login()
    secret = enabled_factor(login.two_factor, 1)
    token = login.password().two_factor.token
    login.user.is_active = False

    with pytest.raises(InvalidTokenError):
        login.code(token, code=totp_code(secret))
