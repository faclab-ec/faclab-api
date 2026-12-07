"""One tenant's full graph, built through the API: the isolation suite builds it
for tenant A and tenant B and calls every route of one with the ids of the other.

Every name, SKU and code carries the tenant's marker, and tax ids come from its
seed, so a response of A that shows any of B's markers is a leak."""

from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest

from config import config
from src.data_protection.infra.runner import run_exports
from src.invoicing.infra.invoice_messages import handle_invoice_message
from src.invoicing.infra.reconciliation import reconcile
from src.shared.domain.tenant import TenantContext, TenantSource
from src.shared.infra.tenant import tenant_scope
from tests.integration.postgres.api import (
    Api,
    make_branch,
    make_customer,
    make_location,
    make_movement,
    make_presentation,
    make_product,
    make_supplier,
    make_warehouse,
    national_id,
    with_key,
)
from tests.integration.postgres.public_api import integration_headers

# An id no sequence reaches: what a row of another tenant must look like
MISSING = 2_000_000_000
MISSING_TEXT = "NO-SUCH-VALUE"

Ids = dict[str, Any]


def customer_tax_id(seed: int) -> str:
    return national_id(seed * 10 + 1)


def supplier_tax_id(seed: int) -> str:
    return national_id(seed * 10 + 2) + "001"


