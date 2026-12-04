"""TOTP (RFC 6238) over the HOTP of `cryptography` (RFC 4226), the QR with
`segno` and the recovery codes (S9.5).

- Seeds: 160 bits from `secrets` (ASVS 6.5.3), base32 without padding.
- Codes: 6 digits, SHA-1, 30-second steps; the current step and its neighbours
  are accepted (RFC 6238 §5.2, clock drift of the phone), never one at or
  before the last one used (ASVS 6.5.1).
- Recovery codes: 24 characters of Crockford's base32 (120 bits, ASVS 6.5.2
  allows a plain hash from 112), stored as SHA-256 of their normal form.
"""

import base64
import hashlib
import hmac
import secrets
import time

import segno
from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.hotp import HOTP
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from wireup import injectable

from src.auth.app.services.two_factor_codes import TwoFactorCodes

ISSUER = "Faclab"
DIGITS = 6
STEP_SECONDS = 30
# Steps accepted on each side of the current one
WINDOW = 1
SECRET_BYTES = 20

# Crockford's base32: no I, L, O nor U, so nothing reads as something else
_RECOVERY_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
_RECOVERY_LENGTH = 24
_RECOVERY_GROUP = 4
# What a person may type instead
_RECOVERY_TYPOS = str.maketrans({"i": "1", "l": "1", "o": "0", "u": "v"})


@injectable(lifetime="singleton", as_type=TwoFactorCodes)
class CryptographyTwoFactorCodes(TwoFactorCodes):
    def new_secret(self) -> str:
        return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode()

    def matching_step(
        self,
        secret: str,
        code: str,
        *,
        after: int | None = None,
        at: float | None = None,
    ) -> int | None:
        code = "".join(code.split())
        if len(code) != DIGITS or not code.isascii() or not code.isdigit():
            return None
        current = int(time.time() if at is None else at) // STEP_SECONDS
        hotp = HOTP(_key(secret), DIGITS, SHA1())
        for step in range(current - WINDOW, current + WINDOW + 1):
            if after is not None and step <= after:
                continue
            if hmac.compare_digest(hotp.generate(step), code.encode()):
                return step
        return None

    def provisioning_uri(self, secret: str, account: str) -> str:
        totp = TOTP(_key(secret), DIGITS, SHA1(), STEP_SECONDS)
        return totp.get_provisioning_uri(account, ISSUER)

    def qr_svg(self, uri: str) -> str:
        return segno.make(uri, error="m").svg_data_uri(scale=5, border=2)

    def new_recovery_codes(self, count: int) -> list[str]:
        return [_recovery_code() for _ in range(count)]

    def hash_recovery_code(self, code: str) -> str:
        normal = "".join(code.lower().replace("-", "").split()).translate(
            _RECOVERY_TYPOS
        )
        return hashlib.sha256(normal.encode()).hexdigest()


def _key(secret: str) -> bytes:
    secret = secret.strip().upper()
    return base64.b32decode(secret + "=" * (-len(secret) % 8))


def _recovery_code() -> str:
    raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(_RECOVERY_LENGTH))
    return "-".join(
        raw[i : i + _RECOVERY_GROUP] for i in range(0, len(raw), _RECOVERY_GROUP)
    )
