import copy
import json
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import structlog
from fastapi import APIRouter, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from wireup.integration.fastapi import setup as wireup_fastapi_setup

import src
from config import config
from src.audit.infra.routes import AuditLogRouter
from src.auth.infra.admin_routes import UserAdminRouter
from src.auth.infra.jwks_routes import JwksRouter
from src.auth.infra.middleware import AuthMiddleware
from src.auth.infra.routes import AuthRouter
from src.auth.infra.session_access import session_access
from src.auth.infra.signing_keys import jwt_keys
from src.auth.infra.token_service import JwtTokenService
from src.background.messaging import create_messaging
from src.catalog.product.infra.routes import CategoryRouter, ProductRouter
from src.catalog.uom.infra.routes import UnitOfMeasureRouter
from src.container import create_wireup_container
from src.customers.infra.routes import CustomerContactRouter, CustomerRouter
from src.data_protection.infra.routes import DataExportRouter
from src.imports.infra.routes import ImportRouter
from src.integrations.infra.access import integration_access
from src.integrations.infra.oauth_routes import OAuthRouter
from src.integrations.infra.routes import IntegrationRouter
from src.inventory.adjustment.infra.routes import AdjustmentItemRouter, AdjustmentRouter
from src.inventory.alert.infra.routes import AlertRouter
from src.inventory.location.infra.routes import LocationRouter
from src.inventory.lot.infra.routes import LotRouter
from src.inventory.movement.infra.routes import MovementRouter
from src.inventory.serial.infra.routes import SerialRouter
from src.inventory.stock.infra.routes import StockRouter
from src.inventory.transfer.infra.routes import TransferItemRouter, TransferRouter
from src.inventory.warehouse.infra.routes import WarehouseRouter
from src.invoicing.infra.routes import CreditNoteRouter, InvoiceDiscrepancyRouter
from src.onboarding.infra.routes import OnboardingRouter
from src.organization.infra.routes import (
    BranchRouter,
    EmissionPointRouter,
    PosTerminalRouter,
)
from src.payables.infra.routes import (
    PayableRouter,
    SupplierAccountRouter,
    SupplierPaymentRouter,
)
from src.platform_console.infra.routes import PlatformRouter
from src.pos.cash.infra.routes import POSCashRouter
from src.pos.infra.routes import POSCustomerRouter, POSProductRouter, POSTerminalRouter
from src.pos.refund.infra.routes import POSRefundRouter
from src.pos.reports.infra.routes import POSReportRouter
from src.pos.sales.infra.routes import POSSaleRouter
from src.pos.shift.infra.routes import POSShiftRouter
from src.pricing.infra.routes import POSPriceRouter, PriceListRouter
from src.public_api.app.rate_limit import RateLimit
from src.public_api.infra.docs import FILES_PATH, PUBLIC_DOCS, public_docs_document
from src.public_api.infra.errors import public_error_code
from src.public_api.infra.openapi import public_openapi, security_scheme
from src.public_api.infra.rate_limit import (
    PUBLIC_API_PREFIX,
    PgRateLimiter,
    PublicApiRateLimitMiddleware,
)
from src.public_api.infra.routes.branches import ApiBranchRouter
from src.public_api.infra.routes.customers import ApiCustomerRouter
from src.public_api.infra.routes.prices import ApiPriceListRouter
from src.public_api.infra.routes.products import ApiProductRouter
from src.public_api.infra.routes.sales import ApiSaleRouter
from src.public_api.infra.routes.stock import ApiStockRouter
from src.public_api.infra.routes.webhooks import ApiWebhookEndpointRouter
from src.purchasing.infra.routes import (
    POItemRouter,
    PurchaseOrderRouter,
    SupplierReturnItemRouter,
    SupplierReturnRouter,
)
from src.quotes.infra.routes import POSQuoteRouter, QuoteRouter
from src.receivables.infra.routes import (
    CustomerAccountRouter,
    CustomerPaymentRouter,
    POSCustomerAccountRouter,
    POSCustomerPaymentRouter,
    ReceivableRouter,
)
from src.reports.dashboard.infra.routes import DashboardRouter
from src.reports.inventory.infra.routes import ReportRouter
from src.sales.infra.routes import SaleRouter
from src.shared.infra.adapters import OpenTelemetry
from src.shared.infra.database import app_session_maker
from src.shared.infra.health import (
    HealthCheckAccessFilter,
    HealthRouter,
    create_health_engine,
    database_check,
    kafka_check,
)
from src.shared.infra.logging import configure_logging
from src.shared.infra.middlewares import (
    BodySizeLimitMiddleware,
    ErrorHandlingMiddleware,
    RequestIdMiddleware,
    SecurityHeadersMiddleware,
    http_exception_handler,
    request_validation_exception_handler,
)
from src.shared.infra.secrets import secret_box
from src.shared.infra.telemetry_instruments import initialize_counters
from src.subscriptions.infra.guard import (
    SubscriptionGuardMiddleware,
    subscription_access,
)
from src.subscriptions.infra.routes import SubscriptionRouter
from src.suppliers.infra.routes import (
    SupplierContactRouter,
    SupplierProductRouter,
    SupplierRouter,
)
from src.webhooks.infra.routes import WebhookEndpointRouter

