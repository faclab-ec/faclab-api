"""Audit log (S3.5): every action of the catalog, driven through the API as a
user with a full name, leaves exactly one entry with the token's actor, written
in the operation's transaction; the app can't change nor delete entries."""

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from config import config
from src.audit.infra.models import AuditLogModel
from src.auth.domain.entities import Role
from src.invoicing.infra.invoice_messages import handle_invoice_message
from src.invoicing.infra.reconciliation import reconcile
from src.shared.app.audit import AuditAction
from src.shared.domain.tenant import TenantContext, TenantSource, use_tenant
from src.shared.infra.database import create_session_maker
from src.shared.infra.tenant import tenant_scope
from tests.integration.postgres.api import (
    Api,
    at_terminal,
    make_branch,
    make_customer,
    make_location,
    make_movement,
    make_presentation,
    make_product,
    make_supplier,
    make_terminal,
    make_warehouse,
    unit_id,
)
from tests.two_factor import totp_code

INSUFFICIENT_PRIVILEGE = "42501"
REQUEST_ID = "X-Request-Id"


@dataclass
class Actor:
    api: Api
    name: str
    user_id: int


@dataclass
class World:
    admin: Actor
    cashier: Actor
    manager: Actor
    warehouse: dict
    shelf: dict
    backroom: dict
    terminal: dict
    tenant: UUID
    # The audited call: who made it and its X-Request-Id
    actor: Actor | None = None
    request_id: str | None = None
    created: dict[str, Any] = field(default_factory=dict)

    def send(self, actor: Actor, method: str, path: str, json=None) -> Any:
        """The call under test, with its own X-Request-Id"""
        self.actor, self.request_id = actor, str(uuid4())
        return actor.api.request(
            method, path, json=json, headers={REQUEST_ID: self.request_id}
        )


def _user_id(engine: Engine, username: str) -> int:
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT id FROM users WHERE username = :u"), {"u": username}
        ).scalar_one()


@pytest.fixture
def world(client, auth_headers, pg_engine, tenant) -> World:
    def actor(role: Role, name: str, username: str, terminal=None) -> Actor:
        headers = auth_headers(role, full_name=name, username=username)
        if terminal is not None:
            headers = at_terminal(headers, terminal)
        return Actor(Api(client, headers), name, _user_id(pg_engine, username))

    admin = actor(Role.ADMIN, "Admin Uno", "admin-audit")
    warehouse = make_warehouse(admin.api)
    shelf = make_location(admin.api, warehouse["id"], "A1")
    backroom = make_location(admin.api, warehouse["id"], "B1")
    terminal = make_terminal(admin.api, shelf["id"])
    return World(
        admin=admin,
        cashier=actor(Role.CASHIER, "Caja Uno", "cashier-audit", terminal),
        manager=actor(Role.MANAGER, "Gerente Uno", "manager-audit", terminal),
        warehouse=warehouse,
        shelf=shelf,
        backroom=backroom,
        terminal=terminal,
        tenant=tenant,
    )


def _product(w: World, stock: int = 10, location: str = "shelf") -> dict:
    product = make_product(w.admin.api, sku=f"SKU-{uuid4().hex[:6]}", salePrice="10.00")
    if stock:
        location_id = w.shelf["id"] if location == "shelf" else w.backroom["id"]
        make_movement(w.admin.api, product["id"], stock, location_id)
    return product


def _product_body(product: dict, **changes) -> dict:
    return {
        "name": product["name"],
        "sku": product["sku"],
        "unitOfMeasureId": product.get("unitOfMeasureId"),
        "purchasePrice": "6.00",
        "salePrice": "10.00",
        "taxCode": "VAT_15",
        **changes,
    }


def _shift(w: World) -> dict:
    return w.cashier.api.post("/api/pos/shifts/open", {"openingBalance": "50.00"})


def _quick_sale(w: World) -> dict:
    product = _product(w)
    return w.cashier.api.post(
        "/api/pos/sales/quick",
        {
            "items": [{"productId": product["id"], "quantity": 1}],
            "payments": [{"amount": "11.50", "paymentMethod": "CASH"}],
        },
    )


def _draft_sale_with_item(w: World) -> tuple[dict, dict]:
    product = _product(w)
    sale = w.cashier.api.post("/api/pos/sales", {"isFinalConsumer": True})
    item = w.cashier.api.post(
        f"/api/pos/sales/{sale['id']}/items",
        {"productId": product["id"], "quantity": 1, "unitPrice": "10.00"},
    )
    return sale, item


def _refund(w: World) -> dict:
    _shift(w)
    sale = _quick_sale(w)
    [item] = w.cashier.api.get(f"/api/pos/sales/{sale['id']}/items")
    return w.cashier.api.post(
        "/api/pos/refunds",
        {
            "originalSaleId": sale["id"],
            "items": [{"saleItemId": item["id"], "quantity": 1}],
        },
    )


def _adjustment(w: World) -> dict:
    return w.admin.api.post(
        "/api/admin/adjustments",
        {"warehouseId": w.warehouse["id"], "reason": "physical_count"},
    )


def _transfer(w: World, confirmed: bool = False) -> dict:
    product = _product(w, location="backroom")
    transfer = w.admin.api.post(
        "/api/admin/transfers",
        {
            "sourceLocationId": w.backroom["id"],
            "destinationLocationId": w.shelf["id"],
        },
    )
    w.admin.api.post(
        f"/api/admin/transfers/{transfer['id']}/items",
        {"productId": product["id"], "quantity": 3},
    )
    if confirmed:
        w.admin.api.post(f"/api/admin/transfers/{transfer['id']}/confirm")
    return transfer


