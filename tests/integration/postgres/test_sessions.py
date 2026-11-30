"""Sessions and passwords against PostgreSQL (S9.4).

An access token is worth what its session is: a logout, a removal or a change
of role, branches or password stops it at once (the cache is 0 in tests;
`test_session_access.py` covers it), and a session ends at its maximum age
however often it refreshes. New passwords follow the policy and every byte
counts. The user sees and closes their sessions; an admin closes a user's.
API responses are never cached."""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from passlib.context import CryptContext
from sqlalchemy import text

from config import config
from src.auth.infra.cookies import LEGACY_REFRESH_COOKIE, SECURE_REFRESH_COOKIE
from tests.integration.postgres.api import Api, make_branch

# Plain bcrypt, the scheme before S9.4
bcrypt = CryptContext(schemes=["bcrypt"])
PASSWORD = "Granos-de-Cafe-2026"
# 73 bytes: bcrypt alone would only read the first 72
LONG_PASSWORD = "Granos-de-Cafe-2026-" * 3 + "Molido-tostad"
BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/142.0 Safari/537.36"


@pytest.fixture
def admin_api(client, admin) -> Api:
    return Api(client, admin)


@pytest.fixture
def cashier(admin_api) -> dict:
    return admin_api.post(
        "/api/admin/users",
        {
            "username": "caja1",
            "email": "caja1@test.local",
            "password": PASSWORD,
            "role": 5,
        },
    )


def _login(client, password: str = PASSWORD, username: str = "caja1"):
    # A browser of its own: a separate cookie jar
    return TestClient(client.app).post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"User-Agent": BROWSER},
    )


def _bearer(client, password: str = PASSWORD) -> dict[str, str]:
    response = _login(client, password)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


def _code(response) -> str:
    return response.json()["errors"][0]["code"]


def _me(client, headers):
    return client.get("/api/auth/me", headers=headers)


def _set_cookie(response, name: str) -> str | None:
    """The Set-Cookie line of that cookie, if the response has one"""
    for line in response.headers.get_list("set-cookie"):
        if line.startswith(f"{name}="):
            return line
    return None


def _cookie_value(line: str) -> str:
    return line.split(";", 1)[0].split("=", 1)[1]


# The access token dies with its session (S-18, ASVS 7.4.1)


def test_a_logout_stops_the_access_token(client, cashier):
    browser = TestClient(client.app)
    login = browser.post(
        "/api/auth/login", json={"username": "caja1", "password": PASSWORD}
    )
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}
    assert _me(client, headers).status_code == 200

    assert browser.post("/api/auth/logout").status_code == 204

    response = _me(client, headers)
    assert (response.status_code, _code(response)) == (401, "SESSION_ENDED")


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda api, id: api.post(f"/api/admin/users/{id}/deactivate"),
                     id="removed"),
        pytest.param(lambda api, id: api.put(f"/api/admin/users/{id}/role", {"role": 4}),
                     id="new role"),
        pytest.param(lambda api, id: api.post(f"/api/admin/users/{id}/revoke-sessions"),
                     id="sessions closed by an admin"),
    ],
)  # fmt: skip
def test_an_admins_change_stops_the_users_tokens(client, admin_api, cashier, change):
    headers = _bearer(client)

    change(admin_api, cashier["id"])

    response = _me(client, headers)
    assert (response.status_code, _code(response)) == (401, "SESSION_ENDED")


def test_new_branches_stop_the_users_tokens(client, admin_api, cashier):
    headers = _bearer(client)
    branch = make_branch(admin_api)

    admin_api.put(
        f"/api/admin/users/{cashier['id']}/branches", {"branchIds": [branch["id"]]}
    )

    assert _code(_me(client, headers)) == "SESSION_ENDED"
    # Logging in again gives a token with the new branches
    assert _me(client, _bearer(client)).status_code == 200


def test_a_new_password_stops_every_other_session(client, cashier):
    here, elsewhere = _bearer(client), _bearer(client)

    response = client.post(
        "/api/auth/change-password",
        json={"currentPassword": PASSWORD, "newPassword": "Tostado-Medio-77"},
        headers=here,
    )

    assert response.status_code == 204
    assert _me(client, here).status_code == 200
    assert _code(_me(client, elsewhere)) == "SESSION_ENDED"