configure_logging(
    log_level=config.LOG_LEVEL,
    json_output=config.ENVIRONMENT != "local",
    service_name=config.OTEL_SERVICE_NAME,
    service_version=config.SERVICE_VERSION,
    environment=config.OTEL_ENVIRONMENT,
)

logger = structlog.get_logger(__name__)

# Providers first: the database engine (created with the DI container) and the
# app are instrumented against them
otel = OpenTelemetry()
otel.setup(config.get_otel_config())
initialize_counters()

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

_docs = config.get_docs_config()

# The master key of the webhooks' secrets (S6.4) and the TOTP seeds (S9.5): a
# bad one stops the startup instead of failing on the first login or endpoint
secret_box()

# The outbox relay and the Kafka consumer run in the worker (`worker.py`).
# RUN_BACKGROUND=true starts them here too, as before the worker: the rollback
# switch. Started by the lifespan; the readiness check reports the producer
messaging = (
    create_messaging() if config.KAFKA_ENABLED and config.RUN_BACKGROUND else None
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    if messaging:
        messaging.start()

    yield

    if messaging:
        messaging.stop()

    otel.shutdown()


app = FastAPI(
    title=_docs.title,
    version=_docs.version,
    description=_docs.description,
    openapi_tags=_docs.openapi_tags,
    openapi_url="/openapi.json" if _docs.enabled else None,
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)


def _custom_openapi() -> dict:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
        tags=_docs.openapi_tags,
    )
    schema["x-tagGroups"] = _docs.tag_groups
    schema.setdefault("components", {})["securitySchemes"] = {
        "bearerAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        },
        # The public API's routes declare their scopes with it (S6.3)
        "clientCredentials": security_scheme(),
    }
    schema["security"] = [{"bearerAuth": []}]
    for public_path in (
        "/api/auth/login",
        # Their Bearer is the login's second-factor token, never an access
        # token (S9.5)
        "/api/auth/login/two-factor",
        "/api/auth/login/two-factor/setup",
        "/api/auth/login/two-factor/enroll",
        "/api/auth/select-tenant",
        "/api/auth/refresh",
    ):
        path_item = schema.get("paths", {}).get(public_path, {})
        for operation in path_item.values():
            if isinstance(operation, dict):
                operation["security"] = []
    app.openapi_schema = schema
    return schema


app.openapi = _custom_openapi  # ty: ignore[invalid-assignment]

# ---------------------------------------------------------------------------
# Scalar docs helpers
# ---------------------------------------------------------------------------

_SCALAR_TEMPLATE = """<!DOCTYPE html>
<html>
<head>
  <title>{title}</title>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🏷️</text></svg>" />
  <style>body {{ margin: 0; }}</style>
</head>
<body>
  <script
    id="api-reference"
    data-url="{schema_url}"
    data-configuration='{config}'
  ></script>
  <script src="https://cdn.jsdelivr.net/npm/@scalar/api-reference@1.74.0"></script>
</body>
</html>"""