def build_tenant(api: Api, marker: str, seed: int, tenant_id: UUID) -> Ids:
    """Every kind of row a route can reach, with the state its routes need: a
    draft and a partly received order, a draft adjustment and transfer, an open
    shift with a draft and a confirmed sale and a pending refund"""
    m = marker
    ids: Ids = {"marker": m, "seed": seed}

    ids["category"] = api.post("/api/admin/categories", {"name": f"{m} Herramientas"})[
        "id"
    ]
    ids["uom"] = api.post(
        "/api/admin/units-of-measure", {"name": f"{m} Unidad", "symbol": f"{m}-u"}
    )["id"]
    ids["sku"] = f"{m}-SKU-1"
    # Thresholds above its stock: the low stock and reorder alerts list it
    ids["product"] = make_product(
        api,
        ids["sku"],
        name=f"{m} Martillo",
        barcode=f"{seed}786100000001",
        categoryId=ids["category"],
        unitOfMeasureId=ids["uom"],
        minStock=100,
        reorderPoint=100,
    )["id"]
    ids["product_out"] = make_product(api, f"{m}-SKU-2", name=f"{m} Clavo")["id"]
    # A box of 10 of the product, with its own barcode (S5.2)
    ids["presentation_barcode"] = f"{seed}786100000010"
    ids["presentation"] = make_presentation(
        api,
        ids["product"],
        f"{m} Caja x10",
        10,
        barcode=ids["presentation_barcode"],
        salePrice="95.00",
    )["id"]

    ids["branch"] = make_branch(api, "001", name=f"{m} Matriz")["id"]
    ids["emission_point"] = api.post(
        "/api/admin/emission-points",
        {"branchId": ids["branch"], "code": "001", "name": f"{m} Caja"},
    )["id"]
    ids["warehouse"] = make_warehouse(api, f"{m}-WH1", branch_id=ids["branch"])["id"]
    ids["location"] = make_location(api, ids["warehouse"], f"{m}-A1")["id"]
    ids["location2"] = make_location(api, ids["warehouse"], f"{m}-A2")["id"]
    ids["terminal"] = api.post(
        "/api/admin/pos-terminals",
        {
            "branchId": ids["branch"],
            "emissionPointId": ids["emission_point"],
            "defaultLocationId": ids["location"],
            "code": f"{m}-CAJA-01",
            "name": f"{m} Caja 1",
        },
    )["id"]
    # A terminal without a shift: opening one there is a call that succeeds
    ids["terminal2"] = api.post(
        "/api/admin/pos-terminals",
        {
            "branchId": ids["branch"],
            "emissionPointId": ids["emission_point"],
            "defaultLocationId": ids["location"],
            "code": f"{m}-CAJA-02",
            "name": f"{m} Caja 2",
        },
    )["id"]
    make_movement(api, ids["product"], 50, ids["location"])
    # Out of stock: a stock row at zero
    make_movement(api, ids["product_out"], 5, ids["location"])
    make_movement(api, ids["product_out"], -5, ids["location"])

    ids["lot"] = api.post(
        "/api/admin/lots",
        {
            "productId": ids["product"],
            "lotNumber": f"{m}-LOT-1",
            "initialQuantity": 5,
            "expirationDate": (date.today() + timedelta(days=10)).isoformat(),
        },
    )["id"]
    ids["serial"] = api.post(
        "/api/admin/serials",
        {
            "productId": ids["product"],
            "serialNumber": f"{m}-SN-1",
            "lotId": ids["lot"],
            "locationId": ids["location"],
        },
    )["id"]

    ids["tax_id"] = customer_tax_id(seed)
    ids["customer"] = make_customer(api, seed * 10 + 1, name=f"{m} Cliente")["id"]
    ids["customer_contact"] = api.post(
        f"/api/admin/customers/{ids['customer']}/contacts", {"name": f"{m} Contacto"}
    )["id"]
    # Price lists (S5.3): a builder's list prices the product's unit (its box
    # takes 10 × it) and the branch's list the other product. The sales below
    # are of the other customer, at the product's price
    ids["price_list"] = api.post("/api/admin/price-lists", {"name": f"{m} Mayorista"})[
        "id"
    ]
    ids["price_list_item"] = api.post(
        f"/api/admin/price-lists/{ids['price_list']}/items",
        {"productId": ids["product"], "price": "9.00"},
    )["id"]
    ids["branch_price_list"] = api.post(
        "/api/admin/price-lists", {"name": f"{m} Sucursal"}
    )["id"]
    api.post(
        f"/api/admin/price-lists/{ids['branch_price_list']}/items",
        {"productId": ids["product_out"], "price": "1.00"},
    )
    api.put(
        f"/api/admin/branches/{ids['branch']}",
        {
            "establishmentCode": "001",
            "name": f"{m} Matriz",
            "priceListId": ids["branch_price_list"],
        },
    )
    ids["wholesale_customer"] = make_customer(api, seed * 10 + 3, name=f"{m} Maestro")[
        "id"
    ]
    api.put(
        f"/api/admin/customers/{ids['wholesale_customer']}/price-list",
        {"priceListId": ids["price_list"]},
    )
    # Buys on credit (S5.5)
    ids["credit_customer"] = make_customer(api, seed * 10 + 4, name=f"{m} Obra")["id"]
    api.put(
        f"/api/admin/customers/{ids['credit_customer']}",
        {
            "name": f"{m} Obra",
            "taxId": national_id(seed * 10 + 4),
            "taxType": 2,
            "creditLimit": 1000,
            "paymentTerms": 30,
        },
    )

    ids["supplier"] = make_supplier(api, seed * 10 + 2, name=f"{m} Proveedor")["id"]
    ids["supplier_contact"] = api.post(
        f"/api/admin/suppliers/{ids['supplier']}/contacts", {"name": f"{m} Vendedor"}
    )["id"]
    ids["supplier_product"] = api.post(
        f"/api/admin/suppliers/{ids['supplier']}/products",
        {
            "productId": ids["product"],
            "purchasePrice": "5.00",
            "supplierSku": f"{m}-SUP-1",
        },
    )["id"]

    ids["po_draft"], ids["po_draft_item"] = _order(api, ids)
    ids["po_sent"], ids["po_sent_item"] = _order(api, ids)
    api.post(f"/api/admin/purchase-orders/{ids['po_sent']}/send")
    # Partly received: it has a receipt and can still receive
    api.post(
        f"/api/admin/purchase-orders/{ids['po_sent']}/receive",
        {
            "items": [
                {
                    "purchaseOrderItemId": ids["po_sent_item"],
                    "quantityReceived": 1,
                    "locationId": ids["location"],
                }
            ]
        },
    )
    # Its account payable (S5.7), with a payment to the supplier
    [payable] = api.get(
        "/api/admin/payables", params={"purchaseOrderId": ids["po_sent"]}
    )
    ids["payable"] = payable["id"]
    ids["supplier_payment"] = api.post(
        "/api/admin/supplier-payments",
        {"supplierId": ids["supplier"], "amount": "1.00", "paymentMethod": "TRANSFER"},
    )["id"]
    # A received order with a draft supplier return of one of its three units
    ids["po_received"], ids["po_received_item"] = _order(api, ids)
    api.post(f"/api/admin/purchase-orders/{ids['po_received']}/send")
    api.post(
        f"/api/admin/purchase-orders/{ids['po_received']}/receive",
        {
            "items": [
                {
                    "purchaseOrderItemId": ids["po_received_item"],
                    "quantityReceived": 3,
                    "locationId": ids["location"],
                }
            ]
        },
    )
    ids["supplier_return"] = api.post(
        "/api/admin/supplier-returns",
        {"purchaseOrderId": ids["po_received"], "notes": f"{m} golpeados"},
    )["id"]
    ids["supplier_return_item"] = api.post(
        f"/api/admin/supplier-returns/{ids['supplier_return']}/items",
        {
            "purchaseOrderItemId": ids["po_received_item"],
            "quantity": 1,
            "locationId": ids["location"],
        },
    )["id"]

    ids["adjustment"] = api.post(
        "/api/admin/adjustments",
        {"warehouseId": ids["warehouse"], "reason": "physical_count"},
    )["id"]
    ids["adjustment_item"] = api.post(
        f"/api/admin/adjustments/{ids['adjustment']}/items",
        {
            "productId": ids["product"],
            "locationId": ids["location"],
            "actualQuantity": 49,
        },
    )["id"]
    ids["transfer"] = api.post(
        "/api/admin/transfers",
        {
            "sourceLocationId": ids["location"],
            "destinationLocationId": ids["location2"],
        },
    )["id"]
    ids["transfer_item"] = api.post(
        f"/api/admin/transfers/{ids['transfer']}/items",
        {"productId": ids["product"], "quantity": 1},
    )["id"]

    ids["user"] = api.post(
        "/api/admin/users",
        {
            "username": f"{m.lower()}-viewer",
            "email": f"{m.lower()}-viewer@test.local",
            "password": "Granos-de-Cafe-2026",
            "fullName": f"{m} Viewer",
            "role": 4,
        },
    )["id"]

    # An integration client (S6.2) limited to the branch
    integration = api.post(
        "/api/admin/integrations",
        {
            "name": f"{m} Tienda web",
            "scopes": ["stock:read", "sales:write"],
            "branchIds": [ids["branch"]],
        },
    )
    ids["integration"] = integration["id"]
    ids["integration_secret"] = integration["secrets"][0]["id"]

    # Quotes (S5.4): a draft of the customer in the branch with the product
    ids["quote"] = api.post(
        "/api/admin/quotes",
        {
            "branchId": ids["branch"],
            "customerId": ids["customer"],
            "validUntil": (date.today() + timedelta(days=30)).isoformat(),
            "notes": f"{m} obra",
        },
    )["id"]
    quote = api.post(
        f"/api/admin/quotes/{ids['quote']}/items",
        {"productId": ids["product"], "quantity": 1},
    )
    ids["quote_item"] = quote["items"][0]["id"]

    # The POS runs at the first terminal
    api = Api(
        api.client,
        {
            **api.headers,
            "X-Branch-Id": str(ids["branch"]),
            "X-Terminal-Id": str(ids["terminal"]),
        },
    )
    ids["shift"] = api.post("/api/pos/shifts/open", {"openingBalance": "100.00"})["id"]
    ids["cash_movement"] = api.post(
        f"/api/pos/shifts/{ids['shift']}/cash-movements",
        {"type": "IN", "amount": "10.00", "reason": f"{m} fondo"},
    )["id"]
    ids["pos_draft"] = api.post("/api/pos/sales", {"customerId": ids["customer"]})["id"]
    api.post(
        f"/api/pos/sales/{ids['pos_draft']}/items",
        {"productId": ids["product"], "quantity": 1, "unitPrice": "10.00"},
    )
    [item] = api.get(f"/api/pos/sales/{ids['pos_draft']}/items")
    ids["pos_draft_item"] = item["id"]
    # 2 x 10.00 + VAT 15 %
    ids["sale"] = api.post(
        "/api/pos/sales/quick",
        {
            "customerId": ids["customer"],
            "items": [{"productId": ids["product"], "quantity": 2}],
            "payments": [{"amount": "23.00", "paymentMethod": "CASH"}],
        },
    )["id"]
    [item] = api.get(f"/api/pos/sales/{ids['sale']}/items")
    ids["sale_item"] = item["id"]
    ids["refund"] = api.post(
        "/api/pos/refunds",
        {
            "originalSaleId": ids["sale"],
            "items": [{"saleItemId": ids["sale_item"], "quantity": 1}],
            "reason": f"{m} devolución",
        },
    )["id"]
    # A sale on credit (S5.5), its receivable and a payment on account of it
    api.post(
        "/api/pos/sales/quick",
        {
            "customerId": ids["credit_customer"],
            "items": [{"productId": ids["product"], "quantity": 2}],
            "payments": [
                {"amount": "3.00", "paymentMethod": "CASH"},
                {"amount": "20.00", "paymentMethod": "CREDIT"},
            ],
        },
    )
    [receivable] = api.get(
        "/api/admin/receivables", params={"customerId": ids["credit_customer"]}
    )
    ids["receivable"] = receivable["id"]
    ids["customer_payment"] = api.post(
        "/api/pos/customer-payments",
        {
            "customerId": ids["credit_customer"],
            "amount": "5.00",
            "paymentMethod": "CASH",
        },
    )["id"]
    # An integration client with every scope (S6.3) and a sale it made through
    # the public API, before the reconciliation looks at the confirmed sales
    ids["api_headers"], ids["api_sale"] = _public_api(api, ids)
    # A webhook endpoint of that client (S6.4) with a test delivery
    ids["webhook_endpoint"], ids["webhook_delivery"] = _webhook(
        api, ids, ids["api_headers"]
    )
    # A reconciliation discrepancy of the confirmed sale: with the threshold in
    # the future, every confirmed sale without an invoice result is overdue
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "INVOICE_RECONCILIATION_PENDING_MINUTES", -60)
        reconcile()
    [discrepancy] = api.get(
        "/api/admin/invoice-discrepancies", params={"saleId": ids["sale"]}
    )
    ids["invoice_discrepancy"] = discrepancy["id"]
    ids["credit_note"] = _credit_note(api, ids, tenant_id)
    ids["import"] = _import(api, ids)
    ids["data_export"] = _data_export(api)
    return ids


