from typing import Any
from unittest.mock import MagicMock, Mock

import pytest

from src.auth.app.commands.change_password import (
    ChangePasswordCommand,
    ChangePasswordCommandHandler,
)
from src.auth.domain.entities import User
from src.auth.domain.events import UserPasswordChanged
from src.auth.domain.exceptions import InvalidCredentialsError
from src.auth.domain.passwords import WeakPasswordError
from src.shared.domain.exceptions import NotFoundError
from tests.passwords import password_policy


def _make_user(**overrides):
    defaults: dict[str, Any] = {
        "id": 1,
        "username": "testuser",
        "email": "test@example.com",
        "password_hash": "hashed_old",
    }
    defaults.update(overrides)
    return User(**defaults)


def test_change_password_success():
    user = _make_user()
    mock_repo = Mock()
    mock_repo.get_by_id.return_value = user
    mock_repo.update.return_value = user

    mock_hasher = Mock()
    mock_hasher.verify.return_value = True
    mock_hasher.hash.return_value = "hashed_new"

    event_publisher = MagicMock()

    handler = ChangePasswordCommandHandler(
        mock_repo, MagicMock(), mock_hasher, event_publisher, password_policy()
    )
    handler.handle(
        ChangePasswordCommand(
            user_id=1,
            current_password="oldpass12",
            new_password="Granos-de-Cafe-2026",
        )
    )

    mock_hasher.verify.assert_called_once_with("oldpass12", "hashed_old")
    mock_hasher.hash.assert_called_once_with("Granos-de-Cafe-2026")
    mock_repo.update.assert_called_once()
    updated_user = mock_repo.update.call_args[0][0]
    assert updated_user.password_hash == "hashed_new"

    event_publisher.publish.assert_called_once()
    event = event_publisher.publish.call_args[0][0]
    assert isinstance(event, UserPasswordChanged)
    assert event.user_id == 1


def test_change_password_wrong_current_raises_invalid_credentials():
    user = _make_user()
    mock_repo = Mock()
    mock_repo.get_by_id.return_value = user

    mock_hasher = Mock()
    mock_hasher.verify.return_value = False

    handler = ChangePasswordCommandHandler(
        mock_repo, MagicMock(), mock_hasher, MagicMock(), password_policy()
    )

    with pytest.raises(InvalidCredentialsError):
        handler.handle(
            ChangePasswordCommand(
                user_id=1,
                current_password="wrongpass",
                new_password="Granos-de-Cafe-2026",
            )
        )


def test_change_password_user_not_found():
    mock_repo = Mock()
    mock_repo.get_by_id.return_value = None

    handler = ChangePasswordCommandHandler(
        mock_repo, MagicMock(), Mock(), MagicMock(), password_policy()
    )

    with pytest.raises(NotFoundError):
        handler.handle(
            ChangePasswordCommand(
                user_id=999,
                current_password="old",
                new_password="Granos-de-Cafe-2026",
            )
        )


@pytest.mark.parametrize(
    ("new_password", "reason"),
    [
        ("short", "too_short"),
        ("Password2026!", "common"),
        ("Testuser-2026-ok", "context"),
    ],
)
def test_change_password_weak_new_password(new_password, reason):
    user = _make_user()
    mock_repo = Mock()
    mock_repo.get_by_id.return_value = user
    mock_hasher = Mock()
    mock_hasher.verify.return_value = True

    handler = ChangePasswordCommandHandler(
        mock_repo, MagicMock(), mock_hasher, MagicMock(), password_policy()
    )

    with pytest.raises(WeakPasswordError) as error:
        handler.handle(
            ChangePasswordCommand(
                user_id=1,
                current_password="oldpass12",
                new_password=new_password,
            )
        )
    assert error.value.extra == {"reason": reason}
    mock_repo.update.assert_not_called()


def test_change_password_closes_every_other_session():
    mock_repo = Mock()
    mock_repo.get_by_id.return_value = _make_user()
    mock_hasher = Mock()
    mock_hasher.verify.return_value = True
    mock_hasher.hash.return_value = "hashed_new"
    session_repo = MagicMock()

    ChangePasswordCommandHandler(
        mock_repo, session_repo, mock_hasher, MagicMock(), password_policy()
    ).handle(
        ChangePasswordCommand(
            user_id=1,
            current_password="oldpass12",
            new_password="Granos-de-Cafe-2026",
            keep_session_id=5,
        )
    )

    user_id, _now, keep = session_repo.revoke_all_for_user.call_args.args
    assert (user_id, keep) == (1, 5)


def test_the_new_password_cannot_be_the_current_one():
    """A temporary password "changed" to itself stays known by whoever set it"""
    mock_repo = Mock()
    mock_repo.get_by_id.return_value = _make_user(must_change_password=True)
    mock_hasher = Mock()
    mock_hasher.verify.return_value = True

    handler = ChangePasswordCommandHandler(
        mock_repo, MagicMock(), mock_hasher, MagicMock(), password_policy()
    )

    with pytest.raises(WeakPasswordError) as error:
        handler.handle(
            ChangePasswordCommand(
                user_id=1,
                current_password="Granos-de-Cafe-2026",
                new_password="Granos-de-Cafe-2026",
            )
        )
    assert error.value.extra == {"reason": "same_as_current"}
    mock_repo.update.assert_not_called()


def test_a_wrong_current_password_says_so_even_if_both_are_the_same():
    """Otherwise the answer would tell nothing about the current one"""
    mock_repo = Mock()
    mock_repo.get_by_id.return_value = _make_user()
    mock_hasher = Mock()
    mock_hasher.verify.return_value = False

    handler = ChangePasswordCommandHandler(
        mock_repo, MagicMock(), mock_hasher, MagicMock(), password_policy()
    )

    with pytest.raises(InvalidCredentialsError):
        handler.handle(
            ChangePasswordCommand(
                user_id=1, current_password="same-pass", new_password="same-pass"
            )
        )
