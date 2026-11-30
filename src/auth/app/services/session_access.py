from abc import ABC, abstractmethod

from src.auth.app.services.token_service import TokenClaims


class SessionAccess(ABC):
    """Whether the session of a user's access token is still open (S9.4).

    A signed, unexpired token isn't enough: its session (`sid`) may have been
    revoked (logout, a removed user, a change of role, branches or password)
    or have reached its maximum age. The implementation reads the session,
    kept in memory a few seconds, so a closed session stops its access tokens
    within that time and not when they expire."""

    @abstractmethod
    def cached(self, claims: TokenClaims) -> bool | None:
        """The answer from memory, without reading anything; None when the
        session has to be read"""

    @abstractmethod
    def is_open(self, claims: TokenClaims) -> bool:
        """Whether the token's session is open, reading it when it isn't in
        memory. Raises when it can't be read: the caller fails closed"""
