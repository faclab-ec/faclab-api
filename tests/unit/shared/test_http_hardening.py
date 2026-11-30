import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

import main  # configures logging at import, so caplog's handler comes after it
from config import config
from src.auth.domain.entities import Role, User
from src.shared.infra.middlewares import (
    BodySizeLimitMiddleware,
    ErrorHandlingMiddleware,
    SecurityHeadersMiddleware,
)
from src.tenancy.domain.entities import Membership
from tests.tokens import sign_token, token_service


def _access_token() -> str:
    user = User(id=1, username="ana", email="ana@example.com", password_hash="h")
    membership = Membership(tenant_id=uuid4(), user_id=1, role=Role.ADMIN)
    return token_service().issue_pair(user, membership, 1, "jti").access_token


def test_a_token_without_tenant_must_log_in_again():
    now = datetime.now(UTC)
    legacy = sign_token(
        {
            "sub": "1",
            "sid": 1,
            "username": "ana",
            "role": int(Role.ADMIN),
            "typ": "access",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
            "iss": config.JWT_ISSUER,
            "aud": config.JWT_AUDIENCE,
        }
    )

    response = TestClient(main.app).get(
        "/api/admin/products", headers={"Authorization": f"Bearer {legacy}"}
    )

    assert response.status_code == 401
    assert response.json()["errors"][0]["code"] == "TENANT_REQUIRED"


def test_a_rejected_new_password_does_not_reach_the_log(caplog):
    # Over the request's limit: refused before any handler (the policy, S9.4,
    # answers the rest)
    secret = "Sh0rtPw" * 147
    with caplog.at_level(logging.DEBUG):
        response = TestClient(main.app).post(
            "/api/auth/change-password",
            json={"currentPassword": "whatever-1", "newPassword": secret},
            headers={"Authorization": f"Bearer {_access_token()}"},
        )

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "body.newPassword"
    logged = [str(record.msg) for record in caplog.records]
    assert any("request_validation_error" in line for line in logged)
    assert not any(secret in line for line in logged)


def test_responses_carry_security_headers():
    response = TestClient(main.app).get("/health/live")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"


# Body size limit


def _limited_app(max_bytes: int = 10, limits: dict[str, int] | None = None):
    class Body(BaseModel):
        text: str

    app = FastAPI()

    @app.post("/echo")
    def echo(body: Body) -> dict:
        return {"text": body.text}

    @app.post("/upload")
    def upload(body: Body) -> dict:
        return {"text": body.text}

    app.add_middleware(ErrorHandlingMiddleware)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=max_bytes, limits=limits)
    app.add_middleware(SecurityHeadersMiddleware)
    return app


def _send(app, chunks: list[bytes], content_length: int | None, path: str = "/echo"):
    """Raw ASGI request, so the body can arrive in chunks without a length."""
    headers = [(b"content-type", b"application/json")]
    if content_length is not None:
        headers.append((b"content-length", str(content_length).encode()))
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers,
        "scheme": "http",
        "server": ("test", 80),
        "client": ("test", 1234),
        "root_path": "",
    }
    pending = [
        {"type": "http.request", "body": chunk, "more_body": i < len(chunks) - 1}
        for i, chunk in enumerate(chunks)
    ]
    sent: list[dict] = []

    async def receive():
        return pending.pop(0) if pending else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(
        m.get("body", b"") for m in sent if m["type"] == "http.response.body"
    )
    return start["status"], json.loads(body), dict(start["headers"])


def test_a_declared_body_over_the_limit_gets_413():
    payload = json.dumps({"text": "far too long"}).encode()

    status, body, headers = _send(_limited_app(), [payload], len(payload))

    assert status == 413
    assert body["errors"][0]["code"] == "REQUEST_TOO_LARGE"
    assert headers[b"x-content-type-options"] == b"nosniff"


def test_a_chunked_body_over_the_limit_gets_413():
    status, body, _ = _send(_limited_app(), [b'{"text": ', b'"far too long"}'], None)

    assert status == 413
    assert body["errors"][0]["code"] == "REQUEST_TOO_LARGE"


@pytest.mark.parametrize("content_length", [True, False], ids=["declared", "chunked"])
def test_a_body_within_the_limit_reaches_the_app(content_length):
    chunks = [b'{"text"', b': "ok"}']
    size = sum(len(c) for c in chunks) if content_length else None

    status, body, _ = _send(_limited_app(max_bytes=100), chunks, size)

    assert status == 200
    assert body == {"text": "ok"}


@pytest.mark.parametrize("content_length", [True, False], ids=["declared", "chunked"])
def test_a_route_with_its_own_limit_takes_a_larger_body(content_length):
    """The file of a bulk import (S5.8) goes over the general limit"""
    payload = json.dumps({"text": "a larger file"}).encode()
    app = _limited_app(limits={"/upload": 100})
    size = len(payload) if content_length else None

    status, body, _ = _send(app, [payload], size, path="/upload")
    elsewhere, _, _ = _send(app, [payload], size)

    assert status == 200
    assert body == {"text": "a larger file"}
    assert elsewhere == 413


def test_a_route_with_its_own_limit_still_has_one():
    payload = json.dumps({"text": "x" * 200}).encode()

    status, body, _ = _send(
        _limited_app(limits={"/upload": 100}), [payload], len(payload), path="/upload"
    )

    assert status == 413
    assert body["errors"][0]["message"] == "Request body exceeds 100 bytes"
