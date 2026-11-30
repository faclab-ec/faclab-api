"""The sessions of the users' access tokens, as `AuthMiddleware` checks them
(S9.4).

Each access token carries its session (`sid`). The session is read by id with
a session of its own (faclab_app; `auth_sessions` has no row-level security)
and kept in memory for at most AUTH_SESSION_STATUS_CACHE_SECONDS, so each
process sees a revocation within that time without a query per request. What
is kept is the session's state, not the answer: its expiry and maximum age are
checked against the clock on every request.
"""

import functools
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from config import config
from src.auth.app.services.session_access import SessionAccess
from src.auth.app.services.token_service import TokenClaims
from src.auth.infra.models import AuthSessionModel
from src.shared.infra.database import app_session_maker

# Past this many sessions in memory, the expired ones are dropped
_PRUNE_ABOVE = 10_000


@dataclass(frozen=True)
class SessionState:
    user_id: int
    tenant_id: UUID
    revoked: bool
    expires_at: datetime
    created_at: datetime | None

    def is_open(self, claims: TokenClaims, now: datetime, max_age: timedelta) -> bool:
        if self.user_id != claims.sub or self.tenant_id != claims.tid:
            return False
        if self.revoked or self.expires_at <= now:
            return False
        return self.created_at is None or self.created_at + max_age > now


class CachedSessionAccess(SessionAccess):
    def __init__(
        self,
        session_maker: Callable[[], sessionmaker[Session]],
        *,
        ttl_seconds: float,
        max_age: timedelta,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = datetime.now,
    ):
        # A factory: the engine is created on the first request
        self._session_maker = session_maker
        self._ttl = ttl_seconds
        self._max_age = max_age
        self._clock = clock
        self._now = now
        self._lock = threading.Lock()
        # sid -> (until when it is trusted, its state; None: no such session)
        self._states: dict[int, tuple[float, SessionState | None]] = {}

    def cached(self, claims: TokenClaims) -> bool | None:
        if claims.sid is None:
            return False
        with self._lock:
            cached = self._states.get(claims.sid)
        if cached is None or cached[0] <= self._clock():
            return None
        return self._answer(cached[1], claims)

    def is_open(self, claims: TokenClaims) -> bool:
        answer = self.cached(claims)
        if answer is not None:
            return answer
        sid = claims.sid
        if sid is None:
            return False
        state = self._load(sid)
        with self._lock:
            if len(self._states) > _PRUNE_ABOVE:
                self._prune()
            self._states[sid] = (self._clock() + self._ttl, state)
        return self._answer(state, claims)

    def forget(self) -> None:
        """Drops what is in memory (tests)"""
        with self._lock:
            self._states.clear()

    def _answer(self, state: SessionState | None, claims: TokenClaims) -> bool:
        return state is not None and state.is_open(claims, self._now(), self._max_age)

    def _prune(self) -> None:
        now = self._clock()
        for sid in [sid for sid, (until, _) in self._states.items() if until <= now]:
            del self._states[sid]

    def _load(self, sid: int) -> SessionState | None:
        with self._session_maker()() as session:
            row = session.execute(
                select(
                    AuthSessionModel.user_id,
                    AuthSessionModel.tenant_id,
                    AuthSessionModel.revoked_at,
                    AuthSessionModel.expires_at,
                    AuthSessionModel.created_at,
                ).where(AuthSessionModel.id == sid)
            ).first()
        if row is None:
            return None
        return SessionState(
            user_id=row.user_id,
            tenant_id=row.tenant_id,
            revoked=row.revoked_at is not None,
            expires_at=row.expires_at,
            created_at=row.created_at,
        )


@functools.cache
def session_access() -> CachedSessionAccess:
    """The one of the process"""
    return CachedSessionAccess(
        app_session_maker,
        ttl_seconds=config.AUTH_SESSION_STATUS_CACHE_SECONDS,
        max_age=timedelta(seconds=config.AUTH_SESSION_MAX_AGE_SECONDS),
    )