def _scalar_response(title: str, schema_url: str) -> HTMLResponse:
    cfg = json.dumps(
        {
            "layout": "sidebar",
            "theme": "default",
            "searchHotKey": "k",
            "defaultHttpClient": {
                "targetKey": "python",
                "clientKey": "requests",
            },
            "withDefaultFonts": True,
            "hideDownloadButton": False,
            "hideDarkModeToggle": False,
        }
    )
    return HTMLResponse(
        _SCALAR_TEMPLATE.format(title=title, schema_url=schema_url, config=cfg)
    )


def _filtered_schema(path_prefixes: tuple[str, ...]) -> dict:
    """Return a deepcopy of the full schema containing only operations whose paths start with one of *path_prefixes*."""
    schema = copy.deepcopy(app.openapi())
    used_tags: set[str] = set()
    filtered_paths: dict = {}

    for path, path_item in schema.get("paths", {}).items():
        if not any(path.startswith(p) for p in path_prefixes):
            continue
        filtered_paths[path] = path_item
        for _method, operation in path_item.items():
            if isinstance(operation, dict):
                used_tags.update(operation.get("tags", []))

    schema["paths"] = filtered_paths
    schema["tags"] = [t for t in schema.get("tags", []) if t["name"] in used_tags]
    schema["x-tagGroups"] = [
        g
        for g in schema.get("x-tagGroups", [])
        if any(t in used_tags for t in g["tags"])
    ]
    return schema


# ---------------------------------------------------------------------------
# DI (creates the requests' database engine)
# ---------------------------------------------------------------------------

wireup_container = create_wireup_container()
src.wireup_container = wireup_container

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------