def _user(w: World, username: str = "nuevo") -> dict:
    return w.admin.api.post(
        "/api/admin/users",
        {
            "username": username,
            "email": f"{username}@test.local",
            "password": "Granos-de-Cafe-2026",
            "role": int(Role.CASHIER),
            "fullName": "Nuevo Usuario",
        },
    )


def _emission_point(w: World) -> dict:
    return w.admin.api.post(
        "/api/admin/emission-points",
        {"branchId": w.terminal["branchId"], "code": "002", "name": "Caja 2"},
    )


def _new_terminal(w: World) -> dict:
    return w.admin.api.post(
        "/api/admin/pos-terminals",
        {
            "branchId": w.terminal["branchId"],
            "emissionPointId": w.terminal["emissionPointId"],
            "defaultLocationId": w.shelf["id"],
            "code": "CAJA-02",
            "name": "Caja 2",
        },
    )


# One scenario per action: it prepares what it needs and makes the audited call
# with `w.send`, returning the resource id the entry must carry


def _product_created(w):
    return w.send(
        w.admin,
        "POST",
        "/api/admin/products",
        _product_body(
            {"name": "Taladro", "sku": "TAL-1", "unitOfMeasureId": unit_id(w.admin.api)}
        ),
    )["id"]


def _product_updated(w):
    product = _product(w, stock=0)
    body = _product_body(product, name="Taladro 600W")
    return w.send(w.admin, "PUT", f"/api/admin/products/{product['id']}", body)["id"]


def _product_price_changed(w):
    product = _product(w, stock=0)
    body = _product_body(product, salePrice="12.50")
    return w.send(w.admin, "PUT", f"/api/admin/products/{product['id']}", body)["id"]


def _product_deleted(w):
    product = _product(w, stock=0)
    w.send(w.admin, "DELETE", f"/api/admin/products/{product['id']}")
    return product["id"]


def _product_presentation_created(w):
    product = _product(w, stock=0)
    w.send(
        w.admin,
        "POST",
        f"/api/admin/products/{product['id']}/presentations",
        {"name": "Caja x12", "factor": 12, "barcode": f"BOX-{uuid4().hex[:8]}"},
    )
    return product["id"]


def _product_presentation_updated(w):
    product = _product(w, stock=0)
    box = make_presentation(w.admin.api, product["id"], "Caja x12", 12)
    w.send(
        w.admin,
        "PUT",
        f"/api/admin/products/{product['id']}/presentations/{box['id']}",
        {"name": "Caja x12", "factor": 12, "salePrice": "100.00"},
    )
    return product["id"]


def _product_presentation_deleted(w):
    product = _product(w, stock=0)
    box = make_presentation(w.admin.api, product["id"], "Caja x12", 12)
    w.send(
        w.admin,
        "DELETE",
        f"/api/admin/products/{product['id']}/presentations/{box['id']}",
    )
    return product["id"]


def _price_list(w: World, name: str = "Mayorista") -> dict:
    return w.admin.api.post("/api/admin/price-lists", {"name": name})


def _price_list_item(w: World, price_list: dict) -> dict:
    product = _product(w, stock=0)
    return w.admin.api.post(
        f"/api/admin/price-lists/{price_list['id']}/items",
        {"productId": product["id"], "price": "9.00"},
    )


def _price_list_created(w):
    return w.send(w.admin, "POST", "/api/admin/price-lists", {"name": "Mayorista"})[
        "id"
    ]


def _price_list_updated(w):
    price_list = _price_list(w)
    path = f"/api/admin/price-lists/{price_list['id']}"
    return w.send(w.admin, "PUT", path, {"name": "Mayorista", "isActive": False})["id"]


def _price_list_deleted(w):
    price_list = _price_list(w)
    w.send(w.admin, "DELETE", f"/api/admin/price-lists/{price_list['id']}")
    return price_list["id"]


def _price_list_item_created(w):
    price_list = _price_list(w)
    product = _product(w, stock=0)
    w.send(
        w.admin,
        "POST",
        f"/api/admin/price-lists/{price_list['id']}/items",
        {"productId": product["id"], "price": "9.00"},
    )
    return price_list["id"]


def _price_list_item_updated(w):
    price_list = _price_list(w)
    item = _price_list_item(w, price_list)
    w.send(
        w.admin,
        "PUT",
        f"/api/admin/price-lists/{price_list['id']}/items/{item['id']}",
        {"price": "8.50", "minQuantity": 10},
    )
    return price_list["id"]


def _price_list_item_deleted(w):
    price_list = _price_list(w)
    item = _price_list_item(w, price_list)
    w.send(
        w.admin,
        "DELETE",
        f"/api/admin/price-lists/{price_list['id']}/items/{item['id']}",
    )
    return price_list["id"]


def _customer_price_list_changed(w):
    price_list = _price_list(w)
    customer = make_customer(w.admin.api, seed=41, name="Maestro")
    return w.send(
        w.admin,
        "PUT",
        f"/api/admin/customers/{customer['id']}/price-list",
        {"priceListId": price_list["id"]},
    )["id"]


def _movement_created(w):
    product = _product(w, stock=0)
    return w.send(
        w.admin,
        "POST",
        "/api/admin/movements",
        {
            "productId": product["id"],
            "quantity": 5,
            "type": "IN",
            "locationId": w.shelf["id"],
        },
    )["id"]


def _adjustment_confirmed(w):
    product = _product(w)
    adjustment = _adjustment(w)
    w.admin.api.post(
        f"/api/admin/adjustments/{adjustment['id']}/items",
        {"productId": product["id"], "locationId": w.shelf["id"], "actualQuantity": 7},
    )
    w.send(w.admin, "POST", f"/api/admin/adjustments/{adjustment['id']}/confirm")
    return adjustment["id"]


