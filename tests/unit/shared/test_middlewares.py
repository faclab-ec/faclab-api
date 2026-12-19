import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from src.shared.domain.exceptions import InvalidTaxIdError
from src.shared.domain.value_objects import TaxId
from src.shared.infra.middlewares import ErrorHandlingMiddleware


def _make_middleware():
    app = MagicMock()
    return ErrorHandlingMiddleware(app)


def _make_request():
    req = MagicMock()
    req.headers = {}
    # RequestIdMiddleware sets request_id; without it the error middleware
    # makes one up
    req.state = SimpleNamespace()
    return req


def _dispatch(exc: Exception) -> tuple[int, dict]:
    middleware = _make_middleware()
    response = asyncio.run(
        middleware.dispatch(_make_request(), AsyncMock(side_effect=exc))
    )
    return response.status_code, json.loads(response.body)


def _integrity_error(message: str, pgcode: str | None = None) -> IntegrityError:
    orig = Exception(message)
    orig.pgcode = pgcode  # ty: ignore[unresolved-attribute]
    return IntegrityError(statement="...", params={}, orig=orig)


def _invalid_tax_id() -> InvalidTaxIdError:
    try:
        TaxId("1710034060")
    except InvalidTaxIdError as error:
        return error
    raise AssertionError("the check digit should be refused")


def test_an_invalid_tax_id_returns_422_with_its_own_code():
    status, body = _dispatch(_invalid_tax_id())

    assert status == 422
    assert body["errors"][0]["code"] == "INVALID_TAX_ID"


def test_deleting_a_referenced_record_returns_409():
    status, body = _dispatch(
        _integrity_error(
            'update or delete on table "units_of_measure" violates foreign key '
            'constraint "products_unit_of_measure_id_fkey" on table "products"'
        )
    )

    assert status == 409
    assert body["errors"][0]["code"] == "RECORD_IN_USE"
    assert "referenced by other records" in body["errors"][0]["message"]
    assert "requestId" in body["meta"]
    assert "timestamp" in body["meta"]


def test_referencing_a_missing_record_returns_422():
    status, body = _dispatch(
        _integrity_error(
            'insert or update on table "movements" violates foreign key '
            'constraint "movements_product_id_fkey"',
            pgcode="23503",
        )
    )

    assert status == 422
    assert body["errors"][0]["code"] == "REFERENCE_NOT_FOUND"


def test_untranslated_unique_violation_returns_409():
    status, body = _dispatch(
        _integrity_error(
            'duplicate key value violates unique constraint "uq_stock_product_location"',
            pgcode="23505",
        )
    )

    assert status == 409
    assert body["errors"][0]["code"] == "ALREADY_EXISTS"
    # Database internals never reach the client
    assert "uq_stock" not in json.dumps(body)


def test_conflict_errors_return_409_with_their_code():
    from src.catalog.product.domain.exceptions import ProductSkuAlreadyExistsError

    status, body = _dispatch(ProductSkuAlreadyExistsError())

    assert status == 409
    assert body["errors"][0]["code"] == "PRODUCT_SKU_ALREADY_EXISTS"


def test_domain_error_detail_is_included():
    from src.sales.domain.exceptions import InvalidSaleStatusError

    status, body = _dispatch(InvalidSaleStatusError("CONFIRMED", "confirm"))

    assert status == 400
    assert body["errors"][0]["code"] == "INVALID_SALE_STATUS"
    assert body["errors"][0]["detail"] == "current_status=CONFIRMED, operation=confirm"


def _envelope_app():
    from fastapi import FastAPI
    from fastapi.exceptions import RequestValidationError
    from pydantic import BaseModel
    from starlette.exceptions import HTTPException as StarletteHTTPException

    from src.shared.infra.middlewares import (
        RequestIdMiddleware,
        http_exception_handler,
        request_validation_exception_handler,
    )

    class Body(BaseModel):
        quantity: int

    app = FastAPI()

    @app.post("/items")
    def create_item(body: Body) -> dict:
        return {"quantity": body.quantity}

    app.add_exception_handler(
        RequestValidationError,
        request_validation_exception_handler,  # ty: ignore[invalid-argument-type]
    )
    app.add_exception_handler(
        StarletteHTTPException,
        http_exception_handler,  # ty: ignore[invalid-argument-type]
    )
    app.add_middleware(ErrorHandlingMiddleware)
    app.add_middleware(RequestIdMiddleware)
    return app


def _call(app, method: str, path: str, body: dict | None = None, headers=None):
    """Minimal ASGI request, so the test doesn't need an HTTP client package."""
    payload = json.dumps(body).encode() if body is not None else b""
    raw_headers = [(b"content-type", b"application/json")]
    raw_headers += [(k.encode(), v.encode()) for k, v in (headers or {}).items()]
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": raw_headers,
        "scheme": "http",
        "server": ("test", 80),
        "client": ("test", 1234),
        "root_path": "",
    }
    sent: list[dict] = []
    request_sent = False

    async def receive():
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": payload, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    content = b"".join(
        m.get("body", b"") for m in sent if m["type"] == "http.response.body"
    )
    return start["status"], json.loads(content)


def test_request_validation_error_uses_envelope():
    status, body = _call(
        _envelope_app(),
        "POST",
        "/items",
        body={"quantity": "abc"},
        headers={"x-request-id": "6f1c2a3e-8a3b-4c5d-9e0f-1a2b3c4d5e6f"},
    )

    assert status == 422
    assert "detail" not in body
    assert body["errors"][0]["code"] == "VALIDATION_ERROR"
    assert body["errors"][0]["field"] == "body.quantity"
    assert body["meta"]["requestId"] == "6f1c2a3e-8a3b-4c5d-9e0f-1a2b3c4d5e6f"