# Admin API
admin_router = APIRouter(prefix="/api/admin")
admin_router.include_router(
    BranchRouter().router, prefix="/branches", tags=["Branches"]
)
admin_router.include_router(
    EmissionPointRouter().router, prefix="/emission-points", tags=["Emission Points"]
)
admin_router.include_router(
    PosTerminalRouter().router, prefix="/pos-terminals", tags=["POS Terminals"]
)
admin_router.include_router(
    CategoryRouter().router, prefix="/categories", tags=["Categories"]
)
admin_router.include_router(
    UnitOfMeasureRouter().router,
    prefix="/units-of-measure",
    tags=["Units of Measure"],
)
admin_router.include_router(
    ProductRouter().router, prefix="/products", tags=["Products"]
)
admin_router.include_router(
    PriceListRouter().router, prefix="/price-lists", tags=["Price Lists"]
)
admin_router.include_router(
    WarehouseRouter().router, prefix="/warehouses", tags=["Warehouses"]
)
admin_router.include_router(
    LocationRouter().router, prefix="/locations", tags=["Locations"]
)
admin_router.include_router(StockRouter().router, prefix="/stock", tags=["Stock"])
admin_router.include_router(
    MovementRouter().router, prefix="/movements", tags=["Movements"]
)
admin_router.include_router(LotRouter().router, prefix="/lots", tags=["Lots"])
admin_router.include_router(SerialRouter().router, prefix="/serials", tags=["Serials"])
admin_router.include_router(
    CustomerRouter().router, prefix="/customers", tags=["Customers"]
)
admin_router.include_router(
    CustomerContactRouter().router,
    prefix="/customer-contacts",
    tags=["Customer Contacts"],
)
admin_router.include_router(
    SupplierRouter().router, prefix="/suppliers", tags=["Suppliers"]
)
admin_router.include_router(
    SupplierContactRouter().router,
    prefix="/supplier-contacts",
    tags=["Supplier Contacts"],
)
admin_router.include_router(
    SupplierProductRouter().router,
    prefix="/supplier-products",
    tags=["Supplier Products"],
)
admin_router.include_router(
    PurchaseOrderRouter().router,
    prefix="/purchase-orders",
    tags=["Purchase Orders"],
)
admin_router.include_router(
    POItemRouter().router,
    prefix="/purchase-order-items",
    tags=["Purchase Order Items"],
)
admin_router.include_router(
    SupplierReturnRouter().router,
    prefix="/supplier-returns",
    tags=["Supplier Returns"],
)
admin_router.include_router(
    SupplierReturnItemRouter().router,
    prefix="/supplier-return-items",
    tags=["Supplier Returns"],
)
admin_router.include_router(
    PayableRouter().router, prefix="/payables", tags=["Payables"]
)
admin_router.include_router(
    SupplierAccountRouter().router,
    prefix="/supplier-accounts",
    tags=["Payables"],
)
admin_router.include_router(
    SupplierPaymentRouter().router,
    prefix="/supplier-payments",
    tags=["Payables"],
)
admin_router.include_router(SaleRouter().router, prefix="/sales", tags=["Sales"])
admin_router.include_router(QuoteRouter().router, prefix="/quotes", tags=["Quotes"])
admin_router.include_router(
    ReceivableRouter().router, prefix="/receivables", tags=["Receivables"]
)
admin_router.include_router(
    CustomerAccountRouter().router,
    prefix="/customer-accounts",
    tags=["Receivables"],
)
admin_router.include_router(
    CustomerPaymentRouter().router,
    prefix="/customer-payments",
    tags=["Receivables"],
)
admin_router.include_router(
    InvoiceDiscrepancyRouter().router,
    prefix="/invoice-discrepancies",
    tags=["Invoice Discrepancies"],
)
admin_router.include_router(
    CreditNoteRouter().router,
    prefix="/credit-notes",
    tags=["Credit Notes"],
)
admin_router.include_router(
    AdjustmentRouter().router,
    prefix="/adjustments",
    tags=["Adjustments"],
)
admin_router.include_router(
    AdjustmentItemRouter().router,
    prefix="/adjustment-items",
    tags=["Adjustment Items"],
)
admin_router.include_router(
    TransferRouter().router,
    prefix="/transfers",
    tags=["Transfers"],
)
admin_router.include_router(
    TransferItemRouter().router,
    prefix="/transfer-items",
    tags=["Transfer Items"],
)
admin_router.include_router(AlertRouter().router, prefix="/alerts", tags=["Alerts"])
admin_router.include_router(UserAdminRouter().router, prefix="/users", tags=["Users"])
admin_router.include_router(
    AuditLogRouter().router, prefix="/audit-log", tags=["Audit Log"]
)
admin_router.include_router(ImportRouter().router, prefix="/imports", tags=["Imports"])
admin_router.include_router(
    DataExportRouter().router, prefix="/data-exports", tags=["Data Export"]
)
admin_router.include_router(
    IntegrationRouter().router, prefix="/integrations", tags=["Integrations"]
)
admin_router.include_router(
    WebhookEndpointRouter().router, prefix="/webhook-endpoints", tags=["Webhooks"]
)
admin_router.include_router(
    SubscriptionRouter().router, prefix="/subscription", tags=["Subscription"]
)
admin_router.include_router(
    OnboardingRouter().router, prefix="/onboarding", tags=["Onboarding"]
)
admin_router.include_router(
    ReportRouter().router,
    prefix="/reports/inventory",
    tags=["Inventory Reports"],
)
admin_router.include_router(
    DashboardRouter().router, prefix="/dashboard", tags=["Dashboard"]
)

# POS API
pos_router = APIRouter(prefix="/api/pos")
pos_router.include_router(POSSaleRouter().router, prefix="/sales", tags=["POS Sales"])
pos_router.include_router(POSShiftRouter().router, prefix="/shifts", tags=["Shifts"])
pos_router.include_router(
    POSProductRouter().router, prefix="/products", tags=["Product Search"]
)
pos_router.include_router(
    POSCustomerRouter().router, prefix="/customers", tags=["Customer Search"]
)
pos_router.include_router(POSPriceRouter().router, prefix="/prices", tags=["Prices"])
pos_router.include_router(
    POSQuoteRouter().router, prefix="/quotes", tags=["POS Quotes"]
)
pos_router.include_router(POSRefundRouter().router, prefix="/refunds", tags=["Refunds"])
pos_router.include_router(
    POSCustomerAccountRouter().router,
    prefix="/customer-accounts",
    tags=["Customer Accounts"],
)
pos_router.include_router(
    POSCustomerPaymentRouter().router,
    prefix="/customer-payments",
    tags=["Customer Accounts"],
)
pos_router.include_router(
    POSTerminalRouter().router, prefix="/terminals", tags=["Terminals"]
)
pos_router.include_router(
    POSCashRouter().router, prefix="/shifts", tags=["Cash Drawer"]
)
pos_router.include_router(
    POSReportRouter().router, prefix="/reports", tags=["POS Reports"]
)

