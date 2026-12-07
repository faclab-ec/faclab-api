"""Integration with faclab-invoicing against PostgreSQL: the `sales.confirmed`
message follows its contract (tenant, RUC, establishment and emission point
of the sale) and carries the invoice amounts, an authorized
invoice from the `invoices` topic marks the sale as invoiced, a rejected one
shows its reason, a sale waiting for its invoice is not cancelled, and a
confirmed sale can be sent again."""

from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import config
from src.auth.domain.entities import Role
from src.invoicing.infra.invoice_messages import handle_invoice_message
from src.sales.infra.models import SaleModel
from src.shared.domain.tenant import TenantContext, TenantSource
from src.shared.infra.outbox.models import OutboxMessageModel
from src.shared.infra.tenant import tenant_scope
from tests.contract.contracts import errors, validator
from tests.integration.postgres.api import (
    Api,
    at_terminal,
    make_customer,
    make_location,
    make_movement,
    make_product,
    make_terminal,
    make_warehouse,
    unit_id,
)
from tests.integration.postgres.tenants import (
    DEFAULT_TENANT_RUC,
    OTHER_TENANT_RUC,
    ensure_tenant,
)


@pytest.fixture
def pos(client, admin, auth_headers) -> tuple[Api, list[tuple[int, str]]]:
    """A cashier with an open shift and three products at different VAT rates."""
    admin_api = Api(client, admin)
    location = make_location(admin_api, make_warehouse(admin_api)["id"])
    products = []
    for sku, price, tax_code in (
        ("A", "3.33", "VAT_15"),
        ("B", "1.10", "VAT_5"),
        ("C", "2.00", "VAT_0"),
    ):
        product = make_product(admin_api, sku, salePrice=price, taxCode=tax_code)
        make_movement(admin_api, product["id"], 10, location["id"])
        products.append((product["id"], price))
    terminal = make_terminal(admin_api, location["id"])
    cashier = Api(client, at_terminal(auth_headers(Role.CASHIER), terminal))
    cashier.post("/api/pos/shifts/open", {"openingBalance": "0"})
    return cashier, products


def _checkout(
    pos, quantities: list[int], customer_id: int | None = None, **discount
) -> dict:
    cashier, products = pos
    sale = cashier.post(
        "/api/pos/sales",
        {"customerId": customer_id} if customer_id else {"isFinalConsumer": True},
    )
    for (product_id, price), quantity in zip(products, quantities, strict=True):
        if quantity:
            cashier.post(
                f"/api/pos/sales/{sale['id']}/items",
                {"productId": product_id, "quantity": quantity, "unitPrice": price},
            )
    if discount:
        cashier.post(f"/api/pos/sales/{sale['id']}/discount", discount)
    total = cashier.get(f"/api/pos/sales/{sale['id']}")["total"]
    cashier.post(
        f"/api/pos/sales/{sale['id']}/payments",
        {"amount": str(total), "paymentMethod": "CASH"},
    )
    return cashier.post(f"/api/pos/sales/{sale['id']}/confirm")


def _handle(message: dict, tenant_id) -> None:
    """As the consumer does: in the tenant of its `faclab-tenant-id` header"""
    with tenant_scope(TenantContext(tenant_id, TenantSource.MESSAGE)):
        handle_invoice_message(message)


REASON = "ERROR 45 : ERROR SECUENCIAL REGISTRADO : La clave de acceso ya fue registrada"


def _authorized(sale_id: int, invoice_id: str = "3f6c1a52-invoice") -> dict:
    return {
        "schema_version": 1,
        "type": "InvoiceAuthorized",
        "invoiceId": invoice_id,
        "saleId": str(sale_id),
        "status": "authorized",
        "occurredAt": "2026-10-08T15:00:00.000Z",
    }


def _rejected(sale_id: int, invoice_id: str = "3f6c1a52-invoice") -> dict:
    return {
        **_authorized(sale_id, invoice_id),
        "type": "InvoiceRejected",
        "status": "rejected",
        "reason": REASON,
    }


def _invoice_status(session: Session, sale_id: int) -> str | None:
    return session.scalar(
        select(SaleModel.invoice_status).where(SaleModel.id == sale_id)
    )


def test_sales_confirmed_lines_add_up_to_the_charged_total(
    pos, db_session: Session, monkeypatch
):
    monkeypatch.setattr(config, "KAFKA_ENABLED", True)

    sale = _checkout(pos, [3, 2, 1], discountType="AMOUNT", discountValue="1.00")

    [message] = db_session.scalars(select(OutboxMessageModel))
    items = message.payload["payload"]["items"]
    bases = sum(Decimal(item["invoice_base"]) for item in items)
    taxes = sum(Decimal(item["invoice_tax"]) for item in items)
    discounts = sum(Decimal(item["invoice_discount"]) for item in items)
    assert bases == Decimal(str(sale["subtotal"])) - Decimal("1.00")
    assert bases + taxes == Decimal(message.payload["payload"]["total"])
    assert discounts == Decimal("1.00")