def test_unknown_route_uses_envelope():
    status, body = _call(_envelope_app(), "GET", "/missing")

    assert status == 404
    assert body["errors"][0]["code"] == "HTTP_ERROR"
    assert "requestId" in body["meta"]


def test_unexpected_value_error_text_stays_out_of_the_response():
    status, body = _dispatch(ValueError("invalid literal for int() with base 10: 'x'"))

    assert status == 422
    assert body["errors"][0] == {"code": "VALIDATION_ERROR", "message": "Invalid value"}


def test_invalid_value_errors_keep_their_message():
    from src.shared.domain.value_objects import Email

    try:
        Email("not-an-email")
    except ValueError as exc:
        status, body = _dispatch(exc)

    assert status == 422
    assert body["errors"][0]["code"] == "VALIDATION_ERROR"
    assert body["errors"][0]["message"] == "Invalid email: not-an-email"


def test_new_auth_codes_map_to_their_status():
    from src.auth.domain.exceptions import LoginLockedError, TokenReusedError

    assert _dispatch(LoginLockedError())[0] == 429
    assert _dispatch(TokenReusedError())[0] == 401


# S8.7 (LOPDP): a log never quotes the data a request carried

_CEDULA = "1790012345001"
_EMAIL = "ana.perez@example.com"


def test_integrity_error_log_leaves_out_the_values_of_the_row(json_logs):
    orig = Exception(
        'duplicate key value violates unique constraint "uq_customers_tenant_tax_id"\n'
        f"DETAIL:  Key (tenant_id, tax_id)=(t, {_CEDULA}) already exists."
    )
    orig.pgcode = "23505"  # ty: ignore[unresolved-attribute]
    orig.diag = SimpleNamespace(constraint_name="uq_customers_tenant_tax_id")  # ty: ignore[unresolved-attribute]

    status, _ = _dispatch(IntegrityError(statement="...", params={}, orig=orig))

    lines = json_logs()
    line = next(line for line in lines if line["event"] == "integrity_error")
    assert status == 409
    assert line["pgcode"] == "23505"
    assert line["constraint"] == "uq_customers_tenant_tax_id"
    assert _CEDULA not in json.dumps(lines)


def test_unexpected_errors_log_their_type_not_their_message(json_logs):
    status, _ = _dispatch(ValueError(f"bad value {_EMAIL}"))
    assert status == 422
    status, _ = _dispatch(RuntimeError(f"boom for {_CEDULA}"))
    assert status == 500

    lines = json_logs()
    assert {"value_error", "unhandled_exception"} <= {line["event"] for line in lines}
    # The traceback of an unexpected error is kept for debugging, but its
    # event carries no message field of its own
    unhandled = next(line for line in lines if line["event"] == "unhandled_exception")
    assert unhandled["error_type"] == "RuntimeError"
    assert "error" not in unhandled
    assert _EMAIL not in json.dumps(
        [line for line in lines if line["event"] == "value_error"]
    )


def test_invalid_value_errors_do_not_log_the_value(json_logs):
    from src.shared.domain.value_objects import Email

    try:
        Email(_EMAIL.replace("@", ""))
    except ValueError as exc:
        status, body = _dispatch(exc)

    assert status == 422
    assert "Invalid email" in body["errors"][0]["message"]
    lines = json_logs()
    assert next(line for line in lines if line["event"] == "domain_error")
    assert _EMAIL.replace("@", "") not in json.dumps(lines)


def _raised_by(run) -> Exception:
    try:
        run()
    except Exception as error:
        return error
    raise AssertionError("it should be refused")


def _create_user_with_a_taken_email():
    from src.auth.app.commands.create_user import (
        CreateUserCommand,
        CreateUserCommandHandler,
    )

    users = MagicMock()
    users.get_by_username.return_value = None
    CreateUserCommandHandler(users, *(MagicMock() for _ in range(6))).handle(
        CreateUserCommand(tenant_id=uuid4(), username="ana", email=_EMAIL)
    )


def _create_operator_with_a_taken_email():
    from src.platform_console.app.commands.operators import (
        CreatePlatformOperatorCommand,
        CreatePlatformOperatorCommandHandler,
    )

    users = MagicMock()
    users.get_by_username.return_value = None
    CreatePlatformOperatorCommandHandler(
        users, MagicMock(), MagicMock(), MagicMock()
    ).handle(CreatePlatformOperatorCommand("ana", _EMAIL, "x"))


def _look_up_an_unknown_customer():
    from src.customers.app.queries.customer import (
        GetCustomerByTaxIdQuery,
        GetCustomerByTaxIdQueryHandler,
    )

    customers = MagicMock()
    customers.first.return_value = None
    GetCustomerByTaxIdQueryHandler(customers).handle(
        GetCustomerByTaxIdQuery(tax_id=_CEDULA)
    )


@pytest.mark.parametrize(
    ("run", "status", "value"),
    [
        (_create_user_with_a_taken_email, 409, _EMAIL),
        (_create_operator_with_a_taken_email, 409, _EMAIL),
        (_look_up_an_unknown_customer, 404, _CEDULA),
    ],
)
def test_domain_errors_do_not_quote_personal_data(json_logs, run, status, value):
    answered, body = _dispatch(_raised_by(run))

    assert answered == status
    lines = json_logs()
    assert next(line for line in lines if line["event"] == "domain_error")
    assert value not in json.dumps(lines)
    assert value not in json.dumps(body)