def _adjustment_cancelled(w):
    adjustment = _adjustment(w)
    w.send(w.admin, "POST", f"/api/admin/adjustments/{adjustment['id']}/cancel")
    return adjustment["id"]


def _transfer_confirmed(w):
    transfer = _transfer(w)
    w.send(w.admin, "POST", f"/api/admin/transfers/{transfer['id']}/confirm")
    return transfer["id"]


def _transfer_received(w):
    transfer = _transfer(w, confirmed=True)
    w.send(w.admin, "POST", f"/api/admin/transfers/{transfer['id']}/receive")
    return transfer["id"]


def _transfer_cancelled(w):
    transfer = _transfer(w, confirmed=True)
    w.send(w.admin, "POST", f"/api/admin/transfers/{transfer['id']}/cancel")
    return transfer["id"]


def _sale_cancelled(w):
    _shift(w)
    sale = _quick_sale(w)
    path = f"/api/pos/sales/{sale['id']}/cancel"
    w.send(w.cashier, "POST", path, {"reason": "Error de cobro"})
    return sale["id"]


def _sale_price_overridden(w):
    _shift(w)
    sale, item = _draft_sale_with_item(w)
    path = f"/api/pos/sales/{sale['id']}/items/{item['id']}/price"
    w.send(w.cashier, "PUT", path, {"newPrice": "9.00", "reason": "Cliente frecuente"})
    return sale["id"]


def _sale_discount_applied(w):
    _shift(w)
    sale, _ = _draft_sale_with_item(w)
    path = f"/api/pos/sales/{sale['id']}/discount"
    w.send(w.cashier, "POST", path, {"discountType": "PERCENTAGE", "discountValue": 5})
    return sale["id"]


def _sale_invoice_requested(w):
    _shift(w)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "KAFKA_ENABLED", True)
        sale = _quick_sale(w)
        w.send(w.admin, "POST", f"/api/admin/sales/{sale['id']}/request-invoice")
    return sale["id"]


def _invoice_discrepancy_reviewed(w):
    _shift(w)
    _quick_sale(w)
    with pytest.MonkeyPatch.context() as patch:
        # Every confirmed sale without an invoice result is overdue
        patch.setattr(config, "INVOICE_RECONCILIATION_PENDING_MINUTES", -1)
        reconcile()
    [discrepancy] = w.admin.api.get("/api/admin/invoice-discrepancies")
    path = f"/api/admin/invoice-discrepancies/{discrepancy['id']}/review"
    w.send(w.manager, "POST", path, {"note": "Revisado con facturación"})
    return discrepancy["id"]


def _invoice_result(w: World, sale_id: int, event_type: str, status: str) -> None:
    """As the consumer does: in the tenant of its `faclab-tenant-id` header"""
    with tenant_scope(TenantContext(w.tenant, TenantSource.MESSAGE)):
        handle_invoice_message(
            {
                "schema_version": 1,
                "type": event_type,
                "invoiceId": "3f6c1a52-invoice",
                "saleId": str(sale_id),
                "status": status,
                "occurredAt": "2026-10-08T15:00:00.000Z",
            }
        )


def _discrepancy_of_cancelled_sale(w: World) -> dict:
    """A sale cancelled after a rejection, whose invoice the SRI authorized later"""
    _shift(w)
    product = _product(w)
    sale = w.cashier.api.post(
        "/api/pos/sales/quick",
        {
            "customerId": make_customer(w.admin.api)["id"],
            "items": [{"productId": product["id"], "quantity": 1}],
            "payments": [{"amount": "11.50", "paymentMethod": "CASH"}],
        },
    )
    _invoice_result(w, sale["id"], "InvoiceRejected", "rejected")
    w.cashier.api.post(f"/api/pos/sales/{sale['id']}/cancel", {"reason": "Error"})
    _invoice_result(w, sale["id"], "InvoiceAuthorized", "authorized")
    [discrepancy] = w.admin.api.get(
        "/api/admin/invoice-discrepancies", params={"kind": "authorized_on_cancelled"}
    )
    return discrepancy


def _credit_note_requested(w):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "KAFKA_ENABLED", True)
        discrepancy = _discrepancy_of_cancelled_sale(w)
        path = f"/api/admin/invoice-discrepancies/{discrepancy['id']}/credit-note"
        return w.send(w.manager, "POST", path, {"reason": "Venta anulada"})["id"]


def _credit_note_requested_again(w):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "KAFKA_ENABLED", True)
        discrepancy = _discrepancy_of_cancelled_sale(w)
        note = w.admin.api.post(
            f"/api/admin/invoice-discrepancies/{discrepancy['id']}/credit-note",
            {"reason": "Venta anulada"},
        )
        path = f"/api/admin/credit-notes/{note['id']}/request-again"
        w.send(w.manager, "POST", path)
    return note["id"]


def _refund_processed(w):
    refund = _refund(w)
    w.send(
        w.manager,
        "POST",
        f"/api/pos/refunds/{refund['id']}/process",
        {"payments": [{"amount": "11.50", "paymentMethod": "CASH"}]},
    )
    return refund["id"]


def _refund_cancelled(w):
    refund = _refund(w)
    w.send(w.cashier, "POST", f"/api/pos/refunds/{refund['id']}/cancel")
    return refund["id"]


def _cash_movement_registered(w):
    shift = _shift(w)
    return w.send(
        w.cashier,
        "POST",
        f"/api/pos/shifts/{shift['id']}/cash-movements",
        {"type": "OUT", "amount": "5.00", "reason": "Cambio"},
    )["id"]