def test_sales_confirmed_follows_the_contract(
    pos, client, admin, db_session: Session, monkeypatch, tenant
):
    monkeypatch.setattr(config, "KAFKA_ENABLED", True)
    # Only name and tax id: no email, phone or address
    customer = make_customer(Api(client, admin))

    _checkout(pos, [1, 1, 1])
    _checkout(pos, [2, 0, 1], customer_id=customer["id"])

    final_consumer, without_contact = db_session.scalars(
        select(OutboxMessageModel).order_by(OutboxMessageModel.id)
    )
    schema = validator("sales.confirmed")
    assert errors(schema, final_consumer.payload) == []
    assert errors(schema, without_contact.payload) == []
    assert final_consumer.payload["payload"]["customer"] is None
    assert without_contact.payload["payload"]["customer"]["email"] is None
    # Who issues and from where: the tenant, its RUC and the terminal's branch
    # 001 (created without an address) and emission point 001
    assert final_consumer.payload["tenant_id"] == str(tenant)
    assert final_consumer.tenant_id == tenant
    payload = without_contact.payload["payload"]
    assert (
        payload["issuer_ruc"],
        payload["establishment_code"],
        payload["establishment_address"],
        payload["emission_point_code"],
        payload["sale_number"],
    ) == (DEFAULT_TENANT_RUC, "001", None, "001", "V-001-000002")


def test_a_construction_material_reaches_the_message_with_its_code(
    pos, client, admin, db_session: Session, monkeypatch
):
    """Anexo 23: faclab-invoicing writes it in codigoAuxiliar, instead of the SKU"""
    monkeypatch.setattr(config, "KAFKA_ENABLED", True)
    cashier, products = pos
    [plain, material, *_] = products
    Api(client, admin).put(
        f"/api/admin/products/{material[0]}",
        {
            "name": "Cemento 50 kg",
            "sku": "B",
            "unitOfMeasureId": unit_id(Api(client, admin)),
            "salePrice": material[1],
            "taxCode": "VAT_5",
            "constructionMaterialCode": "F010401",
        },
    )

    _checkout((cashier, [plain, material]), [1, 1])

    [message] = db_session.scalars(select(OutboxMessageModel))
    assert errors(validator("sales.confirmed"), message.payload) == []
    assert [
        (item["sku"], item["construction_material_code"])
        for item in message.payload["payload"]["items"]
    ] == [("A", None), ("B", "F010401")]


def test_authorized_invoice_marks_the_sale_invoiced(pos, tenant, client, admin):
    cashier, _ = pos
    # With a customer: a sale invoiced to the final consumer isn't refunded (S4.5)
    sale = _checkout(pos, [1, 0, 0], make_customer(Api(client, admin))["id"])

    _handle(_authorized(sale["id"]), tenant)
    # Kafka can deliver the same message again
    _handle(_authorized(sale["id"]), tenant)

    shown = cashier.get(f"/api/pos/sales/{sale['id']}")
    assert (shown["status"], shown["invoiceStatus"], shown["invoiceId"]) == (
        "INVOICED",
        "AUTHORIZED",
        "3f6c1a52-invoice",
    )
    shift = cashier.get("/api/pos/shifts/active")
    summary = cashier.get(f"/api/pos/shifts/{shift['id']}/cash-summary")
    assert summary["cashSales"] == sale["total"]
    x_report = cashier.get("/api/pos/reports/x-report", params={"shiftId": shift["id"]})
    assert x_report["salesSummary"]["count"] == 1

    [item] = cashier.get(f"/api/pos/sales/{sale['id']}/items")
    refund = cashier.post(
        "/api/pos/refunds",
        {
            "originalSaleId": sale["id"],
            "items": [{"saleItemId": item["id"], "quantity": 1}],
            "reason": "Producto con defecto",
        },
    )
    assert refund["total"] == sale["total"]


