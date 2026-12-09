"""The password of an operator who forgot it (QA FQA-H-6): a new one of their
own, from the CLI, since no company may reset it"""

from unittest.mock import Mock

import pytest

from src.auth.domain.entities import User
from src.auth.domain.passwords import WeakPasswordError, WeakPasswordReason
from src.auth.infra.password_hasher import BcryptPasswordHasher
from src.platform_console import cli
from src.platform_console.app.commands.operators import (
    ResetOperatorPasswordCommand,
    ResetOperatorPasswordCommandHandler,
)
from src.platform_console.domain.entities import PlatformOperator
from src.platform_console.domain.exceptions import PlatformOperatorNotFoundError
from tests.passwords import STRONG_PASSWORD, password_policy

OLD_HASH = BcryptPasswordHasher().hash("la-que-olvido-2026")


def _repos(*, operator: bool | None = True, user: bool = True):
    users = Mock()
    users.get_by_username.return_value = (
        User(
            id=7,
            username="ana",
            email="ana@faclab.ec",
            password_hash=OLD_HASH,
            full_name="Ana Pérez",
        )
        if user
        else None
    )
    users.update.side_effect = lambda user: user
    operators = Mock()
    operators.get_by_user_id.return_value = (
        None if operator is None else PlatformOperator(user_id=7, is_active=operator)
    )
    sessions = Mock()
    sessions.revoke_all_for_user.return_value = 2
    failures = Mock()
    return users, operators, sessions, failures


def _handle(repos, password: str = STRONG_PASSWORD) -> dict:
    users, operators, sessions, failures = repos
    handler = ResetOperatorPasswordCommandHandler(
        users,
        operators,
        sessions,
        failures,
        BcryptPasswordHasher(),
        password_policy(),
    )
    return handler.handle(
        ResetOperatorPasswordCommand(username="ana", password=password)
    )


@pytest.mark.parametrize("active", [True, False])
def test_the_operator_gets_a_password_of_their_own(active):
    # An inactive operator too: operator-add lets them back with it
    repos = _repos(operator=active)
    users, _, sessions, failures = repos

    result = _handle(repos)

    assert result == {"user_id": 7, "sessions": 2}
    [user] = users.update.call_args.args
    assert BcryptPasswordHasher().verify(STRONG_PASSWORD, user.password_hash)
    # The console refuses a temporary password
    assert not user.must_change_password
    # Whoever knew the old one is out, and the forgotten attempts don't lock
    assert sessions.revoke_all_for_user.call_args.args[0] == 7
    failures.clear_for_username.assert_called_once_with("ana")


@pytest.mark.parametrize("repos", [{"operator": None}, {"user": False}])
def test_only_an_operator_is_reset_here(repos):
    users, operators, sessions, failures = _repos(**repos)

    with pytest.raises(PlatformOperatorNotFoundError):
        _handle((users, operators, sessions, failures))

    users.update.assert_not_called()
    sessions.revoke_all_for_user.assert_not_called()


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        ("Corta-1", WeakPasswordReason.TOO_SHORT),
        ("123456789012", WeakPasswordReason.COMMON),
        ("Perez-de-la-plataforma-2026", WeakPasswordReason.CONTEXT),
    ],
)
def test_the_password_follows_the_policy(password, reason):
    users, operators, sessions, failures = _repos()

    with pytest.raises(WeakPasswordError) as raised:
        _handle((users, operators, sessions, failures), password)

    assert raised.value.reason == reason
    users.update.assert_not_called()
    sessions.revoke_all_for_user.assert_not_called()
    failures.clear_for_username.assert_not_called()


def test_the_new_password_is_never_an_argument():
    with pytest.raises(SystemExit):
        cli._parser().parse_args(
            [
                "password-reset",
                "--username",
                "ana",
                "--password",
                STRONG_PASSWORD,
                "--by",
                "soporte",
            ]
        )


def test_who_does_it_is_required():
    with pytest.raises(SystemExit):
        cli._parser().parse_args(["password-reset", "--username", "ana"])
