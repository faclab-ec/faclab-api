"""TOTP codes (RFC 6238 over HOTP, RFC 4226), the QR and the recovery codes of
the second factor (S9.5)."""

import base64

import pytest

from src.auth.infra.two_factor_codes import CryptographyTwoFactorCodes

CODES = CryptographyTwoFactorCodes()
# The SHA-1 seed of RFC 6238, appendix B, in base32
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize(
    ("unix_time", "code"),
    [
        # The last 6 digits of the 8-digit vectors of RFC 6238 (appendix B)
        (59, "287082"),
        (1111111109, "081804"),
        (1111111111, "050471"),
        (1234567890, "005924"),
        (2000000000, "279037"),
        (20000000000, "353130"),
    ],
)
def test_the_codes_of_rfc_6238(unix_time, code):
    assert CODES.matching_step(RFC_SECRET, code, at=unix_time) == unix_time // 30


def test_a_neighbouring_step_is_accepted_for_the_phones_clock():
    assert CODES.matching_step(RFC_SECRET, "287082", at=59 + 30) == 1
    assert CODES.matching_step(RFC_SECRET, "081804", at=1111111109 - 30) == (
        1111111109 // 30
    )


def test_a_code_two_steps_away_has_expired():
    assert CODES.matching_step(RFC_SECRET, "287082", at=59 + 60) is None


def test_a_step_at_or_before_the_last_one_used_is_refused():
    step = 1111111111 // 30

    assert CODES.matching_step(RFC_SECRET, "050471", at=1111111111, after=step) is None
    assert (
        CODES.matching_step(RFC_SECRET, "050471", at=1111111111, after=step + 1) is None
    )
    assert (
        CODES.matching_step(RFC_SECRET, "050471", at=1111111111, after=step - 1) == step
    )


@pytest.mark.parametrize("code", ["", "28708", "2870822", "28708a", "٢٨٧٠٨٢"])
def test_anything_but_six_digits_matches_nothing(code):
    assert CODES.matching_step(RFC_SECRET, code, at=59) is None


def test_spaces_in_the_code_dont_matter():
    assert CODES.matching_step(RFC_SECRET, " 287 082 ", at=59) == 1


def test_a_new_secret_has_160_random_bits():
    first, second = CODES.new_secret(), CODES.new_secret()

    assert first != second
    assert len(base64.b32decode(first)) == 20


def test_the_provisioning_uri_names_the_issuer_once():
    uri = CODES.provisioning_uri(RFC_SECRET, "ana")

    assert uri.startswith("otpauth://totp/Faclab:ana?")
    assert f"secret={RFC_SECRET}" in uri
    assert "issuer=Faclab" in uri
    assert "Faclab%3A" not in uri


def test_the_qr_is_an_svg_for_an_img():
    qr = CODES.qr_svg(CODES.provisioning_uri(RFC_SECRET, "ana"))

    assert qr.startswith("data:image/svg+xml")


def test_recovery_codes_have_120_bits_in_groups():
    codes = CODES.new_recovery_codes(10)

    assert len(set(codes)) == 10
    for code in codes:
        groups = code.split("-")
        assert [len(group) for group in groups] == [4] * 6
        assert set(code.replace("-", "")) <= set("0123456789abcdefghjkmnpqrstvwxyz")


def test_a_recovery_code_is_hashed_as_typed_without_formatting():
    code = "0a1b-2c3d-4e5f-6g7h-8j9k-mnpq"
    expected = CODES.hash_recovery_code(code)

    assert CODES.hash_recovery_code(code.upper()) == expected
    assert CODES.hash_recovery_code(code.replace("-", " ")) == expected
    assert CODES.hash_recovery_code(code.replace("-", "")) == expected
    # Letters that read as digits
    assert CODES.hash_recovery_code(code.replace("0", "o").replace("1", "l")) == (
        expected
    )
    assert CODES.hash_recovery_code("0a1b-2c3d-4e5f-6g7h-8j9k-mnpr") != expected
    assert len(expected) == 64
