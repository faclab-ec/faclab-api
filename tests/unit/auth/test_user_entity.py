from datetime import UTC, datetime

import pytest

from src.auth.domain.entities import User
from src.shared.domain.exceptions import InvalidValueError


def _user(**overrides) -> User:
    return User(username="ana", email="ana@x.ec", password_hash="h0", **overrides)


def test_change_password_clears_the_forced_change():
    user = _user(must_change_password=True)
    user.change_password("h1")
    assert (user.password_hash, user.must_change_password) == ("h1", False)


def test_reset_password_forces_a_change():
    user = _user()
    user.reset_password("tmp")
    assert (user.password_hash, user.must_change_password) == ("tmp", True)


def test_activation_and_login():
    user = _user()
    at = datetime(2026, 10, 8, tzinfo=UTC)

    user.deactivate()
    assert user.is_active is False
    user.activate()
    user.record_login(at)

    assert (user.is_active, user.last_login_at) == (True, at)


def test_display_name_is_the_full_name_or_the_username():
    user = _user()
    assert user.display_name == "ana"

    user.rename("  Ana Pérez ")
    assert (user.full_name, user.display_name) == ("Ana Pérez", "Ana Pérez")

    user.rename("   ")
    assert (user.full_name, user.display_name) == (None, "ana")


def test_the_username_and_the_email_have_one_way_to_be_written():
    user = User(username=" Cajero1 ", email="Cajero@Tienda.EC", password_hash="h0")

    assert (user.username, user.email) == ("cajero1", "cajero@tienda.ec")


def test_a_username_of_spaces_is_refused():
    with pytest.raises(InvalidValueError):
        User(username="   ", email="ana@x.ec", password_hash="h0")