def _customer_payment_recorded(w):
    """A payment on account of a sale on credit, in the shift's cash (S5.5)"""
    customer = make_customer(w.admin.api, seed=43, name="Constructora")
    w.admin.api.put(
        f"/api/admin/customers/{customer['id']}",
        {
            "name": "Constructora",
            "taxId": customer["taxId"],
            "taxType": 2,
            "creditLimit": 500,
            "paymentTerms": 30,
        },
    )
    _shift(w)
    product = _product(w)
    w.cashier.api.post(
        "/api/pos/sales/quick",
        {
            "customerId": customer["id"],
            "items": [{"productId": product["id"], "quantity": 1}],
            "payments": [{"amount": "11.50", "paymentMethod": "CREDIT"}],
        },
    )
    return w.send(
        w.cashier,
        "POST",
        "/api/pos/customer-payments",
        {"customerId": customer["id"], "amount": "5.00", "paymentMethod": "CASH"},
    )["id"]


def _received_order(w) -> dict:
    """An order of 2 units at 5.00 received at the shelf (S5.7): 11.50 owed"""
    api = w.admin.api
    supplier = make_supplier(api, seed=44, name="Distribuidora")
    product = _product(w, stock=0)
    po = api.post("/api/admin/purchase-orders", {"supplierId": supplier["id"]})
    item = api.post(
        "/api/admin/purchase-order-items",
        {
            "purchaseOrderId": po["id"],
            "productId": product["id"],
            "quantityOrdered": 2,
            "unitCost": "5.00",
        },
    )
    api.post(f"/api/admin/purchase-orders/{po['id']}/send")
    api.post(
        f"/api/admin/purchase-orders/{po['id']}/receive",
        {
            "items": [
                {
                    "purchaseOrderItemId": item["id"],
                    "quantityReceived": 2,
                    "locationId": w.shelf["id"],
                }
            ]
        },
    )
    return {"supplier": supplier, "po": po, "item": item}


def _supplier_return_confirmed(w):
    received = _received_order(w)
    supplier_return = w.admin.api.post(
        "/api/admin/supplier-returns", {"purchaseOrderId": received["po"]["id"]}
    )
    w.admin.api.post(
        f"/api/admin/supplier-returns/{supplier_return['id']}/items",
        {
            "purchaseOrderItemId": received["item"]["id"],
            "quantity": 1,
            "locationId": w.shelf["id"],
        },
    )
    w.send(
        w.admin,
        "POST",
        f"/api/admin/supplier-returns/{supplier_return['id']}/confirm",
        {},
    )
    return supplier_return["id"]


def _supplier_payment_recorded(w):
    received = _received_order(w)
    return w.send(
        w.admin,
        "POST",
        "/api/admin/supplier-payments",
        {
            "supplierId": received["supplier"]["id"],
            "amount": "11.50",
            "paymentMethod": "TRANSFER",
        },
    )["id"]


def _import_confirmed(w):
    unit_id(w.admin.api)
    content = b"sku,nombre,unidad,precio_venta\nIMP-1,Martillo,und,9.50\n"
    uploaded = w.admin.api.post(
        "/api/admin/imports",
        files={"file": ("productos.csv", content, "text/csv")},
        data={"kind": "PRODUCTS", "mode": "SKIP"},
    )
    return w.send(w.admin, "POST", f"/api/admin/imports/{uploaded['id']}/confirm")["id"]


def _data_export_requested(w):
    return w.send(w.admin, "POST", "/api/admin/data-exports")["id"]


def _shift_opened(w):
    path = "/api/pos/shifts/open"
    return w.send(w.cashier, "POST", path, {"openingBalance": "50.00"})["id"]


def _shift_closed(w):
    shift = _shift(w)
    path = f"/api/pos/shifts/{shift['id']}/close"
    w.send(w.cashier, "POST", path, {"closingBalance": "50.00"})
    return shift["id"]


def _user_created(w):
    return w.send(
        w.admin,
        "POST",
        "/api/admin/users",
        {
            "username": "creado",
            "email": "creado@test.local",
            "password": "Granos-de-Cafe-2026",
            "role": int(Role.CASHIER),
        },
    )["id"]


def _user_role_changed(w):
    user = _user(w)
    path = f"/api/admin/users/{user['id']}/role"
    w.send(w.admin, "PUT", path, {"role": int(Role.MANAGER)})
    return user["id"]


def _user_branches_changed(w):
    user = _user(w)
    path = f"/api/admin/users/{user['id']}/branches"
    w.send(w.admin, "PUT", path, {"branchIds": [w.terminal["branchId"]]})
    return user["id"]


def _user_renamed(w):
    user = _user(w)
    path = f"/api/admin/users/{user['id']}/profile"
    w.send(w.admin, "PUT", path, {"fullName": "Nombre Nuevo"})
    return user["id"]


def _user_activated(w):
    user = _user(w)
    w.admin.api.post(f"/api/admin/users/{user['id']}/deactivate")
    w.send(w.admin, "POST", f"/api/admin/users/{user['id']}/activate")
    return user["id"]


def _user_deactivated(w):
    user = _user(w)
    w.send(w.admin, "POST", f"/api/admin/users/{user['id']}/deactivate")
    return user["id"]


def _user_password_reset(w):
    user = _user(w)
    path = f"/api/admin/users/{user['id']}/reset-password"
    w.send(w.admin, "POST", path, {"newPassword": "Otra-Clave-456"})
    return user["id"]


def _user_sessions_revoked(w):
    user = _user(w)
    w.send(w.admin, "POST", f"/api/admin/users/{user['id']}/revoke-sessions")
    return user["id"]