def _data_export(api: Api) -> int:
    """A ready export of the tenant's data (S8.7), written by the worker"""
    created = api.post("/api/admin/data-exports")
    assert run_exports(wait=True) == 1
    return created["id"]


def _public_api(api: Api, ids: Ids) -> tuple[dict[str, str], int]:
    headers = integration_headers(api, api.client, name=f"{ids['marker']} API")
    # 1 × 10.00 + VAT 15 %
    sale = api.client.post(
        "/api/v1/sales",
        headers=with_key(headers) | {"X-Branch-Id": str(ids["branch"])},
        json={
            "emissionPointId": ids["emission_point"],
            "locationId": ids["location"],
            "externalReference": f"{ids['marker']}-WEB-1",
            "items": [{"productId": ids["product"], "quantity": "1"}],
            "payments": [{"method": "TRANSFER", "amount": "11.50"}],
        },
    )
    assert sale.status_code == 201, sale.text
    return headers, sale.json()["data"]["id"]


def webhook_url(ids: Ids) -> str:
    """A public address, so the URL needs no DNS"""
    return f"https://93.184.215.14/{ids['marker']}/hooks"


def _webhook(api: Api, ids: Ids, headers: dict[str, str]) -> tuple[int, int]:
    created = api.client.post(
        "/api/v1/webhook-endpoints",
        headers=with_key(headers),
        json={"url": webhook_url(ids), "eventTypes": ["sale.confirmed"]},
    )
    assert created.status_code == 201, created.text
    endpoint_id = created.json()["data"]["id"]
    delivery = api.client.post(
        f"/api/v1/webhook-endpoints/{endpoint_id}/test", headers=with_key(headers)
    )
    assert delivery.status_code == 201, delivery.text
    return endpoint_id, delivery.json()["data"]["id"]