def test_invoicing_asks_whether_the_session_is_open(client, cashier):
    browser = TestClient(client.app)
    login = browser.post(
        "/api/auth/login", json={"username": "caja1", "password": PASSWORD}
    )
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}

    assert client.get("/api/auth/session", headers=headers).status_code == 204
    browser.post("/api/auth/logout")
    ended = client.get("/api/auth/session", headers=headers)
    assert (ended.status_code, _code(ended)) == (401, "SESSION_ENDED")
    anonymous = client.get("/api/auth/session")
    assert (anonymous.status_code, _code(anonymous)) == (401, "AUTHENTICATION_REQUIRED")


# A maximum age (S-19, ASVS 7.3.2)


def test_a_session_ends_at_its_maximum_age_however_often_it_refreshes(
    client, cashier, pg_engine
):
    browser = TestClient(client.app)
    login = browser.post(
        "/api/auth/login", json={"username": "caja1", "password": PASSWORD}
    )
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}
    # Its cookie lasts as long as the session may: 12 hours, not 7 days
    cookie = _set_cookie(login, LEGACY_REFRESH_COOKIE)
    assert cookie is not None and "Max-Age=43200;" in cookie
    # Refreshed a moment ago, opened 12 hours ago
    assert browser.post("/api/auth/refresh").status_code == 200
    opened = datetime.now() - timedelta(seconds=config.AUTH_SESSION_MAX_AGE_SECONDS + 1)
    with pg_engine.begin() as connection:
        connection.execute(
            text("UPDATE auth_sessions SET created_at = :opened"), {"opened": opened}
        )

    refresh = browser.post("/api/auth/refresh")
    assert (refresh.status_code, _code(refresh)) == (401, "INVALID_TOKEN")
    assert _code(_me(client, headers)) == "SESSION_ENDED"


# Passwords (S-20, ASVS 6.2.4, 6.2.8, 6.2.11)


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        ("iloveyou2026", "common"),
        ("Password2026!", "common"),
        ("Caja1-de-la-tienda", "context"),  # the username
        ("Faclab-Caja-2026", "context"),
        ("corto-2026", "too_short"),
    ],
)
def test_a_weak_password_is_refused(client, cashier, password, reason):
    response = client.post(
        "/api/auth/change-password",
        json={"currentPassword": PASSWORD, "newPassword": password},
        headers=_bearer(client),
    )

    assert response.status_code == 422
    error = response.json()["errors"][0]
    assert (error["code"], error["reason"]) == ("WEAK_PASSWORD", reason)


def test_a_password_with_the_companys_ruc_is_refused(client, admin_api, tenant):
    ruc = admin_api.get("/api/auth/me")["tenant"]["ruc"]

    error = admin_api.error(
        "POST",
        "/api/admin/users",
        422,
        json={
            "username": "caja2",
            "email": "caja2@test.local",
            "password": f"x-{ruc}-y",
            "role": 5,
        },
    )

    assert (error["code"], error["reason"]) == ("WEAK_PASSWORD", "context")


def test_every_byte_of_a_long_password_counts(client, admin_api, pg_engine):
    assert len(LONG_PASSWORD.encode()) == 73
    admin_api.post(
        "/api/admin/users",
        {
            "username": "caja2",
            "email": "caja2@test.local",
            "password": LONG_PASSWORD,
            "role": 5,
        },
    )

    assert _login(client, LONG_PASSWORD, "caja2").status_code == 200
    assert _login(client, LONG_PASSWORD[:72], "caja2").status_code == 401
    assert _login(client, LONG_PASSWORD[:72] + "X", "caja2").status_code == 401


def test_a_hash_of_plain_bcrypt_is_replaced_at_login(client, cashier, pg_engine):
    with pg_engine.begin() as connection:
        connection.execute(
            text("UPDATE users SET password_hash = :hash WHERE username = 'caja1'"),
            {"hash": bcrypt.hash(PASSWORD)},
        )

    assert _login(client).status_code == 200

    with pg_engine.connect() as connection:
        stored = connection.scalar(
            text("SELECT password_hash FROM users WHERE username = 'caja1'")
        )
    assert stored.startswith("$bcrypt-sha256$")
    assert _login(client).status_code == 200


# The user's sessions (ASVS 7.4.5, 7.5.2)