def _user_two_factor_reset(w):
    """The cashier turns the second factor on from their account and loses
    the phone (S9.5)"""
    user = _user(w)
    login = w.admin.api.client.post(
        "/api/auth/login",
        json={"username": "nuevo", "password": "Granos-de-Cafe-2026"},
    )
    me = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}
    setup = w.admin.api.client.post(
        "/api/auth/two-factor/setup",
        json={"password": "Granos-de-Cafe-2026"},
        headers=me,
    )
    enabled = w.admin.api.client.post(
        "/api/auth/two-factor/enable",
        json={"code": totp_code(setup.json()["data"]["secret"])},
        headers=me,
    )
    assert enabled.status_code == 200, enabled.text
    w.send(w.admin, "POST", f"/api/admin/users/{user['id']}/reset-two-factor")
    return user["id"]


def _branch_created(w):
    body = {"establishmentCode": "002", "name": "Norte"}
    return w.send(w.admin, "POST", "/api/admin/branches", body)["id"]


def _branch_updated(w):
    branch = make_branch(w.admin.api, "002", "Norte")
    body = {"establishmentCode": "002", "name": "Norte 2"}
    return w.send(w.admin, "PUT", f"/api/admin/branches/{branch['id']}", body)["id"]


def _branch_deleted(w):
    branch = make_branch(w.admin.api, "002", "Norte")
    w.send(w.admin, "DELETE", f"/api/admin/branches/{branch['id']}")
    return branch["id"]


def _emission_point_created(w):
    body = {"branchId": w.terminal["branchId"], "code": "002"}
    return w.send(w.admin, "POST", "/api/admin/emission-points", body)["id"]


def _emission_point_updated(w):
    point = _emission_point(w)
    path = f"/api/admin/emission-points/{point['id']}"
    return w.send(w.admin, "PUT", path, {"code": "002", "name": "Caja 2B"})["id"]


def _emission_point_deleted(w):
    point = _emission_point(w)
    w.send(w.admin, "DELETE", f"/api/admin/emission-points/{point['id']}")
    return point["id"]


def _pos_terminal_created(w):
    return w.send(
        w.admin,
        "POST",
        "/api/admin/pos-terminals",
        {
            "branchId": w.terminal["branchId"],
            "emissionPointId": w.terminal["emissionPointId"],
            "defaultLocationId": w.shelf["id"],
            "code": "CAJA-02",
            "name": "Caja 2",
        },
    )["id"]


def _pos_terminal_updated(w):
    terminal = _new_terminal(w)
    return w.send(
        w.admin,
        "PUT",
        f"/api/admin/pos-terminals/{terminal['id']}",
        {
            "emissionPointId": terminal["emissionPointId"],
            "defaultLocationId": w.backroom["id"],
            "code": "CAJA-02",
            "name": "Caja 2",
        },
    )["id"]


def _pos_terminal_deleted(w):
    terminal = _new_terminal(w)
    w.send(w.admin, "DELETE", f"/api/admin/pos-terminals/{terminal['id']}")
    return terminal["id"]


def _integration(w: World) -> dict:
    return w.admin.api.post(
        "/api/admin/integrations", {"name": "Tienda web", "scopes": ["stock:read"]}
    )


def _integration_created(w):
    body = {"name": "Tienda web", "scopes": ["stock:read", "sales:write"]}
    return w.send(w.admin, "POST", "/api/admin/integrations", body)["id"]


def _integration_updated(w):
    client = _integration(w)
    body = {"name": "Tienda web", "scopes": ["stock:read", "sales:read"]}
    return w.send(w.admin, "PUT", f"/api/admin/integrations/{client['id']}", body)["id"]


def _integration_secret_created(w):
    client = _integration(w)
    w.send(w.admin, "POST", f"/api/admin/integrations/{client['id']}/secrets", {})
    return client["id"]


def _integration_secret_revoked(w):
    client = _integration(w)
    secret_id = client["secrets"][0]["id"]
    w.send(
        w.admin,
        "POST",
        f"/api/admin/integrations/{client['id']}/secrets/{secret_id}/revoke",
    )
    return client["id"]


def _integration_revoked(w):
    client = _integration(w)
    path = f"/api/admin/integrations/{client['id']}/revoke"
    return w.send(w.admin, "POST", path)["id"]


# A public address: the URL needs no DNS
WEBHOOK_URL = "https://93.184.215.14/hooks?token=receptor"
WEBHOOKS = "/api/admin/webhook-endpoints"


def _webhook_endpoint(w: World) -> dict:
    return w.admin.api.post(
        WEBHOOKS, {"url": WEBHOOK_URL, "eventTypes": ["sale.confirmed"]}
    )


def _webhook_endpoint_created(w):
    body = {"url": WEBHOOK_URL, "eventTypes": ["sale.confirmed", "stock.changed"]}
    return w.send(w.admin, "POST", WEBHOOKS, body)["id"]


def _webhook_endpoint_updated(w):
    endpoint = _webhook_endpoint(w)
    body = {"url": WEBHOOK_URL, "eventTypes": ["sale.cancelled"]}
    return w.send(w.admin, "PUT", f"{WEBHOOKS}/{endpoint['id']}", body)["id"]


def _webhook_endpoint_deleted(w):
    endpoint = _webhook_endpoint(w)
    w.send(w.admin, "DELETE", f"{WEBHOOKS}/{endpoint['id']}")
    return endpoint["id"]


def _webhook_endpoint_enabled(w):
    endpoint = _webhook_endpoint(w)
    w.admin.api.post(f"{WEBHOOKS}/{endpoint['id']}/disable")
    return w.send(w.admin, "POST", f"{WEBHOOKS}/{endpoint['id']}/enable")["id"]


