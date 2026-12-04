"""The second factor in tests (S9.5): codes of an authenticator app, an
in-memory repository and the real service over it."""

import base64
import time
from dataclasses import replace
from datetime import datetime
from unittest.mock import MagicMock

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.hotp import HOTP

from src.auth.app.repositories import LoginFailureRepository, TwoFactorRepository
from src.auth.app.services.two_factor import TwoFactorService
from src.auth.domain.entities import LoginLockoutPolicy
from src.auth.domain.two_factor import TwoFactor, TwoFactorPolicy
from src.auth.infra.two_factor_codes import CryptographyTwoFactorCodes
from src.shared.infra.secrets import FernetSecretBox
from tests.operators import FakePlatformOperators

CODES = CryptographyTwoFactorCodes()


def totp_code(secret: str, offset: int = 0, at: float | None = None) -> str:
    """What the app shows now (or `offset` steps of 30 s away)"""
    padded = secret + "=" * (-len(secret) % 8)
    step = int(time.time() if at is None else at) // 30 + offset
    return HOTP(base64.b32decode(padded), 6, SHA1()).generate(step).decode()


def secret_box() -> FernetSecretBox:
    return FernetSecretBox([Fernet.generate_key().decode()])


class InMemoryTwoFactors(TwoFactorRepository):
    def __init__(self) -> None:
        self.factors: dict[int, TwoFactor] = {}
        # user_id -> {code_hash: used_at}
        self.codes: dict[int, dict[str, datetime | None]] = {}
        self._next_id = 1

    def get(self, user_id):
        factor = self.factors.get(user_id)
        return replace(factor) if factor is not None else None

    def get_for_update(self, user_id):
        return self.get(user_id)

    def save(self, factor):
        if factor.id is None:
            factor.id = self._next_id
            self._next_id += 1
        self.factors[factor.user_id] = replace(factor)
        return factor

    def delete_for_user(self, user_id):
        self.codes.pop(user_id, None)
        return self.factors.pop(user_id, None) is not None

    def replace_codes(self, user_id, code_hashes):
        self.codes[user_id] = dict.fromkeys(code_hashes)

    def use_code(self, user_id, code_hash, at):
        codes = self.codes.get(user_id, {})
        if code_hash in codes and codes[code_hash] is None:
            codes[code_hash] = at
            return True
        return False

    def unused_count(self, user_id):
        return sum(1 for used in self.codes.get(user_id, {}).values() if used is None)


def two_factor_service(
    failures: LoginFailureRepository,
    lockout: LoginLockoutPolicy,
    *,
    repo: InMemoryTwoFactors | None = None,
    policy: TwoFactorPolicy | None = None,
    memberships=None,
    operators: FakePlatformOperators | None = None,
    box: FernetSecretBox | None = None,
) -> TwoFactorService:
    if memberships is None:
        memberships = MagicMock()
        memberships.active_accesses.return_value = []
    return TwoFactorService(
        repo if repo is not None else InMemoryTwoFactors(),
        failures,
        lockout,
        policy if policy is not None else TwoFactorPolicy(),
        memberships,
        operators if operators is not None else FakePlatformOperators(),
        box if box is not None else secret_box(),
        CODES,
    )


def enabled_factor(
    service: TwoFactorService, user_id: int, *, last_used_step: int | None = None
) -> str:
    """Turns the user's factor on directly; returns its seed"""
    secret = CODES.new_secret()
    service.repo.save(
        TwoFactor(
            user_id=user_id,
            secret_ciphertext=service.box.seal(secret),
            enabled_at=datetime(2026, 1, 1),
            last_used_step=last_used_step,
        )
    )
    return secret
