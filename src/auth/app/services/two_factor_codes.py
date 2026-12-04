from abc import ABC, abstractmethod


class TwoFactorCodes(ABC):
    """The codes of the second factor (S9.5): TOTP seeds and codes (RFC 6238)
    and the recovery codes. The algorithm lives in infra, like the password
    hasher."""

    @abstractmethod
    def new_secret(self) -> str:
        """A new TOTP seed from a CSPRNG, in base32 (what authenticator apps
        take by hand)"""

    @abstractmethod
    def matching_step(
        self,
        secret: str,
        code: str,
        *,
        after: int | None = None,
        at: float | None = None,
    ) -> int | None:
        """The 30-second step whose code is `code` among the current one and
        its neighbours (clock drift), only steps after `after` (the last one
        used); None when none matches. `at` is the Unix time (now by default)"""

    @abstractmethod
    def provisioning_uri(self, secret: str, account: str) -> str:
        """The `otpauth://` URI authenticator apps read from the QR"""

    @abstractmethod
    def qr_svg(self, uri: str) -> str:
        """The QR of the URI as an SVG `data:` URI, for an `<img>`"""

    @abstractmethod
    def new_recovery_codes(self, count: int) -> list[str]:
        """Recovery codes as the user reads them (groups with dashes)"""

    @abstractmethod
    def hash_recovery_code(self, code: str) -> str:
        """The stored hash of a recovery code, as typed: case, dashes, spaces
        and easily confused letters don't matter"""
