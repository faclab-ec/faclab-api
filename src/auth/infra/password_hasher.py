import secrets
from functools import cached_property

from passlib.context import CryptContext
from wireup import injectable

from src.auth.app.services.password_hasher import PasswordHasher

# bcrypt only reads the first 72 bytes of a password
_BCRYPT_MAX_BYTES = 72
_LEGACY_PREFIXES = ("$2a$", "$2b$", "$2y$")


@injectable(lifetime="singleton", as_type=PasswordHasher)
class BcryptPasswordHasher(PasswordHasher):
    """bcrypt over an HMAC-SHA256 of the password (passlib's `bcrypt_sha256`,
    S9.4), so every byte counts: plain bcrypt only reads the first 72.

    Hashes of plain bcrypt (before S9.4) are still verified, but never against
    a password over 72 bytes (it would be compared truncated), and the right
    password replaces them with the new scheme (`verify_and_update`)."""

    def __init__(self):
        self._ctx = CryptContext(
            schemes=["bcrypt_sha256", "bcrypt"], deprecated=["bcrypt"]
        )

    def hash(self, plain: str) -> str:
        return self._ctx.hash(plain)

    def verify(self, plain: str, hashed: str) -> bool:
        return self.verify_and_update(plain, hashed)[0]

    def verify_and_update(self, plain: str, hashed: str) -> tuple[bool, str | None]:
        if _truncated(plain, hashed):
            # Same cost as a real check, so the time says nothing
            self.verify_dummy(plain)
            return False, None
        return self._ctx.verify_and_update(plain, hashed)

    def verify_dummy(self, plain: str) -> None:
        self._ctx.verify(plain, self._dummy_hash)

    @cached_property
    def _dummy_hash(self) -> str:
        # Same cost as a real hash; nobody knows its password
        return self._ctx.hash(secrets.token_urlsafe(32))


def _truncated(plain: str, hashed: str) -> bool:
    """A plain bcrypt hash would only compare the first 72 bytes"""
    return hashed.startswith(_LEGACY_PREFIXES) and (
        len(plain.encode("utf-8")) > _BCRYPT_MAX_BYTES
    )
