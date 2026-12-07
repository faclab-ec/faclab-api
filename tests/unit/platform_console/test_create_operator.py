"""The first operator of a fresh platform (ADR-0013): a user without any company,
created from the CLI with a password of its own"""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from src.auth.domain.entities import User
from src.auth.domain.exceptions import (
    EmailAlreadyExistsError,
    UsernameAlreadyExistsError,
)
from src.auth.domain.passwords import WeakPasswordError, WeakPasswordReason
from src.auth.infra.password_hasher import BcryptPasswordHasher
from src.platform_console import cli
from src.platform_console.app.commands.operators import (
    CreatePlatformOperatorCommand,
    CreatePlatformOperatorCommandHandler,
)
from src.platform_console.domain.entities import PlatformOperator
from src.shared.domain.exceptions import InvalidValueError
from tests.passwords import STRONG_PASSWORD, password_policy


def _repos(*, username_taken=False, email_taken=False):
    taken = User(id=7, username="ana", email="ana@faclab.ec", password_hash="h")
    users = Mock()
    users.get_by_username.return_value = taken if username_taken else None
    users.get_by_email.return_value = taken if email_taken else None
    # What the database gives back: the same user with its id
    users.create.side_effect = lambda user: replace(user, id=1)
    operators = Mock()
    operators.create.side_effect = lambda operator: PlatformOperator(
        user_id=operator.user_id, is_active=operator.is_active, id=5
    )
    return users, operators


def _handler(users, operators) -> CreatePlatformOperatorCommandHandler:
    return CreatePlatformOperatorCommandHandler(
        users, operators, BcryptPasswordHasher(), password_policy()
    )


def _command(**overrides) -> CreatePlatformOperatorCommand:
    values = {
        "username": "ana",
        "email": "ana@faclab.ec",
        "password": STRONG_PASSWORD,
        "full_name": " Ana Pérez ",
    }
    return CreatePlatformOperatorCommand(**{**values, **overrides})


def test_it_creates_a_user_and_its_operator_row():
    users, operators = _repos()

    result = _handler(users, operators).handle(_command())

    assert result == {"user_id": 1, "username": "ana", "operator_id": 5}
    [user] = users.create.call_args.args
    assert (user.username, user.email, user.full_name) == (
        "ana",
        "ana@faclab.ec",
        "Ana Pérez",
    )
    assert user.is_active and not user.must_change_password
    assert BcryptPasswordHasher().verify(STRONG_PASSWORD, user.password_hash)
    [operator] = operators.create.call_args.args
    assert (operator.user_id, operator.is_active) == (1, True)


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        ("Corta-1", WeakPasswordReason.TOO_SHORT),
        ("123456789012", WeakPasswordReason.COMMON),
        ("Perez-de-la-plataforma-2026", WeakPasswordReason.CONTEXT),
        ("Consola-Faclab-2026", WeakPasswordReason.CONTEXT),
    ],
)
def test_the_password_follows_the_policy(password, reason):
    users, operators = _repos()

    with pytest.raises(WeakPasswordError) as raised:
        _handler(users, operators).handle(_command(password=password))

    assert raised.value.reason == reason
    users.create.assert_not_called()
    operators.create.assert_not_called()


def test_an_invalid_email_creates_nothing():
    users, operators = _repos()

    with pytest.raises(InvalidValueError):
        _handler(users, operators).handle(_command(email="ana-sin-arroba"))

    users.create.assert_not_called()


@pytest.mark.parametrize(
    ("taken", "error"),
    [
        ({"username_taken": True}, UsernameAlreadyExistsError),
        ({"email_taken": True}, EmailAlreadyExistsError),
    ],
)
def test_an_existing_user_is_not_created_again(taken, error):
    users, operators = _repos(**taken)

    with pytest.raises(error):
        _handler(users, operators).handle(_command())

    users.create.assert_not_called()
    operators.create.assert_not_called()


# The CLI's password


def _terminal(monkeypatch, *answers: str, tty: bool = True):
    monkeypatch.delenv("OPERATOR_PASSWORD", raising=False)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: tty)
    replies = iter(answers)
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(replies))


def test_the_cli_asks_the_password_twice(monkeypatch):
    _terminal(monkeypatch, STRONG_PASSWORD, STRONG_PASSWORD)

    assert cli._new_password() == STRONG_PASSWORD


def test_two_different_passwords_create_nothing(monkeypatch, capsys):
    _terminal(monkeypatch, STRONG_PASSWORD, "otra-cosa")

    assert cli._new_password() is None
    assert "differ" in capsys.readouterr().err


def test_without_a_terminal_it_takes_the_environment(monkeypatch, capsys):
    _terminal(monkeypatch, tty=False)
    assert cli._new_password() is None
    assert "OPERATOR_PASSWORD" in capsys.readouterr().err

    monkeypatch.setenv("OPERATOR_PASSWORD", STRONG_PASSWORD)
    assert cli._new_password() == STRONG_PASSWORD


def test_the_password_is_never_an_argument():
    with pytest.raises(SystemExit):
        cli._parser().parse_args(
            [
                "operator-create",
                "--username",
                "ana",
                "--email",
                "ana@faclab.ec",
                "--password",
                STRONG_PASSWORD,
                "--by",
                "soporte",
            ]
        )
