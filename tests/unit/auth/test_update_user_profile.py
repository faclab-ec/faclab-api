from unittest.mock import Mock
from uuid import UUID

import pytest

from src.auth.app.commands.create_user import (
    CreateUserCommand,
    CreateUserCommandHandler,
)
from src.auth.app.commands.update_user_profile import (
    UpdateUserProfileCommand,
    UpdateUserProfileCommandHandler,
)
from src.auth.domain.entities import AuthenticatedUser, Role, User
from src.auth.domain.events import UserCreated
from src.auth.domain.exceptions import UserInOtherTenantsError
from src.auth.domain.passwords import WeakPasswordError
from src.shared.app.plans import PlanLimitReachedError, PlanResource
from src.shared.app.platform import UserIsPlatformOperatorError
from src.shared.domain.exceptions import NotFoundError
from src.tenancy.domain.entities import Membership, Tenant
from tests.audit import FakeAuditTrail
from tests.operators import FakePlatformOperators
from tests.passwords import STRONG_PASSWORD, password_policy
from tests.plans import FakePlanLimits

TENANT = UUID("11111111-1111-4111-8111-111111111111")


def _user(**overrides) -> User:
    return User(id=1, username="ana", email="ana@x.ec", password_hash="h", **overrides)


def _memberships(membership=None, elsewhere=False):
    memberships = Mock()
    memberships.get_for.return_value = membership or Membership(
        tenant_id=TENANT, user_id=1, role=Role.CASHIER, id=3
    )
    memberships.has_active_elsewhere.return_value = elsewhere
    return memberships


def test_update_profile_sets_and_clears_the_full_name():
    user = _user()
    repo = Mock()
    repo.get_by_id.return_value = user
    repo.update.side_effect = lambda u: u
    handler = UpdateUserProfileCommandHandler(
        repo, _memberships(), FakeAuditTrail(), FakePlatformOperators()
    )

    result = handler.handle(
        UpdateUserProfileCommand(tenant_id=TENANT, user_id=1, full_name="Ana Pérez")
    )
    assert result["full_name"] == "Ana Pérez"
    assert result["role"] == Role.CASHIER

    result = handler.handle(
        UpdateUserProfileCommand(tenant_id=TENANT, user_id=1, full_name="")
    )
    assert result["full_name"] is None


def test_update_profile_of_a_user_outside_the_tenant_raises_not_found():
    repo = Mock()
    memberships = Mock()
    memberships.get_for.return_value = None

    with pytest.raises(NotFoundError):
        UpdateUserProfileCommandHandler(
            repo, memberships, FakeAuditTrail(), FakePlatformOperators()
        ).handle(UpdateUserProfileCommand(tenant_id=TENANT, user_id=9, full_name="X"))
    repo.update.assert_not_called()


def test_the_name_of_a_user_who_also_works_elsewhere_cannot_change_here():
    repo = Mock()
    repo.get_by_id.return_value = _user()
    memberships = _memberships(elsewhere=True)

    with pytest.raises(UserInOtherTenantsError) as exc:
        UpdateUserProfileCommandHandler(
            repo, memberships, FakeAuditTrail(), FakePlatformOperators()
        ).handle(UpdateUserProfileCommand(tenant_id=TENANT, user_id=1, full_name="X"))

    assert exc.value.error_code == "USER_IN_OTHER_TENANTS"
    memberships.has_active_elsewhere.assert_called_once_with(1, TENANT)
    repo.update.assert_not_called()


def test_the_name_of_a_platform_operator_cannot_change_from_a_tenant():
    repo = Mock()
    repo.get_by_id.return_value = _user()

    with pytest.raises(UserIsPlatformOperatorError) as exc:
        UpdateUserProfileCommandHandler(
            repo, _memberships(), FakeAuditTrail(), FakePlatformOperators(1)
        ).handle(UpdateUserProfileCommand(tenant_id=TENANT, user_id=1, full_name="X"))

    assert exc.value.error_code == "USER_IS_PLATFORM_OPERATOR"
    repo.update.assert_not_called()


