"""The token between the password and the second factor (S9.5): short-lived,
for this service only, good for one context and step, and never taken for
any other token."""

from typing import Any
from unittest.mock import patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.auth.domain.entities import User
from src.auth.domain.exceptions import InvalidTokenError
from src.auth.domain.two_factor import TwoFactorContext, TwoFactorStep
from src.auth.infra.signing_keys import JwtKeys
from src.auth.infra.token_service import JwtTokenService
from tests.tokens import sign_token

KEY = Ed25519PrivateKey.generate()
COMPANY = TwoFactorContext.COMPANY
PLATFORM = TwoFactorContext.PLATFORM


def _service() -> JwtTokenService:
    settings: dict[str, Any] = {
        "JWT_ACCESS_TTL_SECONDS": 900,
        "JWT_REFRESH_TTL_SECONDS": 7200,
        "JWT_ISSUER": "faclab-test",
        "JWT_REFRESH_REUSE_GRACE_SECONDS": 30,
        "JWT_SELECTION_TTL_SECONDS": 300,
        "JWT_AUDIENCE": "faclab-core",
        "JWT_SERVICE_AUDIENCES": ["faclab-invoicing"],
        "PLATFORM_TOKEN_TTL_SECONDS": 900,
        "AUTH_TWO_FACTOR_TOKEN_TTL_SECONDS": 300,
        "AUTH_TWO_FACTOR_ENROLL_TTL_SECONDS": 600,
    }
    with patch("src.auth.infra.token_service.config") as mock_cfg:
        for name, value in settings.items():
            setattr(mock_cfg, name, value)
        return JwtTokenService(JwtKeys(KEY))


def _user(must_change_password: bool = False) -> User:
    return User(
        id=7,
        username="ana",
        email="ana@faclab.test",
        password_hash="x",
        must_change_password=must_change_password,
    )


def _claims(token: str) -> dict:
    return jwt.decode(token, options={"verify_signature": False})


def test_it_names_the_user_context_and_step_and_nothing_else():
    token = _service().issue_two_factor(
        _user(), context=COMPANY, step=TwoFactorStep.VERIFY
    )

    claims = _claims(token.token)
    assert claims["typ"] == "two_factor"
    assert (claims["sub"], claims["ctx"], claims["step"]) == ("7", "company", "verify")
    assert claims["aud"] == "faclab-core"
    assert not {"tid", "role", "perms", "sid", "bids"} & claims.keys()
    assert token.expires_in == 300
    assert token.step is TwoFactorStep.VERIFY


def test_the_enrollment_lasts_longer():
    token = _service().issue_two_factor(
        _user(), context=COMPANY, step=TwoFactorStep.ENROLL
    )

    claims = _claims(token.token)
    assert token.expires_in == 600
    assert claims["exp"] - claims["iat"] == 600


def test_it_decodes_in_its_context():
    service = _service()
    token = service.issue_two_factor(
        _user(must_change_password=True), context=PLATFORM, step=TwoFactorStep.ENROLL
    )

    claims = service.decode_two_factor(token.token, context=PLATFORM)

    assert (claims.sub, claims.username) == (7, "ana")
    assert claims.step is TwoFactorStep.ENROLL
    assert claims.must_change_password


def test_a_company_s_token_is_no_good_in_the_console():
    service = _service()
    token = service.issue_two_factor(
        _user(), context=COMPANY, step=TwoFactorStep.VERIFY
    )

    with pytest.raises(InvalidTokenError):
        service.decode_two_factor(token.token, context=PLATFORM)


@pytest.mark.parametrize(
    "method", ["decode_access", "decode_refresh", "decode_selection", "decode_bearer"]
)
def test_no_other_decoder_takes_it(method):
    service = _service()
    token = service.issue_two_factor(
        _user(), context=COMPANY, step=TwoFactorStep.VERIFY
    )

    with pytest.raises(InvalidTokenError):
        getattr(service, method)(token.token)


def test_a_selection_token_is_no_second_factor_token():
    service = _service()
    selection = service.issue_selection(_user()).token

    with pytest.raises(InvalidTokenError):
        service.decode_two_factor(selection, context=COMPANY)


def test_an_unknown_step_is_refused():
    service = _service()
    issued = _claims(
        service.issue_two_factor(
            _user(), context=COMPANY, step=TwoFactorStep.VERIFY
        ).token
    )
    forged = sign_token({**issued, "step": "skip"}, KEY)

    with pytest.raises(InvalidTokenError):
        service.decode_two_factor(forged, context=COMPANY)