def _webhook_endpoint_disabled(w):
    endpoint = _webhook_endpoint(w)
    return w.send(w.admin, "POST", f"{WEBHOOKS}/{endpoint['id']}/disable")["id"]


def _webhook_endpoint_secret_rotated(w):
    endpoint = _webhook_endpoint(w)
    path = f"{WEBHOOKS}/{endpoint['id']}/rotate-secret"
    return w.send(w.admin, "POST", path, {})["id"]


SCENARIOS: dict[AuditAction, Callable[[World], int]] = {
    AuditAction.PRODUCT_CREATED: _product_created,
    AuditAction.PRODUCT_UPDATED: _product_updated,
    AuditAction.PRODUCT_PRICE_CHANGED: _product_price_changed,
    AuditAction.PRODUCT_DELETED: _product_deleted,
    AuditAction.PRODUCT_PRESENTATION_CREATED: _product_presentation_created,
    AuditAction.PRODUCT_PRESENTATION_UPDATED: _product_presentation_updated,
    AuditAction.PRODUCT_PRESENTATION_DELETED: _product_presentation_deleted,
    AuditAction.PRICE_LIST_CREATED: _price_list_created,
    AuditAction.PRICE_LIST_UPDATED: _price_list_updated,
    AuditAction.PRICE_LIST_DELETED: _price_list_deleted,
    AuditAction.PRICE_LIST_ITEM_CREATED: _price_list_item_created,
    AuditAction.PRICE_LIST_ITEM_UPDATED: _price_list_item_updated,
    AuditAction.PRICE_LIST_ITEM_DELETED: _price_list_item_deleted,
    AuditAction.CUSTOMER_PRICE_LIST_CHANGED: _customer_price_list_changed,
    AuditAction.MOVEMENT_CREATED: _movement_created,
    AuditAction.ADJUSTMENT_CONFIRMED: _adjustment_confirmed,
    AuditAction.ADJUSTMENT_CANCELLED: _adjustment_cancelled,
    AuditAction.TRANSFER_CONFIRMED: _transfer_confirmed,
    AuditAction.TRANSFER_RECEIVED: _transfer_received,
    AuditAction.TRANSFER_CANCELLED: _transfer_cancelled,
    AuditAction.SALE_CANCELLED: _sale_cancelled,
    AuditAction.SALE_PRICE_OVERRIDDEN: _sale_price_overridden,
    AuditAction.SALE_DISCOUNT_APPLIED: _sale_discount_applied,
    AuditAction.SALE_INVOICE_REQUESTED: _sale_invoice_requested,
    AuditAction.INVOICE_DISCREPANCY_REVIEWED: _invoice_discrepancy_reviewed,
    AuditAction.CREDIT_NOTE_REQUESTED: _credit_note_requested,
    AuditAction.CREDIT_NOTE_REQUESTED_AGAIN: _credit_note_requested_again,
    AuditAction.REFUND_PROCESSED: _refund_processed,
    AuditAction.REFUND_CANCELLED: _refund_cancelled,
    AuditAction.CASH_MOVEMENT_REGISTERED: _cash_movement_registered,
    AuditAction.CUSTOMER_PAYMENT_RECORDED: _customer_payment_recorded,
    AuditAction.SUPPLIER_RETURN_CONFIRMED: _supplier_return_confirmed,
    AuditAction.SUPPLIER_PAYMENT_RECORDED: _supplier_payment_recorded,
    AuditAction.SHIFT_OPENED: _shift_opened,
    AuditAction.SHIFT_CLOSED: _shift_closed,
    AuditAction.USER_CREATED: _user_created,
    AuditAction.USER_ROLE_CHANGED: _user_role_changed,
    AuditAction.USER_BRANCHES_CHANGED: _user_branches_changed,
    AuditAction.USER_RENAMED: _user_renamed,
    AuditAction.USER_ACTIVATED: _user_activated,
    AuditAction.USER_DEACTIVATED: _user_deactivated,
    AuditAction.USER_PASSWORD_RESET: _user_password_reset,
    AuditAction.USER_SESSIONS_REVOKED: _user_sessions_revoked,
    AuditAction.USER_TWO_FACTOR_RESET: _user_two_factor_reset,
    AuditAction.BRANCH_CREATED: _branch_created,
    AuditAction.BRANCH_UPDATED: _branch_updated,
    AuditAction.BRANCH_DELETED: _branch_deleted,
    AuditAction.EMISSION_POINT_CREATED: _emission_point_created,
    AuditAction.EMISSION_POINT_UPDATED: _emission_point_updated,
    AuditAction.EMISSION_POINT_DELETED: _emission_point_deleted,
    AuditAction.POS_TERMINAL_CREATED: _pos_terminal_created,
    AuditAction.POS_TERMINAL_UPDATED: _pos_terminal_updated,
    AuditAction.POS_TERMINAL_DELETED: _pos_terminal_deleted,
    AuditAction.IMPORT_CONFIRMED: _import_confirmed,
    AuditAction.DATA_EXPORT_REQUESTED: _data_export_requested,
    AuditAction.INTEGRATION_CREATED: _integration_created,
    AuditAction.INTEGRATION_UPDATED: _integration_updated,
    AuditAction.INTEGRATION_SECRET_CREATED: _integration_secret_created,
    AuditAction.INTEGRATION_SECRET_REVOKED: _integration_secret_revoked,
    AuditAction.INTEGRATION_REVOKED: _integration_revoked,
    AuditAction.WEBHOOK_ENDPOINT_CREATED: _webhook_endpoint_created,
    AuditAction.WEBHOOK_ENDPOINT_UPDATED: _webhook_endpoint_updated,
    AuditAction.WEBHOOK_ENDPOINT_DELETED: _webhook_endpoint_deleted,
    AuditAction.WEBHOOK_ENDPOINT_ENABLED: _webhook_endpoint_enabled,
    AuditAction.WEBHOOK_ENDPOINT_DISABLED: _webhook_endpoint_disabled,
    AuditAction.WEBHOOK_ENDPOINT_SECRET_ROTATED: _webhook_endpoint_secret_rotated,
}