def _saved(user: User) -> User:
    user.id = 5
    return user


def _create(**overrides) -> tuple[dict, Mock, Mock]:
    repo = Mock()
    repo.get_by_username.return_value = None
    repo.get_by_email.return_value = None
    repo.create.side_effect = _saved
    memberships = Mock()
    memberships.create.side_effect = lambda m: m
    hasher = Mock()
    hasher.hash.return_value = "hashed"
    publisher = Mock()
    command = CreateUserCommand(
        tenant_id=TENANT,
        username="ana",
        email="ana@x.ec",
        password=STRONG_PASSWORD,
        **overrides,
    )
    result = CreateUserCommandHandler(
        repo,
        memberships,
        hasher,
        publisher,
        FakePlanLimits(),
        FakeAuditTrail(),
        password_policy(),
    ).handle(command)
    return result, memberships, publisher


def test_create_user_stores_the_full_name():
    result, *_ = _create(full_name=" Ana Pérez ")

    assert result["full_name"] == "Ana Pérez"


def test_create_user_adds_it_to_the_tenant_with_the_role():
    result, memberships, publisher = _create(role=Role.CASHIER.value)

    [membership] = memberships.create.call_args.args
    assert (membership.tenant_id, membership.user_id) == (TENANT, 5)
    assert (membership.role, membership.active) == (Role.CASHIER, True)
    assert (result["role"], result["is_active"]) == (Role.CASHIER, True)
    event = publisher.publish.call_args.args[0]
    assert isinstance(event, UserCreated)
    assert (event.tenant_id, event.role) == (TENANT, Role.CASHIER.value)


def test_the_authenticated_user_signs_with_the_full_name_or_the_username():
    assert (
        AuthenticatedUser(
            id=1, username="ana", role=Role.CASHIER, tenant_id=TENANT
        ).display_name
        == "ana"
    )
    assert (
        AuthenticatedUser(
            id=1,
            username="ana",
            role=Role.CASHIER,
            tenant_id=TENANT,
            full_name="Ana Pérez",
        ).display_name
        == "Ana Pérez"
    )


def test_a_user_beyond_the_plan_is_refused():
    repo = Mock()
    repo.get_by_username.return_value = None
    repo.get_by_email.return_value = None
    limits = FakePlanLimits(full={PlanResource.USERS})

    with pytest.raises(PlanLimitReachedError):
        CreateUserCommandHandler(
            repo, Mock(), Mock(), Mock(), limits, FakeAuditTrail(), password_policy()
        ).handle(
            CreateUserCommand(
                tenant_id=TENANT,
                username="ana",
                email="ana@x.ec",
                password=STRONG_PASSWORD,
            )
        )
    repo.create.assert_not_called()


def test_an_inactive_user_takes_no_seat():
    _, memberships, _ = _create(is_active=False)

    assert memberships.create.call_args.args[0].active is False


def test_create_user_refuses_a_password_with_the_company_or_the_user():
    tenant = Tenant(ruc="1799999990001", legal_name="Ferretería El Tornillo S.A.")
    repo = Mock()
    repo.get_by_username.return_value = None
    repo.get_by_email.return_value = None
    handler = CreateUserCommandHandler(
        repo,
        Mock(),
        Mock(),
        Mock(),
        FakePlanLimits(),
        FakeAuditTrail(),
        password_policy(tenant),
    )

    for password in ("ElTornillo-Caja-1", "Ana-Supervisora-9", "c1799999990-caja"):
        with pytest.raises(WeakPasswordError) as error:
            handler.handle(
                CreateUserCommand(
                    tenant_id=tenant.id,
                    username="ana",
                    email="supervisora@x.ec",
                    password=password,
                )
            )
        assert error.value.reason == "context"
    repo.create.assert_not_called()