# Auth API
auth_router = APIRouter(prefix="/api/auth")
auth_router.include_router(AuthRouter().router, tags=["Auth"])

# Public API for integrations (S6.3): its own contract and OpenAPI
public_router = APIRouter(prefix=PUBLIC_API_PREFIX)
public_router.include_router(
    ApiBranchRouter().router, prefix="/branches", tags=["v1 Branches"]
)
public_router.include_router(
    ApiProductRouter().router, prefix="/products", tags=["v1 Products"]
)
public_router.include_router(
    ApiPriceListRouter().router, prefix="/price-lists", tags=["v1 Price Lists"]
)
public_router.include_router(
    ApiStockRouter().router, prefix="/stock", tags=["v1 Stock"]
)
public_router.include_router(
    ApiCustomerRouter().router, prefix="/customers", tags=["v1 Customers"]
)
public_router.include_router(ApiSaleRouter().router, prefix="/sales", tags=["v1 Sales"])
public_router.include_router(
    ApiWebhookEndpointRouter().router,
    prefix="/webhook-endpoints",
    tags=["v1 Webhooks"],
)

# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------


def add_middlewares(target: FastAPI) -> None:
    """Error handlers and middlewares of the API. Each `add_middleware` wraps
    the previous ones, so the last one added runs first."""
    # FastAPI handles these before ErrorHandlingMiddleware sees them; register
    # handlers so they still use the error envelope.
    target.add_exception_handler(
        RequestValidationError,
        request_validation_exception_handler,  # ty: ignore[invalid-argument-type]
    )
    target.add_exception_handler(
        StarletteHTTPException,
        http_exception_handler,  # ty: ignore[invalid-argument-type]
    )
    target.add_middleware(ErrorHandlingMiddleware)
    # Inside AuthMiddleware, which sets the request's tenant: a subscription
    # that isn't active leaves its tenant read-only (S8.4)
    target.add_middleware(
        SubscriptionGuardMiddleware,
        access=subscription_access() if config.PLAN_ENFORCEMENT_ENABLED else None,
    )
    # The public API answers only the codes of its catalog (S6.3)
    target.state.error_translators = {PUBLIC_API_PREFIX: public_error_code}
    # Inside AuthMiddleware, which finds the integration client it counts
    target.add_middleware(
        PublicApiRateLimitMiddleware,
        limiter=(
            PgRateLimiter(app_session_maker)
            if config.PUBLIC_API_RATE_LIMIT_ENABLED
            else None
        ),
        client_limit=RateLimit(
            config.PUBLIC_API_RATE_LIMIT_PER_MINUTE, config.PUBLIC_API_RATE_LIMIT_BURST
        ),
        tenant_limit=RateLimit(
            config.PUBLIC_API_TENANT_RATE_LIMIT_PER_MINUTE,
            config.PUBLIC_API_TENANT_RATE_LIMIT_BURST,
        ),
    )
    # Outside the error handler, so its logs carry the request's tenant
    # Reads the signing keys now, so a bad one stops the startup
    # Integration clients' tokens check their client's state (S6.2); with
    # INTEGRATIONS_ENABLED=false they are all invalid. Users' tokens check
    # their session (S9.4) unless AUTH_SESSION_CHECK_ENABLED=false
    target.add_middleware(
        AuthMiddleware,
        token_service=JwtTokenService(jwt_keys()),
        integrations=integration_access() if config.INTEGRATIONS_ENABLED else None,
        sessions=session_access() if config.AUTH_SESSION_CHECK_ENABLED else None,
    )
    target.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=config.MAX_REQUEST_BODY_BYTES,
        # The file of a bulk import (S5.8), plus the multipart's envelope
        limits={"/api/admin/imports": config.IMPORT_MAX_FILE_BYTES + 64 * 1024},
    )
    # Outside the size limit, so a 413 carries the request id too
    target.add_middleware(RequestIdMiddleware)
    target.add_middleware(SecurityHeadersMiddleware)
    # 413s and errors keep their CORS headers
    target.add_middleware(
        CORSMiddleware,
        allow_origins=config.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


add_middlewares(app)
# After every middleware, so OTel's is the outermost: the error middleware runs
# inside the request span and the span ends with the final status code
otel.instrument_app(app)

app.include_router(admin_router)
app.include_router(pos_router)
app.include_router(auth_router)
app.include_router(public_router)
# Platform console (S8.5): its own prefix, a token without a tenant
platform_router = APIRouter(prefix="/api/platform")
platform_router.include_router(PlatformRouter().router, tags=["Platform"])
app.include_router(platform_router)
# OAuth 2.0 client credentials of the integration clients (S6.2), public
app.include_router(OAuthRouter(integration_access()).router)

# ---------------------------------------------------------------------------
# Health (public, outside the docs and the access log)
# ---------------------------------------------------------------------------

health_router = HealthRouter(
    checks={
        "database": database_check(create_health_engine(config.DB_CONNECTION_STRING))
    },
    informational={"kafka": kafka_check(messaging.producer)} if messaging else None,
)
app.include_router(health_router.router)
logging.getLogger("uvicorn.access").addFilter(HealthCheckAccessFilter())

# The public keys of the tokens (S6.1), for the services that check them
app.include_router(JwksRouter(jwt_keys()).router)

# The public API's contract (S6.3): public while the API is on, docs or not
if config.PUBLIC_API_ENABLED:

    @app.get("/openapi/public.json", include_in_schema=False)
    async def public_openapi_schema():
        return JSONResponse(public_openapi(app))


# Its documentation (S6.5): the guides, core's and invoicing's routes and the
# webhook events on one page, with the examples and schemas it links to. Not
# behind DOCS_ENABLED: integrators read it in production too
if config.PUBLIC_API_ENABLED and config.PUBLIC_DOCS_ENABLED:

    @app.get("/docs/public", include_in_schema=False)
    async def scalar_public_docs():
        """The public API for integrations: guides and reference."""
        return _scalar_response("Faclab API", "/openapi/public-docs.json")

    @app.get("/openapi/public-docs.json", include_in_schema=False)
    async def public_docs_schema():
        return JSONResponse(public_docs_document(app))

    # Without the folder (an image built without it) the API still starts
    app.mount(
        FILES_PATH,
        StaticFiles(directory=PUBLIC_DOCS, check_dir=False),
        name="public-docs",
    )


# ---------------------------------------------------------------------------
# Doc endpoints and root redirect (only registered when DOCS_ENABLED=true)
# ---------------------------------------------------------------------------

if _docs.enabled:

    @app.get("/docs", include_in_schema=False)
    async def scalar_docs():
        """Interactive API reference — all endpoints."""
        return _scalar_response(f"{_docs.title} — Reference", "/openapi.json")

    @app.get("/docs/admin", include_in_schema=False)
    async def scalar_admin_docs():
        """Interactive API reference — Admin endpoints only."""
        return _scalar_response(f"{_docs.title} — Admin", "/openapi/admin.json")

    @app.get("/docs/pos", include_in_schema=False)
    async def scalar_pos_docs():
        """Interactive API reference — POS endpoints only."""
        return _scalar_response(f"{_docs.title} — POS", "/openapi/pos.json")

    @app.get("/openapi/admin.json", include_in_schema=False)
    async def admin_openapi_schema():
        return JSONResponse(_filtered_schema(("/api/admin", "/api/auth")))

    @app.get("/openapi/pos.json", include_in_schema=False)
    async def pos_openapi_schema():
        return JSONResponse(_filtered_schema(("/api/pos", "/api/auth")))

    @app.get("/", include_in_schema=False)
    async def root():
        return RedirectResponse("/docs")


wireup_fastapi_setup(wireup_container, app)


if __name__ == "__main__":
    import uvicorn

    logger.info("starting_api")
    uvicorn.run(app, host="0.0.0.0", port=3000)
