"""The password policy (S9.4, ASVS 6.2.1, 6.2.4, 6.2.11, 6.2.12): its length,
the common and breached passwords and the words of the context."""

import pytest

from src.auth.domain.passwords import (
    MAX_LENGTH,
    MIN_LENGTH,
    WeakPasswordError,
    context_words,
    ensure_strong,
    normalize,
)
from src.auth.infra.common_passwords import LocalCommonPasswords
from src.tenancy.domain.entities import Tenant
from tests.passwords import password_policy

COMMON = {"password", "iloveyou", "contrasena", "123456789012"}


def _reason(password: str, context: set[str] | None = None) -> str | None:
    try:
        ensure_strong(password, common=COMMON, context=context or set())
    except WeakPasswordError as error:
        return error.extra["reason"]
    return None


def test_a_password_needs_twelve_characters_at_most_128():
    assert _reason("x7#Kp2-mQ9a") == "too_short"
    assert _reason("x7#Kp2-mQ9aZ") is None
    assert _reason("x" * MAX_LENGTH + "y") == "too_long"
    assert MIN_LENGTH == 12


@pytest.mark.parametrize(
    "password",
    [
        "123456789012",
        "Password2026!",  # the core of a common one, with digits and symbols
        "2026_iloveyou_",
        "P4ssw0rd2026",  # numbers read as letters
        "Contraseña1234",  # accents don't matter
        "CONTRASENA!!!!",
    ],
)
def test_a_common_password_is_refused(password):
    assert _reason(password) == "common"


@pytest.mark.parametrize(
    "password",
    [
        "Faclab-Caja-2026",
        "mi-FERRETERIA-2026",
        "tornillo-feliz-99",
        "c1799999990-caja",
    ],
)
def test_a_password_with_a_word_of_the_context_is_refused(password):
    context = context_words(
        "Ferretería El Tornillo S.A.", "1799999990001", "1799999990"
    )

    assert _reason(password, context) == "context"


def test_long_passphrases_and_unrelated_words_pass():
    context = context_words("Ferretería El Tornillo S.A.", "ana")

    assert _reason("mi perro come mucho arroz", context) is None
    assert _reason("Granos-de-Cafe-2026", context) is None
    # 73 bytes: every byte counts in the hash (test_password_hasher.py)
    assert _reason("á" * 36 + "b", context) is None


def test_context_words_are_long_words_and_identification_numbers():
    words = context_words(
        "Ferretería El Tornillo S.A.", "ana.perez", "Año 2020 1799999990"
    )

    # Short words and years would forbid half the passwords
    assert words == {"ferreteria", "tornillo", "perez", "1799999990"}
    assert normalize("Ñandú") == "nandu"


def test_the_service_adds_the_tenant_and_the_user_to_the_context():
    tenant = Tenant(
        ruc="1799999990001",
        legal_name="Comercial Pérez Cía. Ltda.",
        trade_name="Ferrisariato Central",
    )
    policy = password_policy(tenant)

    for password in (
        "Ferrisariato-2026",  # trade name
        "comercial-x-2026",  # legal name
        "1799999990001-x",  # RUC
        "Supervisora-x-26",  # the email's local part
        "Rodriguez-caja-26",  # the full name
    ):
        with pytest.raises(WeakPasswordError):
            policy.ensure(
                password,
                tenant_id=tenant.id,
                username="caja1",
                email="supervisora@central.ec",
                full_name="Ana Rodríguez",
            )
    policy.ensure("Granos-de-Cafe-2026", tenant_id=tenant.id, username="caja1")


def test_the_list_of_the_image_holds_the_breached_and_the_local_words():
    common = LocalCommonPasswords()

    # SecLists' xato list, its Spanish lists and the local words of Ecuador
    for password in ("password", "iloveyou", "contrasena", "ecuador", "ferreteria"):
        assert normalize(password) in common
    assert "granos-de-cafe-2026" not in common