def test_other_invoice_results_leave_the_sale_alone(pos, tenant):
    cashier, _ = pos
    sale = _checkout(pos, [1, 0, 0])
    cancelled = _checkout(pos, [1, 0, 0])
    cashier.post(f"/api/pos/sales/{cancelled['id']}/cancel")

    _handle({**_authorized(sale["id"]), "type": "InvoiceSent"}, tenant)
    _handle({**_authorized(sale["id"]), "type": "InvoiceRejected"}, tenant)
    # A sale cancelled before the SRI answered needs a credit note, not a retry
    _handle(_authorized(cancelled["id"]), tenant)
    _handle(_authorized(999_999), tenant)

    assert cashier.get(f"/api/pos/sales/{sale['id']}")["status"] == "CONFIRMED"
    assert cashier.get(f"/api/pos/sales/{cancelled['id']}")["status"] == "CANCELLED"


def test_an_invoice_result_of_another_tenant_leaves_the_sale_alone(pos, pg_engine):
    cashier, _ = pos
    sale = _checkout(pos, [1, 0, 0])
    other = ensure_tenant(pg_engine, OTHER_TENANT_RUC)

    _handle(_authorized(sale["id"]), other)

    assert cashier.get(f"/api/pos/sales/{sale['id']}")["status"] == "CONFIRMED"


def test_an_invoice_result_without_a_tenant_leaves_the_sale_alone(pos):
    """Since S2.8 the sale is never looked up outside the message's tenant"""
    cashier, _ = pos
    sale = _checkout(pos, [1, 0, 0])

    handle_invoice_message(_authorized(sale["id"]))

    assert cashier.get(f"/api/pos/sales/{sale['id']}")["status"] == "CONFIRMED"


def test_a_confirmed_sale_can_be_sent_to_invoicing_again(
    pos, client, admin, db_session: Session, monkeypatch
):
    monkeypatch.setattr(config, "KAFKA_ENABLED", True)
    admin_api = Api(client, admin)
    sale = _checkout(pos, [1, 1, 0])
    movements = admin_api.get("/api/admin/movements")

    resent = admin_api.post(f"/api/admin/sales/{sale['id']}/request-invoice")

    assert resent["status"] == "CONFIRMED"
    first, again = db_session.scalars(
        select(OutboxMessageModel).order_by(OutboxMessageModel.id)
    )
    # Same message, new event id: faclab-invoicing tells redeliveries from resends
    assert (again.topic, again.event_type) == ("sales.confirmed", "SaleConfirmed")
    assert again.event_id != first.event_id
    assert again.payload["event_id"] == again.event_id
    assert again.payload["payload"] == first.payload["payload"]
    # Unlike SaleConfirmed, it doesn't move stock
    assert admin_api.get("/api/admin/movements") == movements


def test_a_sale_without_emission_point_is_not_sent_to_invoicing(
    client, admin, pg_engine, tenant, db_session: Session, monkeypatch
):
    """Like the sales from before S2.6: no establishment nor emission point"""
    monkeypatch.setattr(config, "KAFKA_ENABLED", True)
    with Session(bind=pg_engine) as session:
        sale = SaleModel(tenant_id=tenant, status="CONFIRMED")
        session.add(sale)
        session.commit()
        sale_id = sale.id

    error = Api(client, admin).error(
        "POST", f"/api/admin/sales/{sale_id}/request-invoice", 400
    )

    assert error["code"] == "SALE_WITHOUT_EMISSION_POINT"
    assert db_session.scalars(select(OutboxMessageModel)).all() == []


def test_only_confirmed_sales_can_be_sent_again(
    pos, client, admin, db_session: Session, monkeypatch, tenant
):
    monkeypatch.setattr(config, "KAFKA_ENABLED", True)
    cashier, _ = pos
    admin_api = Api(client, admin)
    invoiced = _checkout(pos, [1, 0, 0])
    _handle(_authorized(invoiced["id"]), tenant)
    cancelled = _checkout(pos, [1, 0, 0])
    _handle(_rejected(cancelled["id"]), tenant)
    cashier.post(f"/api/pos/sales/{cancelled['id']}/cancel")

    for sale in (invoiced, cancelled):
        error = admin_api.error(
            "POST", f"/api/admin/sales/{sale['id']}/request-invoice", 400
        )
        assert error["code"] == "INVALID_SALE_STATUS"

    monkeypatch.setattr(config, "KAFKA_ENABLED", False)
    confirmed = _checkout(pos, [1, 0, 0])
    error = admin_api.error(
        "POST", f"/api/admin/sales/{confirmed['id']}/request-invoice", 400
    )
    assert error["code"] == "INVOICING_DISABLED"
    # Only the two checkouts made with Kafka on wrote a message
    assert len(db_session.scalars(select(OutboxMessageModel)).all()) == 2


