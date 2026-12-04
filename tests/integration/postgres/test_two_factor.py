"""The second factor on PostgreSQL (S9.5): an admin and a platform operator
can't log in without the code, a code works once and an expired one is
refused, wrong codes lock like wrong passwords, the user turns it on and off
from their account, and its reset is audited."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from config import config
from src.audit.infra.models import AuditLogModel
from src.auth.domain.entities import Role
from src.auth.infra.models import (
    AuthSessionModel,
    UserModel,
    UserRecoveryCodeModel,
    UserTwoFactorModel,
)
from src.auth.infra.password_hasher import BcryptPasswordHasher
from src.platform_console.infra.models import PlatformOperatorModel
from src.tenancy.infra.models import MembershipModel
from tests.integration.postgres.api import Api
from tests.integration.postgres.tenants import OTHER_TENANT_RUC, ensure_tenant
from tests.integration.postgres.two_factor import SECRET, enroll, fresh_code
from tests.two_factor import totp_code

PASSWORD = "Granos-de-Cafe-2026"
LOGIN = "/api/auth/login"
VERIFY = "/api/auth/login/two-factor"
SETUP = "/api/auth/login/two-factor/setup"
ENROLL = "/api/auth/login/two-factor/enroll"
PLATFORM_LOGIN = "/api/platform/auth/login"


@pytest.fixture(autouse=True)
def _admins_must_have_it(monkeypatch):
    """As in staging and production (local and the other tests turn it off)"""
    monkeypatch.setattr(config, "AUTH_TWO_FACTOR_REQUIRED_ROLES", ["ADMIN"])


@pytest.fixture
def admin_api(client, admin) -> Api:
    return Api(client, admin)


def _create(admin_api: Api, username: str, role: Role) -> int:
    return admin_api.post(
        "/api/admin/users",
        {
            "username": username,
            "email": f"{username}@test.local",
            "password": PASSWORD,
            "role": int(role),
        },
    )["id"]


def _browser(client) -> TestClient:
    """A browser of its own: a separate cookie jar"""
    return TestClient(client.app)


def _login(browser: TestClient, username: str, password: str = PASSWORD):
    return browser.post(LOGIN, json={"username": username, "password": password})


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _code(response) -> str:
    return response.json()["errors"][0]["code"]


def _challenge(browser: TestClient, username: str) -> dict:
    response = _login(browser, username)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert set(data) == {"twoFactorToken", "expiresIn", "step"}
    return data


def _verify(browser: TestClient, token: str, **body):
    return browser.post(VERIFY, json=body, headers=_bearer(token))


def _audit(engine: Engine, action: str) -> list[AuditLogModel]:
    with Session(bind=engine) as session:
        return list(
            session.scalars(select(AuditLogModel).where(AuditLogModel.action == action))
        )


# A company's login


def test_an_admin_without_it_must_set_it_up_before_entering(client, admin_api):
    _create(admin_api, "jefa", Role.ADMIN)
    browser = _browser(client)

    challenge = _challenge(browser, "jefa")

    assert challenge["step"] == "enroll"
    # No session yet: neither a token nor a refresh cookie
    assert not browser.cookies
    assert (
        _verify(browser, challenge["twoFactorToken"], code="123456").status_code == 401
    )

    setup = browser.post(SETUP, headers=_bearer(challenge["twoFactorToken"]))
    assert setup.status_code == 200, setup.text
    secret = setup.json()["data"]["secret"]
    assert setup.json()["data"]["qrSvg"].startswith("data:image/svg+xml")
    enrolled = browser.post(
        ENROLL,
        json={"code": totp_code(secret)},
        headers=_bearer(challenge["twoFactorToken"]),
    )

    assert enrolled.status_code == 200, enrolled.text
    data = enrolled.json()["data"]
    assert len(data["recoveryCodes"]) == 10
    me = browser.get("/api/auth/me", headers=_bearer(data["login"]["accessToken"]))
    assert me.status_code == 200
    # The refresh cookie of the new session
    assert browser.post("/api/auth/refresh").status_code == 200


def test_an_admin_with_it_enters_with_a_code_only(client, admin_api, pg_engine):
    _create(admin_api, "jefa", Role.ADMIN)
    enroll(pg_engine, "jefa")
    browser = _browser(client)

    challenge = _challenge(browser, "jefa")
    assert challenge["step"] == "verify"
    wrong = _verify(browser, challenge["twoFactorToken"], code="000000")
    right = _verify(
        browser, challenge["twoFactorToken"], code=fresh_code(pg_engine, "jefa")
    )

    assert (wrong.status_code, _code(wrong)) == (401, "INVALID_TWO_FACTOR_CODE")
    assert right.status_code == 200, right.text
    assert right.json()["data"]["accessToken"]


def test_a_code_works_once(client, admin_api, pg_engine):
    _create(admin_api, "jefa", Role.ADMIN)
    enroll(pg_engine, "jefa")
    code = fresh_code(pg_engine, "jefa")
    first = _verify(
        _browser(client),
        _challenge(_browser(client), "jefa")["twoFactorToken"],
        code=code,
    )

    again = _verify(
        _browser(client),
        _challenge(_browser(client), "jefa")["twoFactorToken"],
        code=code,
    )

    assert first.status_code == 200
    assert (again.status_code, _code(again)) == (401, "INVALID_TWO_FACTOR_CODE")


def test_an_expired_code_is_refused(client, admin_api, pg_engine):
    _create(admin_api, "jefa", Role.ADMIN)
    enroll(pg_engine, "jefa")
    browser = _browser(client)
    token = _challenge(browser, "jefa")["twoFactorToken"]

    response = _verify(browser, token, code=totp_code(SECRET, offset=-3))

    assert (response.status_code, _code(response)) == (401, "INVALID_TWO_FACTOR_CODE")


def test_a_recovery_code_works_once(client, admin_api, pg_engine):
    _create(admin_api, "jefa", Role.ADMIN)
    browser = _browser(client)
    token = _challenge(browser, "jefa")["twoFactorToken"]
    secret = browser.post(SETUP, headers=_bearer(token)).json()["data"]["secret"]
    codes = browser.post(
        ENROLL, json={"code": totp_code(secret)}, headers=_bearer(token)
    ).json()["data"]["recoveryCodes"]

    first = _verify(
        browser, _challenge(browser, "jefa")["twoFactorToken"], recoveryCode=codes[0]
    )
    again = _verify(
        browser, _challenge(browser, "jefa")["twoFactorToken"], recoveryCode=codes[0]
    )

    assert first.status_code == 200, first.text
    assert (again.status_code, _code(again)) == (401, "INVALID_TWO_FACTOR_CODE")
    with Session(bind=pg_engine) as session:
        codes_hashed = session.scalars(select(UserRecoveryCodeModel.code_hash)).all()
    assert codes[0] not in codes_hashed


def test_wrong_codes_lock_the_user_like_wrong_passwords(client, admin_api, pg_engine):
    _create(admin_api, "jefa", Role.ADMIN)
    enroll(pg_engine, "jefa")
    browser = _browser(client)
    assert _login(browser, "jefa", "Wrong-password-1").status_code == 401
    token = _challenge(browser, "jefa")["twoFactorToken"]
    for _ in range(config.LOGIN_MAX_FAILURES_PER_USER - 1):
        assert _verify(browser, token, code="000000").status_code == 401

    locked = _verify(browser, token, code=fresh_code(pg_engine, "jefa"))

    assert (locked.status_code, _code(locked)) == (429, "LOGIN_LOCKED")
    assert _login(browser, "jefa").status_code == 429


def test_the_token_of_the_password_step_is_no_access_token(client, admin_api):
    _create(admin_api, "jefa", Role.ADMIN)
    token = _challenge(_browser(client), "jefa")["twoFactorToken"]

    response = client.get("/api/auth/me", headers=_bearer(token))

    assert response.status_code == 401


def test_a_cashier_logs_in_with_the_password_alone(client, admin_api):
    _create(admin_api, "caja1", Role.CASHIER)

    response = _login(_browser(client), "caja1")

    assert response.status_code == 200
    assert response.json()["data"]["accessToken"]


def test_switched_off_an_admin_logs_in_with_the_password(
    client, admin_api, monkeypatch
):
    monkeypatch.setattr(config, "AUTH_TWO_FACTOR_ENABLED", False)
    _create(admin_api, "jefa", Role.ADMIN)

    response = _login(_browser(client), "jefa")

    assert response.json()["data"]["accessToken"]


def test_a_new_tenant_as_admin_needs_the_factor_to_switch(client, admin_api, pg_engine):
    """Logged in as a cashier, then made admin of another company: the switch
    is refused and the current session goes on"""
    _create(admin_api, "caja1", Role.CASHIER)
    browser = _browser(client)
    token = _login(browser, "caja1").json()["data"]["accessToken"]
    other = ensure_tenant(pg_engine, OTHER_TENANT_RUC)
    with Session(bind=pg_engine) as session:
        user_id = session.scalar(
            select(UserModel.id).where(UserModel.username == "caja1")
        )
        session.add(
            MembershipModel(
                tenant_id=other, user_id=user_id, role=int(Role.ADMIN), active=True
            )
        )
        session.commit()

    switch = browser.post(
        "/api/auth/select-tenant", json={"tenantId": str(other)}, headers=_bearer(token)
    )

    assert (switch.status_code, _code(switch)) == (403, "TWO_FACTOR_REQUIRED")
    assert browser.get("/api/auth/me", headers=_bearer(token)).status_code == 200


# The user's own second factor


def test_the_user_turns_it_on_and_off_from_the_account(client, admin_api, pg_engine):
    _create(admin_api, "caja1", Role.CASHIER)
    browser = _browser(client)
    me = _bearer(_login(browser, "caja1").json()["data"]["accessToken"])
    status = browser.get("/api/auth/two-factor", headers=me).json()["data"]
    assert status == {
        "enabled": False,
        "enabledAt": None,
        "recoveryCodesLeft": 0,
        "required": False,
    }

    wrong = browser.post(
        "/api/auth/two-factor/setup", json={"password": "Wrong-password-1"}, headers=me
    )
    assert (wrong.status_code, _code(wrong)) == (401, "INVALID_CREDENTIALS")
    secret = browser.post(
        "/api/auth/two-factor/setup", json={"password": PASSWORD}, headers=me
    ).json()["data"]["secret"]
    codes = browser.post(
        "/api/auth/two-factor/enable", json={"code": totp_code(secret)}, headers=me
    ).json()["data"]["recoveryCodes"]
    status = browser.get("/api/auth/two-factor", headers=me).json()["data"]
    assert (status["enabled"], status["recoveryCodesLeft"]) == (True, 10)
    # From now on the cashier's login asks for it
    assert _challenge(_browser(client), "caja1")["step"] == "verify"

    # Lost the phone, kept the codes: off with the password and one of them
    without_code = browser.post(
        "/api/auth/two-factor/disable", json={"password": PASSWORD}, headers=me
    )
    assert without_code.status_code == 422
    off = browser.post(
        "/api/auth/two-factor/disable",
        json={"password": PASSWORD, "recoveryCode": codes[3]},
        headers=me,
    )
    assert off.status_code == 204, off.text
    assert (
        browser.get("/api/auth/two-factor", headers=me).json()["data"]["enabled"]
        is False
    )
    with Session(bind=pg_engine) as session:
        assert session.scalar(select(UserRecoveryCodeModel.id)) is None


def test_new_recovery_codes_need_a_code(client, admin_api, pg_engine):
    _create(admin_api, "caja1", Role.CASHIER)
    enroll(pg_engine, "caja1")
    browser = _browser(client)
    me = _bearer(
        _verify(
            browser,
            _challenge(browser, "caja1")["twoFactorToken"],
            code=fresh_code(pg_engine, "caja1"),
        ).json()["data"]["accessToken"]
    )

    response = browser.post(
        "/api/auth/two-factor/recovery-codes",
        json={"password": PASSWORD, "code": fresh_code(pg_engine, "caja1")},
        headers=me,
    )

    assert response.status_code == 200, response.text
    assert len(response.json()["data"]["recoveryCodes"]) == 10


# Reset (a lost phone and no codes)


def _sessions(engine: Engine, username: str) -> list[AuthSessionModel]:
    with Session(bind=engine) as session:
        return list(
            session.scalars(
                select(AuthSessionModel)
                .join(UserModel, UserModel.id == AuthSessionModel.user_id)
                .where(UserModel.username == username)
                .where(AuthSessionModel.revoked_at.is_(None))
            )
        )


def test_an_admin_resets_a_users_second_factor_and_it_is_audited(
    client, admin_api, pg_engine
):
    user_id = _create(admin_api, "caja1", Role.CASHIER)
    enroll(pg_engine, "caja1")
    browser = _browser(client)
    _verify(
        browser,
        _challenge(browser, "caja1")["twoFactorToken"],
        code=fresh_code(pg_engine, "caja1"),
    )
    assert _sessions(pg_engine, "caja1")
    users = admin_api.get("/api/admin/users")
    assert {u["username"]: u["twoFactorEnabled"] for u in users}["caja1"]

    reset = admin_api.post(f"/api/admin/users/{user_id}/reset-two-factor", {})

    assert reset["twoFactorEnabled"] is False
    assert _sessions(pg_engine, "caja1") == []
    [entry] = _audit(pg_engine, "user.two_factor_reset")
    assert entry.resource_id == user_id
    # The next login is the password alone again (a cashier needn't have it)
    assert _login(_browser(client), "caja1").json()["data"]["accessToken"]


def test_the_reset_needs_a_factor_and_is_not_for_oneself(client, admin_api, admin):
    user_id = _create(admin_api, "caja1", Role.CASHIER)
    me = client.get("/api/auth/me", headers=admin).json()["data"]["id"]

    none = client.post(f"/api/admin/users/{user_id}/reset-two-factor", headers=admin)
    own = client.post(f"/api/admin/users/{me}/reset-two-factor", headers=admin)

    assert (none.status_code, _code(none)) == (409, "TWO_FACTOR_NOT_ENABLED")
    assert (own.status_code, _code(own)) == (409, "CANNOT_RESET_OWN_TWO_FACTOR")


# The platform console


def _operator(engine: Engine, username: str = "ops") -> None:
    with Session(bind=engine) as session:
        user = UserModel(
            username=username,
            email=f"{username}@faclab.test",
            password_hash=BcryptPasswordHasher().hash(PASSWORD),
            is_active=True,
        )
        session.add(user)
        session.flush()
        session.add(PlatformOperatorModel(user_id=user.id, is_active=True))
        session.commit()


@pytest.mark.parametrize("enabled", [True, False])
def test_an_operator_never_enters_without_the_code(
    client, pg_engine, monkeypatch, enabled
):
    # The companies' switch doesn't reach the console
    monkeypatch.setattr(config, "AUTH_TWO_FACTOR_ENABLED", enabled)
    _operator(pg_engine)

    first = client.post(PLATFORM_LOGIN, json={"username": "ops", "password": PASSWORD})

    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["step"] == "enroll" and "accessToken" not in data
    token = data["twoFactorToken"]
    # A company's second step doesn't take the console's token
    assert _verify(client, token, code="123456").status_code == 401
    secret = client.post(
        f"{PLATFORM_LOGIN}/two-factor/setup", headers=_bearer(token)
    ).json()["data"]["secret"]
    enrolled = client.post(
        f"{PLATFORM_LOGIN}/two-factor/enroll",
        json={"code": totp_code(secret)},
        headers=_bearer(token),
    )
    assert enrolled.status_code == 200, enrolled.text
    console = _bearer(enrolled.json()["data"]["login"]["accessToken"])
    assert client.get("/api/platform/tenants", headers=console).status_code == 200


def test_the_cli_resets_an_operators_second_factor(client, pg_engine, tenant):
    from src.platform_console.cli import main

    _operator(pg_engine)
    enroll(pg_engine, "ops")
    with Session(bind=pg_engine) as session:
        user_id = session.scalar(
            select(UserModel.id).where(UserModel.username == "ops")
        )
        session.add(
            MembershipModel(
                tenant_id=tenant, user_id=user_id, role=int(Role.VIEWER), active=True
            )
        )
        session.commit()

    assert main(["two-factor-reset", "--username", "ops", "--by", "soporte"]) == 0

    with Session(bind=pg_engine) as session:
        assert session.scalar(select(UserTwoFactorModel.id)) is None
    [entry] = _audit(pg_engine, "user.two_factor_reset")
    assert (entry.tenant_id, entry.actor_name, entry.source) == (
        tenant,
        "soporte",
        "task",
    )
    # Again: nothing left to reset
    assert main(["two-factor-reset", "--username", "ops", "--by", "soporte"]) == 1
    first = client.post(PLATFORM_LOGIN, json={"username": "ops", "password": PASSWORD})
    assert first.json()["data"]["step"] == "enroll"


def test_an_admin_of_the_operators_company_cannot_reset_it(
    client, admin, pg_engine, tenant
):
    _operator(pg_engine)
    enroll(pg_engine, "ops")
    with Session(bind=pg_engine) as session:
        user_id = session.scalar(
            select(UserModel.id).where(UserModel.username == "ops")
        )
        session.add(
            MembershipModel(
                tenant_id=tenant, user_id=user_id, role=int(Role.VIEWER), active=True
            )
        )
        session.commit()

    response = client.post(
        f"/api/admin/users/{user_id}/reset-two-factor", headers=admin
    )

    assert (response.status_code, _code(response)) == (409, "USER_IS_PLATFORM_OPERATOR")
    with Session(bind=pg_engine) as session:
        assert session.scalar(select(UserTwoFactorModel.id)) is not None