def _import(api: Api, ids: Ids) -> int:
    """A validated import of products (S5.8), with an invalid row"""
    m = ids["marker"]
    content = (
        "sku,nombre,unidad,precio_venta\n"
        f"{m}-IMP-1,{m} Pala,{m}-u,9.50\n"
        f"{m}-IMP-1,{m} Pala,{m}-u,x\n"
    )
    return api.post(
        "/api/admin/imports",
        files={"file": (f"{m}-productos.csv", content.encode(), "text/csv")},
        data={"kind": "PRODUCTS", "mode": "SKIP"},
    )["id"]


def _credit_note(api: Api, ids: Ids, tenant_id: UUID) -> int:
    """The credit note of a refund of another sale, which the SRI invoiced"""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "KAFKA_ENABLED", True)
        sale = api.post(
            "/api/pos/sales/quick",
            {
                "customerId": ids["customer"],
                "items": [{"productId": ids["product"], "quantity": 1}],
                "payments": [{"amount": "11.50", "paymentMethod": "CASH"}],
            },
        )
        with tenant_scope(TenantContext(tenant_id, TenantSource.MESSAGE)):
            handle_invoice_message(
                {
                    "schema_version": 1,
                    "type": "InvoiceAuthorized",
                    "invoiceId": f"{ids['marker']}-invoice",
                    "saleId": str(sale["id"]),
                    "status": "authorized",
                    "occurredAt": "2026-10-08T15:00:00.000Z",
                }
            )
        [item] = api.get(f"/api/pos/sales/{sale['id']}/items")
        refund = api.post(
            "/api/pos/refunds",
            {
                "originalSaleId": sale["id"],
                "items": [{"saleItemId": item["id"], "quantity": 1}],
                "reason": f"{ids['marker']} nota de crédito",
            },
        )
        processed = api.post(
            f"/api/pos/refunds/{refund['id']}/process",
            {"payments": [{"amount": "11.50", "paymentMethod": "CASH"}]},
        )
    return processed["creditNote"]["id"]


def _order(api: Api, ids: Ids) -> tuple[int, int]:
    order = api.post("/api/admin/purchase-orders", {"supplierId": ids["supplier"]})
    item = api.post(
        "/api/admin/purchase-order-items",
        {
            "purchaseOrderId": order["id"],
            "productId": ids["product"],
            "quantityOrdered": 3,
            "unitCost": "5.00",
        },
    )
    return order["id"], item["id"]
