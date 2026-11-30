"""A user's access token is worth what its session is (S9.4): the state of the
session is read by `sid`, kept a few seconds, and checked against the clock on
every request. Through the real `AuthMiddleware`: a closed session answers
`SESSION_ENDED`, one that can't be read `AUTH_UNAVAILABLE`."""

from datetime import datetime, timedelta
from uuid import UUID

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.auth.app.services.session_access import SessionAccess
from src.auth.app.services.token_service import TokenClaims
from src.auth.domain.entities import AuthenticatedUser, Role, User
from src.auth.infra.dependencies import get_current_user
from src.auth.infra.middleware import AuthMiddleware
from src.auth.infra.models import AuthSessionModel, UserModel
from src.auth.infra.session_access import CachedSessionAccess
from src.shared.infra.database import Base
from src.shared.infra.middlewares import ErrorHandlingMiddleware
from src.tenancy.domain.entities import Membership
from src.tenancy.infra.models import TenantModel
from tests.tokens import token_service

TENANT_ID = UUID("00000000-0000-4000-8000-0000000000d1")
OTHER_TENANT = UUID("00000000-0000-4000-8000-0000000000d2")
NOW = datetime(2026, 11, 30, 10, 0)
MAX_AGE = timedelta(hours=12)


class Clock:
    def __init__(self):
        self.seconds = 1000.0
        self.now = NOW

    def advance(self, seconds: float) -> None:
        self.seconds += seconds
        self.now += timedelta(seconds=seconds)


class Sessions:
    """auth_sessions in an in-memory SQLite, counting the reads"""

    def __init__(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(
            self.engine,
            tables=[
                Base.metadata.tables[model.__tablename__]
                for model in (TenantModel, UserModel, AuthSessionModel)
            ],
        )
        self._maker = sessionmaker(self.engine)
        self.reads = 0

    def maker(self) -> sessionmaker[Session]:
        self.reads += 1
        return self._maker

    def add(self, sid: int, **values) -> None:
        row = {
            "id": sid,
            "user_id": 5,
            "tenant_id": TENANT_ID,
            "created_at": NOW - timedelta(hours=1),
            "expires_at": NOW + timedelta(days=7),
        }
        row.update(values)
        with self._maker() as session:
            session.add(AuthSessionModel(**row))
            session.commit()

    def revoke(self, sid: int) -> None:
        with self._maker() as session:
            model = session.get(AuthSessionModel, sid)
            assert model is not None
            model.revoked_at = NOW
            session.commit()


def _claims(sid: int | None = 1, *, sub: int = 5, tid: UUID = TENANT_ID):
    return TokenClaims(
        sub=sub,
        username="caja",
        typ="access",
        iat=0,
        exp=0,
        iss="faclab-core",
        role=int(Role.CASHIER),
        tid=tid,
        sid=sid,
    )


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def sessions() -> Sessions:
    return Sessions()


def _access(sessions: Sessions, clock: Clock, ttl: float = 5) -> CachedSessionAccess:
    return CachedSessionAccess(
        sessions.maker,
        ttl_seconds=ttl,
        max_age=MAX_AGE,
        clock=lambda: clock.seconds,
        now=lambda: clock.now,
    )


def test_an_open_session_is_read_once_within_the_cache(sessions, clock):
    sessions.add(1)
    access = _access(sessions, clock)

    assert access.cached(_claims()) is None
    assert access.is_open(_claims()) is True
    assert access.cached(_claims()) is True
    assert access.is_open(_claims()) is True
    assert sessions.reads == 1


def test_a_revoked_session_stops_its_tokens_once_the_cache_expires(sessions, clock):
    sessions.add(1)
    access = _access(sessions, clock)
    assert access.is_open(_claims()) is True

    sessions.revoke(1)
    clock.advance(4)
    assert access.is_open(_claims()) is True  # still in memory
    clock.advance(2)
    assert access.is_open(_claims()) is False
    assert sessions.reads == 2


def test_without_cache_every_request_reads_the_session(sessions, clock):
    sessions.add(1)
    access = _access(sessions, clock, ttl=0)

    assert access.is_open(_claims()) is True
    sessions.revoke(1)
    assert access.cached(_claims()) is None
    assert access.is_open(_claims()) is False


def test_a_session_past_its_maximum_age_is_closed_even_from_memory(sessions, clock):
    sessions.add(1, created_at=NOW - MAX_AGE + timedelta(seconds=2))
    access = _access(sessions, clock)
    assert access.is_open(_claims()) is True

    clock.advance(3)
    # Still cached, but the age is checked against the clock
    assert access.cached(_claims()) is False


def test_an_expired_session_is_closed(sessions, clock):
    sessions.add(1, expires_at=NOW - timedelta(seconds=1))

    assert _access(sessions, clock).is_open(_claims()) is False


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param(_claims(sub=6), id="another user"),
        pytest.param(_claims(tid=OTHER_TENANT), id="another tenant"),
        pytest.param(_claims(sid=2), id="unknown session"),
        pytest.param(_claims(sid=None), id="no session"),
    ],
)
def test_a_token_only_opens_its_own_session(sessions, clock, claims):
    sessions.add(1)

    assert _access(sessions, clock).is_open(claims) is False