def _entries_of_request(db_session: Session, request_id: str) -> list[AuditLogModel]:
    return list(
        db_session.scalars(
            select(AuditLogModel).where(AuditLogModel.request_id == request_id)
        )
    )


# What the platform's operators do from the console (S8.5): signed by the
# operator, source `task`, no resource id. Their scenarios are in
# test_platform_console.py
PLATFORM_ACTIONS = {
    AuditAction.TENANT_PROVISIONED,
    AuditAction.TENANT_SUSPENDED,
    AuditAction.TENANT_ACTIVATED,
    AuditAction.SUBSCRIPTION_CHANGED,
    AuditAction.TENANT_OFFBOARDING_STARTED,
    AuditAction.TENANT_OFFBOARDING_CANCELLED,
    AuditAction.TENANT_ANONYMIZED,
}


def test_every_action_has_its_scenario():
    assert set(SCENARIOS) | PLATFORM_ACTIONS == set(AuditAction)
    assert not set(SCENARIOS) & PLATFORM_ACTIONS


@pytest.mark.parametrize("action", list(SCENARIOS), ids=str)
def test_each_action_leaves_one_entry_signed_by_the_token(
    world, db_session, tenant, action
):
    resource_id = SCENARIOS[action](world)

    assert world.actor is not None and world.request_id is not None
    [entry] = _entries_of_request(db_session, world.request_id)
    assert entry.action == action.value
    assert (entry.resource_type, entry.resource_id) == (action.resource, resource_id)
    assert (entry.actor_user_id, entry.actor_name) == (
        world.actor.user_id,
        world.actor.name,
    )
    assert entry.source == "request"
    assert entry.tenant_id == tenant
    # And the admin reads it in the log
    listed = world.admin.api.get(
        "/api/admin/audit-log", params={"action": action.value}
    )
    [shown] = [item for item in listed if item["id"] == entry.id]
    assert shown["requestId"] == world.request_id


def test_an_entry_keeps_the_relevant_fields_and_the_sales_branch(world, db_session):
    _sale_cancelled(world)

    [entry] = _entries_of_request(db_session, world.request_id or "")
    assert entry.branch_id == world.terminal["branchId"]
    # Money as a decimal string, without the padding of its column
    assert entry.before == {"status": "CONFIRMED", "total": "11.5"}
    assert entry.after == {"status": "CANCELLED", "reason": "Error de cobro"}


def test_a_price_change_keeps_both_prices_as_the_same_kind_of_text(world, db_session):
    """QA FQA-H-44: the old one was "10.000000" and the new one the number 12.1"""
    product = _product(world, stock=0)
    path = f"/api/admin/products/{product['id']}"

    world.send(world.admin, "PUT", path, _product_body(product, salePrice="12.10"))

    [entry] = _entries_of_request(db_session, world.request_id or "")
    assert entry.action == "product.price_changed"
    assert (entry.before, entry.after) == ({"sale_price": "10"}, {"sale_price": "12.1"})


def test_a_price_sent_again_is_not_a_change(world, db_session):
    """QA FQA-H-44: 12.10 came as a float, which isn't equal to its Decimal"""
    product = _product(world, stock=0)
    path = f"/api/admin/products/{product['id']}"
    body = _product_body(product, salePrice="12.10", purchasePrice="6.30")
    world.admin.api.put(path, body)

    world.send(world.admin, "PUT", path, body)
    assert _entries_of_request(db_session, world.request_id or "") == []

    # Only what changed is listed
    world.send(world.admin, "PUT", path, {**body, "taxCode": "VAT_0"})
    [entry] = _entries_of_request(db_session, world.request_id or "")
    assert set(entry.after or {}) == {"tax_code"}


def test_a_user_entry_has_no_password_nor_email(world, db_session):
    _user_created(world)
    _user_password_reset(world)

    for entry in db_session.scalars(select(AuditLogModel)):
        stored = f"{entry.before} {entry.after}"
        assert "Temporal-123" not in stored
        assert "Otra-Clave-456" not in stored
        assert "@test.local" not in stored


def test_an_integration_entry_has_no_secret_nor_its_hash(world, db_session):
    client = world.admin.api.post(
        "/api/admin/integrations", {"name": "Tienda web", "scopes": ["stock:read"]}
    )
    rotated = world.admin.api.post(
        f"/api/admin/integrations/{client['id']}/secrets", {}
    )
    hashes = [
        row[0]
        for row in db_session.execute(
            text("SELECT secret_hash FROM integration_client_secrets")
        )
    ]

    for entry in db_session.scalars(select(AuditLogModel)):
        stored = f"{entry.before} {entry.after}"
        assert client["clientSecret"] not in stored
        assert rotated["clientSecret"] not in stored
        assert not any(hashed in stored for hashed in hashes)