def test_the_user_sees_their_sessions_and_closes_the_others(client, cashier):
    here, elsewhere = _bearer(client), _bearer(client)

    sessions = client.get("/api/auth/sessions", headers=here).json()["data"]
    assert len(sessions) == 2
    current = [session for session in sessions if session["current"]]
    assert len(current) == 1
    assert sessions[0]["userAgent"] == BROWSER
    assert sessions[0]["tenantName"]
    assert sessions[0]["ipAddress"]

    wrong = client.post(
        "/api/auth/sessions/revoke-others",
        json={"password": "Otra-Clave-Mala-1"},
        headers=here,
    )
    assert (wrong.status_code, _code(wrong)) == (401, "INVALID_CREDENTIALS")
    assert _me(client, elsewhere).status_code == 200

    closed = client.post(
        "/api/auth/sessions/revoke-others", json={"password": PASSWORD}, headers=here
    )
    assert closed.json()["data"] == {"revoked": 1}
    assert _me(client, here).status_code == 200
    assert _code(_me(client, elsewhere)) == "SESSION_ENDED"
    assert len(client.get("/api/auth/sessions", headers=here).json()["data"]) == 1


def test_the_user_closes_one_session_and_only_their_own(client, admin_api, cashier):
    here, elsewhere = _bearer(client), _bearer(client)
    sessions = client.get("/api/auth/sessions", headers=here).json()["data"]
    [other] = [session for session in sessions if not session["current"]]
    admins = client.get("/api/auth/sessions", headers=admin_api.headers).json()["data"]

    foreign = client.post(
        f"/api/auth/sessions/{admins[0]['id']}/revoke",
        json={"password": PASSWORD},
        headers=here,
    )
    assert (foreign.status_code, _code(foreign)) == (404, "NOT_FOUND")

    closed = client.post(
        f"/api/auth/sessions/{other['id']}/revoke",
        json={"password": PASSWORD},
        headers=here,
    )
    assert closed.json()["data"] == {"revoked": 1}
    assert _code(_me(client, elsewhere)) == "SESSION_ENDED"
    assert _me(client, admin_api.headers).status_code == 200


def test_opening_one_session_too_many_closes_the_oldest(client, cashier):
    first = _bearer(client)
    for _ in range(config.AUTH_MAX_SESSIONS_PER_USER):
        last = _bearer(client)

    assert _code(_me(client, first)) == "SESSION_ENDED"
    assert _me(client, last).status_code == 200
    sessions = client.get("/api/auth/sessions", headers=last).json()["data"]
    assert len(sessions) == config.AUTH_MAX_SESSIONS_PER_USER


# Cookies and caches (S-35, S-22)


def test_the_refresh_cookie_takes_the_secure_prefix_and_reads_the_old_name(
    client, cashier, monkeypatch
):
    login = _login(client)
    old_name = _set_cookie(login, LEGACY_REFRESH_COOKIE)
    assert old_name is not None
    monkeypatch.setattr(config, "AUTH_COOKIE_SECURE", True)

    # A browser still holding the cookie of before the deploy
    refresh = TestClient(client.app).post(
        "/api/auth/refresh",
        headers={"Cookie": f"{LEGACY_REFRESH_COOKIE}={_cookie_value(old_name)}"},
    )

    assert refresh.status_code == 200
    new_cookie = _set_cookie(refresh, SECURE_REFRESH_COOKIE)
    assert new_cookie is not None
    assert "Secure" in new_cookie and "HttpOnly" in new_cookie
    # The old one is deleted
    old_cookie = _set_cookie(refresh, LEGACY_REFRESH_COOKIE)
    assert old_cookie is not None and "Max-Age=0" in old_cookie
    # And the new one works
    again = TestClient(client.app).post(
        "/api/auth/refresh",
        headers={"Cookie": f"{SECURE_REFRESH_COOKIE}={_cookie_value(new_cookie)}"},
    )
    assert again.status_code == 200


def test_api_responses_are_never_cached(client, cashier):
    login = _login(client)
    me = _me(client, {"Authorization": f"Bearer {login.json()['data']['accessToken']}"})
    jwks = client.get("/.well-known/jwks.json")

    assert login.headers["cache-control"] == "no-store"
    assert me.headers["cache-control"] == "no-store"
    assert client.get("/api/admin/products").headers["cache-control"] == "no-store"
    # The public keys may be cached
    assert jwks.headers["cache-control"].startswith("public")