class FakeSessions(SessionAccess):
    def __init__(self):
        self.open = True
        self.fails = False
        self.cache: bool | None = None

    def cached(self, claims: TokenClaims) -> bool | None:
        return self.cache

    def is_open(self, claims: TokenClaims) -> bool:
        if self.fails:
            raise RuntimeError("database down")
        return self.open


def _client(sessions: SessionAccess | None) -> TestClient:
    app = FastAPI()

    @app.get("/me")
    def me(user: AuthenticatedUser = Depends(get_current_user)) -> dict:
        return {"id": user.id, "sid": user.session_id}

    app.add_middleware(ErrorHandlingMiddleware)
    app.add_middleware(AuthMiddleware, token_service=token_service(), sessions=sessions)
    return TestClient(app)


def _headers(session_id: int = 1) -> dict[str, str]:
    user = User(id=5, username="caja", email="caja@test.local", password_hash="x")
    membership = Membership(tenant_id=TENANT_ID, user_id=5, role=Role.CASHIER)
    pair = token_service().issue_pair(user, membership, session_id, "jti")
    return {"Authorization": f"Bearer {pair.access_token}"}


def _code(response) -> str:
    return response.json()["errors"][0]["code"]


def test_the_middleware_lets_a_token_of_an_open_session_through():
    response = _client(FakeSessions()).get("/me", headers=_headers())

    assert response.status_code == 200
    assert response.json() == {"id": 5, "sid": 1}


def test_a_token_of_a_closed_session_answers_session_ended():
    sessions = FakeSessions()
    sessions.open = False

    response = _client(sessions).get("/me", headers=_headers())

    assert response.status_code == 401
    assert _code(response) == "SESSION_ENDED"


def test_a_closed_session_in_memory_answers_without_reading():
    sessions = FakeSessions()
    sessions.cache = False
    sessions.fails = True  # would fail if it read

    response = _client(sessions).get("/me", headers=_headers())

    assert _code(response) == "SESSION_ENDED"


def test_a_session_that_cant_be_read_fails_closed():
    sessions = FakeSessions()
    sessions.fails = True

    response = _client(sessions).get("/me", headers=_headers())

    # Refused, but not as an ended session: the client doesn't log out
    assert response.status_code == 503
    assert _code(response) == "AUTH_UNAVAILABLE"


def test_without_the_check_a_token_is_good_until_it_expires():
    response = _client(None).get("/me", headers=_headers(session_id=999))

    assert response.status_code == 200


def test_no_token_answers_401():
    response = _client(FakeSessions()).get("/me")

    assert response.status_code == 401
    assert _code(response) == "AUTHENTICATION_REQUIRED"