def test_a_webhook_entry_has_no_secret_nor_the_url_s_query(world, db_session):
    endpoint = _webhook_endpoint(world)
    world.admin.api.post(f"{WEBHOOKS}/{endpoint['id']}/rotate-secret", {})
    secrets = world.admin.api.get(f"{WEBHOOKS}/{endpoint['id']}/secret")
    sealed = [
        value
        for row in db_session.execute(
            text(
                "SELECT secret_ciphertext, previous_secret_ciphertext "
                "FROM webhook_endpoints"
            )
        )
        for value in row
        if value
    ]

    entries = list(db_session.scalars(select(AuditLogModel)))
    assert entries
    for entry in entries:
        stored = f"{entry.before} {entry.after}"
        assert secrets["secret"] not in stored
        assert secrets["previousSecret"] not in stored
        assert not any(value in stored for value in sealed)
        assert "receptor" not in stored


# The operation's transaction


def test_the_entry_is_written_in_the_operations_transaction(world, pg_engine):
    product_id = _product_price_changed(world)

    with pg_engine.connect() as conn:
        entry_xmin = conn.execute(
            text("SELECT xmin::text FROM audit_log WHERE request_id = :r"),
            {"r": world.request_id},
        ).scalar_one()
        product_xmin = conn.execute(
            text("SELECT xmin::text FROM products WHERE id = :id"), {"id": product_id}
        ).scalar_one()
    assert entry_xmin == product_xmin


def test_a_failed_operation_leaves_no_entry(world, db_session):
    """The price override is recorded before the stock is taken: when the
    stock isn't there, the whole sale and its entry roll back"""
    _shift(world)
    product = _product(world, stock=1)

    error = world.cashier.api.error(
        "POST",
        "/api/pos/sales/quick",
        400,
        json={
            "items": [
                {
                    "productId": product["id"],
                    "quantity": 5,
                    "unitPrice": "9.00",
                    "overrideReason": "Cliente frecuente",
                }
            ],
            "payments": [{"amount": "60.00", "paymentMethod": "CASH"}],
        },
    )

    assert error["code"] == "INSUFFICIENT_STOCK"
    actions = {entry.action for entry in db_session.scalars(select(AuditLogModel))}
    assert AuditAction.SALE_PRICE_OVERRIDDEN.value not in actions


def test_a_quick_sale_records_each_new_price_and_its_discount(world, db_session):
    _shift(world)
    first, second = _product(world), _product(world)

    sale = world.send(
        world.cashier,
        "POST",
        "/api/pos/sales/quick",
        {
            "items": [
                {
                    "productId": first["id"],
                    "quantity": 1,
                    "unitPrice": "9.00",
                    "overrideReason": "Cliente frecuente",
                },
                {"productId": second["id"], "quantity": 1},
            ],
            "discountType": "AMOUNT",
            "discountValue": 1,
            "payments": [{"amount": "30.00", "paymentMethod": "CASH"}],
        },
    )

    entries = _entries_of_request(db_session, world.request_id or "")
    assert sorted(entry.action for entry in entries) == [
        AuditAction.SALE_DISCOUNT_APPLIED.value,
        AuditAction.SALE_PRICE_OVERRIDDEN.value,
    ]
    assert {entry.resource_id for entry in entries} == {sale["id"]}


# Immutability


@pytest.fixture
def app_session(pg_engine, tenant):
    """A session of faclab_app inside the tenant, as a request has"""
    factory = create_session_maker(os.environ["DATABASE_URL"])
    with use_tenant(TenantContext(tenant, TenantSource.TASK)), factory() as session:
        yield session
    factory.kw["bind"].dispose()


@pytest.mark.parametrize(
    "statement",
    ["UPDATE audit_log SET action = 'x'", "DELETE FROM audit_log"],
    ids=["update", "delete"],
)
def test_the_app_cant_change_nor_delete_entries(world, app_session, statement):
    _branch_created(world)

    with pytest.raises(ProgrammingError) as error:
        app_session.execute(text(statement))

    assert getattr(error.value.orig, "pgcode", None) == INSUFFICIENT_PRIVILEGE


def test_only_inserting_and_reading_are_granted(pg_engine):
    with pg_engine.connect() as conn:
        privileges = {
            (role, privilege): conn.execute(
                text("SELECT has_table_privilege(:role, 'audit_log', :privilege)"),
                {"role": role, "privilege": privilege},
            ).scalar_one()
            for role in ("faclab_app", "faclab_worker")
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
        }

    assert {key for key, granted in privileges.items() if granted} == {
        ("faclab_app", "SELECT"),
        ("faclab_app", "INSERT"),
        ("faclab_worker", "SELECT"),
        ("faclab_worker", "INSERT"),
    }


# The route


def test_the_log_is_filtered_and_paginated(world):
    branch_id = _branch_created(world)
    _shift_opened(world)
    cashier_shift = world.request_id
    _product_created(world)
    api = world.admin.api

    def listed(**params) -> list[str]:
        return [
            entry["action"] for entry in api.get("/api/admin/audit-log", params=params)
        ]

    assert listed(actorId=world.cashier.user_id) == ["shift.opened"]
    assert listed(resourceType="branch", resourceId=branch_id) == ["branch.created"]
    assert listed(branchId=world.terminal["branchId"])[0] == "shift.opened"
    response = api.client.get(
        "/api/admin/audit-log",
        params={"limit": 1, "resourceType": "product"},
        headers=api.headers,
    )
    body = response.json()
    assert body["meta"]["pagination"]["limit"] == 1
    assert [entry["action"] for entry in body["data"]] == ["product.created"]
    [shift_entry] = api.get("/api/admin/audit-log", params={"action": "shift.opened"})
    assert shift_entry["requestId"] == cashier_shift
    assert shift_entry["actorName"] == "Caja Uno"


def test_only_the_admin_reads_the_log(client, auth_headers):
    manager = Api(client, auth_headers(Role.MANAGER))

    error = manager.error("GET", "/api/admin/audit-log", 403)

    assert error["code"] == "PERMISSION_DENIED"