def test_a_sale_is_not_cancelled_while_its_invoice_is_in_progress(
    pos, client, admin, db_session: Session, monkeypatch, tenant
):
    """Cancelled before the SRI answers, an authorized invoice would have no
    sale behind it (G-20): only a rejected invoice lets it be cancelled"""
    monkeypatch.setattr(config, "KAFKA_ENABLED", True)
    cashier, _ = pos
    sale = _checkout(pos, [1, 0, 0])
    assert _invoice_status(db_session, sale["id"]) == "PENDING"

    error = cashier.error("POST", f"/api/pos/sales/{sale['id']}/cancel", 400)
    assert error["code"] == "INVOICE_IN_PROGRESS"

    _handle(_rejected(sale["id"]), tenant)
    assert _invoice_status(db_session, sale["id"]) == "REJECTED"
    # Sent again, it waits for the SRI once more
    Api(client, admin).post(f"/api/admin/sales/{sale['id']}/request-invoice")
    assert _invoice_status(db_session, sale["id"]) == "PENDING"
    error = cashier.error("POST", f"/api/pos/sales/{sale['id']}/cancel", 400)
    assert error["code"] == "INVOICE_IN_PROGRESS"

    # The resend is a new invoice in faclab-invoicing
    _handle(_rejected(sale["id"], invoice_id="7b0e2d41-invoice"), tenant)
    cancelled = cashier.post(f"/api/pos/sales/{sale['id']}/cancel")
    assert cancelled["status"] == "CANCELLED"


def test_a_rejected_sale_shows_the_sris_reason(pos, client, admin, monkeypatch, tenant):
    monkeypatch.setattr(config, "KAFKA_ENABLED", True)
    cashier, _ = pos
    sale = _checkout(pos, [1, 0, 0])
    # The confirm's own answer already shows the invoice waiting for the SRI
    assert sale["invoiceStatus"] == "PENDING"

    _handle(_rejected(sale["id"]), tenant)

    for shown in (
        cashier.get(f"/api/pos/sales/{sale['id']}"),
        Api(client, admin).get(f"/api/admin/sales/{sale['id']}"),
    ):
        assert (
            shown["status"],
            shown["invoiceStatus"],
            shown["invoiceId"],
            shown["invoiceRejectionReason"],
        ) == ("CONFIRMED", "REJECTED", "3f6c1a52-invoice", REASON)


def test_a_repeated_rejection_does_not_undo_a_resend(
    pos, client, admin, monkeypatch, tenant
):
    """Kafka delivers the old invoice's rejection again after the sale was
    resent: the new invoice is still waiting for the SRI"""
    monkeypatch.setattr(config, "KAFKA_ENABLED", True)
    cashier, _ = pos
    sale = _checkout(pos, [1, 0, 0])
    _handle(_rejected(sale["id"]), tenant)
    resent = Api(client, admin).post(f"/api/admin/sales/{sale['id']}/request-invoice")
    assert (resent["invoiceStatus"], resent["invoiceRejectionReason"]) == (
        "PENDING",
        None,
    )

    _handle(_rejected(sale["id"]), tenant)

    shown = cashier.get(f"/api/pos/sales/{sale['id']}")
    assert shown["invoiceStatus"] == "PENDING"
    _handle(_authorized(sale["id"], invoice_id="7b0e2d41-invoice"), tenant)
    shown = cashier.get(f"/api/pos/sales/{sale['id']}")
    assert (shown["status"], shown["invoiceStatus"], shown["invoiceId"]) == (
        "INVOICED",
        "AUTHORIZED",
        "7b0e2d41-invoice",
    )


def test_an_invoiced_sale_is_voided_with_a_credit_note(
    pos, db_session: Session, monkeypatch, tenant
):
    monkeypatch.setattr(config, "KAFKA_ENABLED", True)
    cashier, _ = pos
    sale = _checkout(pos, [1, 0, 0])
    _handle(_authorized(sale["id"]), tenant)
    assert _invoice_status(db_session, sale["id"]) == "AUTHORIZED"

    error = cashier.error("POST", f"/api/pos/sales/{sale['id']}/cancel", 400)

    assert error["code"] == "CREDIT_NOTE_REQUIRED"
    assert cashier.get(f"/api/pos/sales/{sale['id']}")["status"] == "INVOICED"


def test_cashiers_can_send_a_sale_again_but_viewers_cannot(
    pos, client, auth_headers, monkeypatch
):
    monkeypatch.setattr(config, "KAFKA_ENABLED", True)
    cashier, _ = pos
    sale = _checkout(pos, [1, 0, 0])

    cashier.post(f"/api/admin/sales/{sale['id']}/request-invoice")
    viewer = Api(client, auth_headers(Role.VIEWER))
    error = viewer.error("POST", f"/api/admin/sales/{sale['id']}/request-invoice", 403)
    assert error["code"] == "PERMISSION_DENIED"
