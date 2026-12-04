"""Who must have the second factor and what the login asks after the
password (S9.5)."""

from datetime import datetime

import pytest

from src.auth.domain.entities import Role
from src.auth.domain.two_factor import TwoFactor, TwoFactorPolicy, TwoFactorStep

ENABLED = TwoFactor(user_id=1, secret_ciphertext="x", enabled_at=datetime(2026, 1, 1))
PENDING = TwoFactor(user_id=1, secret_ciphertext="x")


def test_an_admin_anywhere_must_have_it():
    policy = TwoFactorPolicy()

    assert policy.required([Role.CASHIER, Role.ADMIN])
    assert not policy.required([Role.CASHIER, Role.VIEWER])


def test_a_platform_operator_must_have_it_whatever_the_roles():
    assert TwoFactorPolicy().required([], operator=True)
    assert TwoFactorPolicy(required_roles=frozenset()).required([], operator=True)


def test_the_required_roles_are_configurable():
    policy = TwoFactorPolicy(required_roles=frozenset({Role.ADMIN, Role.MANAGER}))

    assert policy.required([Role.MANAGER])
    assert not TwoFactorPolicy(required_roles=frozenset()).required([Role.ADMIN])


def test_switched_off_nothing_is_required_nor_asked():
    policy = TwoFactorPolicy(enabled=False)

    assert not policy.required([Role.ADMIN], operator=True)
    assert policy.asks(ENABLED, required=True) is None


@pytest.mark.parametrize(
    ("factor", "required", "step"),
    [
        (ENABLED, True, TwoFactorStep.VERIFY),
        # Turned on by choice: asked although not required
        (ENABLED, False, TwoFactorStep.VERIFY),
        (PENDING, True, TwoFactorStep.ENROLL),
        (None, True, TwoFactorStep.ENROLL),
        (PENDING, False, None),
        (None, False, None),
    ],
)
def test_what_the_login_asks(factor, required, step):
    assert TwoFactorPolicy().asks(factor, required) is step


def test_a_step_is_accepted_once():
    factor = TwoFactor(user_id=1, secret_ciphertext="x")
    factor.enable(datetime(2026, 1, 1), 100)

    factor.accept(101)
    with pytest.raises(ValueError):
        factor.accept(101)
    with pytest.raises(ValueError):
        factor.accept(99)
    assert factor.last_used_step == 101
