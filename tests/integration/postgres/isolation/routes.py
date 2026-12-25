"""Every route of `main.app` and how the isolation suite calls it.

A route is checked by what it takes:

- `path`: the dataset keys its path ids come from. Called by tenant A with B's
  ids, it must answer exactly as with ids that don't exist (`MISSING`); a GET
  must also answer B with its own data.
- `refs`: keys of the path, body, query or headers that point to another row.
  Each one,
  swapped for B's, must look missing too, and the call with A's own row must
  succeed (or, for a GET, answer something else), so the swap is what fails.
- A GET without path ids is a listing: after B exists it answers A exactly as
  before. One that can't run without its query (`needs_query`, a search) is
  checked through its refs only.
- A POST without path ids or refs creates a row of A that B can't see
  (`created`: the GET B would read it with).
- `exempt`: why the suite doesn't call it.

A new route without an entry fails `test_every_route_is_covered`. An id the
route takes (in its body or query) that its entry can't send in a call of its
own that succeeds (a filter that narrows a listing to nothing, a draft quote
that can't be charged yet) is tried in `PROBES`: alone, with another tenant's
value, it must answer exactly as with a missing one. An id field that neither
tries fails `tests/integration/test_isolation_id_fields.py` (S9.3).
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from tests.integration.postgres.isolation.dataset import (
    Ids,
    customer_tax_id,
    supplier_tax_id,
    webhook_url,
)

Body = Callable[[Ids], dict[str, Any]]


@dataclass(frozen=True)
class Route:
    path: tuple[str, ...] = ()
    body: Body | None = None
    # A multipart body instead: its files and its form fields
    files: Body | None = None
    form: Body | None = None
    query: Body | None = None
    headers: Body | None = None
    refs: tuple[str, ...] = ()
    needs_query: bool = False
    created: str | None = None
    exempt: str | None = None


def _import_file(ids: Ids) -> tuple[str, bytes, str]:
    """A file of prices of the tenant: its list, its product"""
    m = ids["marker"]
    content = f"lista,sku,precio\n{m} Mayorista,{ids['sku']},9.10\n"
    return (f"{m}-precios.csv", content.encode(), "text/csv")


def _name(suffix: str) -> Body:
    return lambda ids: {"name": f"{ids['marker']} {suffix}"}


def _product(sku: str) -> Body:
    # The dataset's prices and thresholds: a PUT replaces every field, and the
    # alerts and reports read them
    return lambda ids: {
        "name": f"{ids['marker']} Producto",
        "sku": f"{ids['marker']}-{sku}",
        "categoryId": ids["category"],
        "unitOfMeasureId": ids["uom"],
        "purchasePrice": "6.00",
        "salePrice": "10.00",
        "minStock": 100,
        "reorderPoint": 100,
    }


def _public_product(ids: Ids) -> dict:
    # The dataset's product through the public API: its cost and thresholds
    # aren't in it and stay as they are
    return {
        "sku": ids["sku"],
        "name": f"{ids['marker']} Martillo",
        "categoryId": ids["category"],
        "unitOfMeasureId": ids["uom"],
        "salePrice": "10.00",
        "barcode": f"{ids['seed']}786100000001",
    }


def _presentation(ids: Ids) -> dict:
    # The dataset's box: a PUT replaces every field
    return {
        "name": f"{ids['marker']} Caja x10",
        "factor": 10,
        "barcode": ids["presentation_barcode"],
        "salePrice": "95.00",
    }


def _webhook_endpoint(ids: Ids) -> dict:
    # The dataset's endpoint: a PUT replaces every field
    return {"url": webhook_url(ids), "eventTypes": ["sale.confirmed"]}


def _location(code: str) -> Body:
    return lambda ids: {
        "warehouseId": ids["warehouse"],
        "name": f"{ids['marker']} Ubicación",
        "code": f"{ids['marker']}-{code}",
    }


def _receive(ids: Ids) -> dict:
    return {
        "items": [
            {
                "purchaseOrderItemId": ids["po_sent_item"],
                "quantityReceived": 1,
                "locationId": ids["location"],
            }
        ]
    }


def _warehouse(ids: Ids) -> dict:
    return {"warehouseId": ids["warehouse"]}


def _branch(ids: Ids) -> dict:
    return {"branchId": ids["branch"]}


def _terminal(code: str) -> Body:
    return lambda ids: {
        "emissionPointId": ids["emission_point"],
        "defaultLocationId": ids["location"],
        "code": f"{ids['marker']}-{code}",
        "name": f"{ids['marker']} Caja",
    }


def _payment(amount: str) -> Body:
    return lambda ids: {"amount": amount, "paymentMethod": "CASH"}


def _at_terminal(terminal: str = "terminal") -> Body:
    """The POS headers of an operation that starts at a terminal"""
    return lambda ids: {
        "X-Branch-Id": str(ids["branch"]),
        "X-Terminal-Id": str(ids[terminal]),
    }


def _in_branch(ids: Ids) -> dict:
    """The POS header of an operation on a sale, shift or refund of the branch"""
    return {"X-Branch-Id": str(ids["branch"])}


def _in_a_month(ids: Ids | None = None) -> str:
    return (date.today() + timedelta(days=30)).isoformat()


def _placement(ids: Ids) -> dict:
    """The branch and terminal filters of the POS histories and reports"""
    return {"branchId": ids["branch"], "terminalId": ids["terminal"]}


ADMIN = "/api/admin"
POS = "/api/pos"
V1 = "/api/v1"

ROUTES: dict[str, Route] = {
    # Organization
    f"POST {ADMIN}/branches": Route(
        body=lambda ids: {"establishmentCode": "009", "name": f"{ids['marker']} Sur"},
        created=f"{ADMIN}/branches/{{}}",
    ),
    f"GET {ADMIN}/branches": Route(),
    f"GET {ADMIN}/branches/{{id}}": Route(path=("branch",)),
    f"PUT {ADMIN}/branches/{{id}}": Route(
        path=("branch",),
        # The dataset's branch as it is: only the list's reference is tried
        body=lambda ids: {
            "establishmentCode": "001",
            "name": f"{ids['marker']} Matriz",
            "priceListId": ids["branch_price_list"],
        },
        refs=("branch_price_list",),
    ),
    f"DELETE {ADMIN}/branches/{{id}}": Route(path=("branch",)),
    f"POST {ADMIN}/emission-points": Route(
        body=lambda ids: {"branchId": ids["branch"], "code": "002"}, refs=("branch",)
    ),
    f"GET {ADMIN}/emission-points": Route(query=_branch, refs=("branch",)),
    f"GET {ADMIN}/emission-points/{{id}}": Route(path=("emission_point",)),
    f"PUT {ADMIN}/emission-points/{{id}}": Route(
        path=("emission_point",), body=lambda ids: {"code": "001"}
    ),
    f"DELETE {ADMIN}/emission-points/{{id}}": Route(path=("emission_point",)),
    f"POST {ADMIN}/pos-terminals": Route(
        body=lambda ids: {"branchId": ids["branch"], **_terminal("CAJA-NEW")(ids)},
        refs=("branch", "emission_point", "location"),
    ),
    f"GET {ADMIN}/pos-terminals": Route(query=_branch, refs=("branch",)),
    f"GET {ADMIN}/pos-terminals/{{id}}": Route(path=("terminal",)),
    f"PUT {ADMIN}/pos-terminals/{{id}}": Route(
        path=("terminal",),
        body=_terminal("CAJA-01"),
        refs=("emission_point", "location"),
    ),
    f"DELETE {ADMIN}/pos-terminals/{{id}}": Route(path=("terminal",)),
    f"GET {POS}/terminals": Route(
        headers=lambda ids: {"X-Branch-Id": str(ids["branch"])}, refs=("branch",)
    ),
    # Catalog
    f"POST {ADMIN}/categories": Route(
        body=_name("Nueva"), created=f"{ADMIN}/categories/{{}}"
    ),
    f"GET {ADMIN}/categories": Route(),
    f"GET {ADMIN}/categories/{{id}}": Route(path=("category",)),
    f"PUT {ADMIN}/categories/{{id}}": Route(path=("category",), body=_name("Editada")),
    f"DELETE {ADMIN}/categories/{{id}}": Route(path=("category",)),
    f"POST {ADMIN}/units-of-measure": Route(
        body=lambda ids: {"name": "Caja", "symbol": f"{ids['marker']}-cj"},
        created=f"{ADMIN}/units-of-measure/{{}}",
    ),
    f"GET {ADMIN}/units-of-measure": Route(),
    f"GET {ADMIN}/units-of-measure/{{id}}": Route(path=("uom",)),
    f"PUT {ADMIN}/units-of-measure/{{id}}": Route(
        path=("uom",), body=lambda ids: {"name": "Unidad", "symbol": "u2"}
    ),
    f"DELETE {ADMIN}/units-of-measure/{{id}}": Route(path=("uom",)),
    f"POST {ADMIN}/products": Route(body=_product("SKU-NEW"), refs=("category", "uom")),
    f"GET {ADMIN}/products": Route(
        query=lambda ids: {"categoryId": ids["category"]}, refs=("category",)
    ),
    f"GET {ADMIN}/products/{{id}}": Route(path=("product",)),
    f"PUT {ADMIN}/products/{{id}}": Route(
        path=("product",), body=_product("SKU-1"), refs=("category", "uom")
    ),
    f"DELETE {ADMIN}/products/{{id}}": Route(path=("product",)),
    f"GET {ADMIN}/products/{{id}}/presentations": Route(path=("product",)),
    f"POST {ADMIN}/products/{{id}}/presentations": Route(
        path=("product",),
        body=lambda ids: {"name": f"{ids['marker']} Paquete", "factor": 5},
    ),
    f"PUT {ADMIN}/products/{{id}}/presentations/{{presentation_id}}": Route(
        path=("product", "presentation"), body=_presentation
    ),
    f"DELETE {ADMIN}/products/{{id}}/presentations/{{presentation_id}}": Route(
        path=("product", "presentation")
    ),
    # Price lists (S5.3)
    f"GET {ADMIN}/price-lists": Route(),
    f"POST {ADMIN}/price-lists": Route(
        body=_name("Lista nueva"), created=f"{ADMIN}/price-lists/{{}}"
    ),
    f"GET {ADMIN}/price-lists/{{id}}": Route(path=("price_list",)),
    f"PUT {ADMIN}/price-lists/{{id}}": Route(
        path=("price_list",), body=_name("Mayorista")
    ),
    f"DELETE {ADMIN}/price-lists/{{id}}": Route(path=("price_list",)),
    f"GET {ADMIN}/price-lists/{{id}}/items": Route(path=("price_list",)),
    f"POST {ADMIN}/price-lists/{{id}}/items": Route(
        path=("price_list",),
        # A tier of the box the dataset doesn't have
        body=lambda ids: {
            "productId": ids["product"],
            "presentationId": ids["presentation"],
            "minQuantity": 5,
            "price": "85.00",
        },
        refs=("product", "presentation"),
    ),
    f"PUT {ADMIN}/price-lists/{{id}}/items/{{item_id}}": Route(
        path=("price_list", "price_list_item"),
        body=lambda ids: {"price": "9.00", "minQuantity": 0},
    ),
    f"DELETE {ADMIN}/price-lists/{{id}}/items/{{item_id}}": Route(
        path=("price_list", "price_list_item")
    ),
    # Inventory
    f"POST {ADMIN}/warehouses": Route(
        body=lambda ids: {
            "branchId": ids["branch"],
            "name": "Bodega",
            "code": f"{ids['marker']}-WH-NEW",
        },
        refs=("branch",),
    ),
    f"GET {ADMIN}/warehouses": Route(query=_branch, refs=("branch",)),
    f"GET {ADMIN}/warehouses/{{id}}": Route(path=("warehouse",)),
    f"PUT {ADMIN}/warehouses/{{id}}": Route(
        path=("warehouse",),
        body=lambda ids: {"name": "Bodega", "code": f"{ids['marker']}-WH1"},
    ),
    f"DELETE {ADMIN}/warehouses/{{id}}": Route(path=("warehouse",)),
    f"POST {ADMIN}/locations": Route(body=_location("NEW"), refs=("warehouse",)),
    f"GET {ADMIN}/locations": Route(query=_warehouse, refs=("warehouse",)),
    f"GET {ADMIN}/locations/{{id}}": Route(path=("location",)),
    f"PUT {ADMIN}/locations/{{id}}": Route(
        path=("location",), body=_location("A1"), refs=("warehouse",)
    ),
    f"DELETE {ADMIN}/locations/{{id}}": Route(path=("location",)),
    f"GET {ADMIN}/stock": Route(
        query=lambda ids: {"productId": ids["product"], "locationId": ids["location"]},
        refs=("product", "location"),
    ),
    f"POST {ADMIN}/movements": Route(
        body=lambda ids: {
            "productId": ids["product"],
            "quantity": 1,
            "type": "IN",
            "locationId": ids["location"],
        },
        refs=("product", "location"),
    ),
    f"GET {ADMIN}/movements": Route(
        query=lambda ids: {"productId": ids["product"]}, refs=("product",)
    ),
    f"POST {ADMIN}/lots": Route(
        body=lambda ids: {
            "productId": ids["product"],
            "lotNumber": f"{ids['marker']}-LOT-NEW",
            "initialQuantity": 1,
        },
        refs=("product",),
    ),
    f"GET {ADMIN}/lots": Route(
        query=lambda ids: {"productId": ids["product"]}, refs=("product",)
    ),
    f"GET {ADMIN}/lots/{{id}}": Route(path=("lot",)),
    f"PUT {ADMIN}/lots/{{id}}": Route(path=("lot",), body=lambda ids: {"notes": "x"}),
    f"POST {ADMIN}/serials": Route(
        body=lambda ids: {
            "productId": ids["product"],
            "serialNumber": f"{ids['marker']}-SN-NEW",
            "lotId": ids["lot"],
            "locationId": ids["location"],
        },
        refs=("product", "lot", "location"),
    ),
    f"GET {ADMIN}/serials": Route(
        query=lambda ids: {"productId": ids["product"]}, refs=("product",)
    ),
    f"GET {ADMIN}/serials/{{id}}": Route(path=("serial",)),
    f"PUT {ADMIN}/serials/{{id}}/status": Route(
        path=("serial",), body=lambda ids: {"status": "reserved"}
    ),
    f"GET {ADMIN}/adjustments": Route(query=_warehouse, refs=("warehouse",)),
    f"POST {ADMIN}/adjustments": Route(
        body=lambda ids: {"warehouseId": ids["warehouse"], "reason": "correction"},
        refs=("warehouse",),
    ),
    f"GET {ADMIN}/adjustments/{{id}}": Route(path=("adjustment",)),
    f"PUT {ADMIN}/adjustments/{{id}}": Route(
        path=("adjustment",), body=lambda ids: {"notes": "x"}
    ),
    f"DELETE {ADMIN}/adjustments/{{id}}": Route(path=("adjustment",)),
    f"POST {ADMIN}/adjustments/{{id}}/confirm": Route(path=("adjustment",)),
    f"POST {ADMIN}/adjustments/{{id}}/cancel": Route(path=("adjustment",)),
    f"POST {ADMIN}/adjustments/{{id}}/items": Route(
        path=("adjustment",),
        body=lambda ids: {
            "productId": ids["product"],
            "locationId": ids["location2"],
            "actualQuantity": 1,
            "lotId": ids["lot"],
        },
        refs=("product", "location2", "lot"),
    ),
    f"GET {ADMIN}/adjustments/{{id}}/items": Route(path=("adjustment",)),
    f"PUT {ADMIN}/adjustment-items/{{id}}": Route(
        path=("adjustment_item",), body=lambda ids: {"actualQuantity": 48}
    ),
    f"DELETE {ADMIN}/adjustment-items/{{id}}": Route(path=("adjustment_item",)),
    f"GET {ADMIN}/transfers": Route(
        query=lambda ids: {"sourceLocationId": ids["location"]}, refs=("location",)
    ),
    f"POST {ADMIN}/transfers": Route(
        body=lambda ids: {
            "sourceLocationId": ids["location"],
            "destinationLocationId": ids["location2"],
        },
        refs=("location", "location2"),
    ),
    f"GET {ADMIN}/transfers/{{id}}": Route(path=("transfer",)),
    f"PUT {ADMIN}/transfers/{{id}}": Route(
        path=("transfer",), body=lambda ids: {"notes": "x"}
    ),
    f"DELETE {ADMIN}/transfers/{{id}}": Route(path=("transfer",)),
    f"POST {ADMIN}/transfers/{{id}}/confirm": Route(path=("transfer",)),
    f"POST {ADMIN}/transfers/{{id}}/receive": Route(path=("transfer",)),
    f"POST {ADMIN}/transfers/{{id}}/cancel": Route(path=("transfer",)),
    f"POST {ADMIN}/transfers/{{id}}/items": Route(
        path=("transfer",),
        body=lambda ids: {
            "productId": ids["product"],
            "quantity": 1,
            "lotId": ids["lot"],
        },
        refs=("product", "lot"),
    ),
    f"GET {ADMIN}/transfers/{{id}}/items": Route(path=("transfer",)),
    f"PUT {ADMIN}/transfer-items/{{id}}": Route(
        path=("transfer_item",), body=lambda ids: {"quantity": 2}
    ),
    f"DELETE {ADMIN}/transfer-items/{{id}}": Route(path=("transfer_item",)),
    f"GET {ADMIN}/alerts/low-stock": Route(query=_warehouse, refs=("warehouse",)),
    f"GET {ADMIN}/alerts/out-of-stock": Route(query=_warehouse, refs=("warehouse",)),
    f"GET {ADMIN}/alerts/reorder-point": Route(query=_warehouse, refs=("warehouse",)),
    f"GET {ADMIN}/alerts/expiring-lots": Route(),
    # Customers
    f"POST {ADMIN}/customers": Route(
        body=lambda ids: {
            "name": f"{ids['marker']} Cliente nuevo",
            "taxId": customer_tax_id(ids["seed"] + 10),
            "taxType": 2,
        },
        created=f"{ADMIN}/customers/{{}}",
    ),
    f"GET {ADMIN}/customers": Route(),
    f"GET {ADMIN}/customers/search/by-tax-id": Route(
        query=lambda ids: {"taxId": ids["tax_id"]}, refs=("tax_id",), needs_query=True
    ),
    f"GET {ADMIN}/customers/{{id}}": Route(path=("customer",)),
    f"PUT {ADMIN}/customers/{{id}}": Route(
        path=("customer",),
        body=lambda ids: {"name": "Cliente", "taxId": ids["tax_id"], "taxType": 2},
    ),
    f"DELETE {ADMIN}/customers/{{id}}": Route(path=("customer",)),
    f"PUT {ADMIN}/customers/{{id}}/price-list": Route(
        # The list the builder already has: only the reference is tried
        path=("wholesale_customer",),
        body=lambda ids: {"priceListId": ids["price_list"]},
        refs=("price_list",),
    ),
    f"POST {ADMIN}/customers/{{id}}/activate": Route(path=("customer",)),
    f"POST {ADMIN}/customers/{{id}}/deactivate": Route(path=("customer",)),
    f"POST {ADMIN}/customers/{{customer_id}}/contacts": Route(
        path=("customer",), body=_name("Contacto")
    ),
    f"GET {ADMIN}/customers/{{customer_id}}/contacts": Route(path=("customer",)),
    f"GET {ADMIN}/customer-contacts/{{id}}": Route(path=("customer_contact",)),
    f"PUT {ADMIN}/customer-contacts/{{id}}": Route(
        path=("customer_contact",), body=_name("Contacto")
    ),
    f"DELETE {ADMIN}/customer-contacts/{{id}}": Route(path=("customer_contact",)),
    # Suppliers
    f"POST {ADMIN}/suppliers": Route(
        body=lambda ids: {
            "name": f"{ids['marker']} Proveedor nuevo",
            "taxId": supplier_tax_id(ids["seed"] + 20),
            "taxType": 1,
        },
        created=f"{ADMIN}/suppliers/{{}}",
    ),
    f"GET {ADMIN}/suppliers": Route(),
    f"GET {ADMIN}/suppliers/{{id}}": Route(path=("supplier",)),
    f"PUT {ADMIN}/suppliers/{{id}}": Route(
        path=("supplier",),
        body=lambda ids: {
            "name": "Proveedor",
            "taxId": supplier_tax_id(ids["seed"]),
            "taxType": 1,
        },
    ),
    f"DELETE {ADMIN}/suppliers/{{id}}": Route(path=("supplier",)),
    f"POST {ADMIN}/suppliers/{{id}}/activate": Route(path=("supplier",)),
    f"POST {ADMIN}/suppliers/{{id}}/deactivate": Route(path=("supplier",)),
    f"POST {ADMIN}/suppliers/{{supplier_id}}/contacts": Route(
        path=("supplier",), body=_name("Vendedor")
    ),
    f"GET {ADMIN}/suppliers/{{supplier_id}}/contacts": Route(path=("supplier",)),
    # Another product: the supplier already lists the first one
    f"POST {ADMIN}/suppliers/{{supplier_id}}/products": Route(
        path=("supplier",),
        body=lambda ids: {"productId": ids["product_out"], "purchasePrice": "1.00"},
        refs=("product_out",),
    ),
    f"GET {ADMIN}/suppliers/{{supplier_id}}/products": Route(path=("supplier",)),
    f"GET {ADMIN}/supplier-contacts/{{id}}": Route(path=("supplier_contact",)),
    f"PUT {ADMIN}/supplier-contacts/{{id}}": Route(
        path=("supplier_contact",), body=_name("Vendedor")
    ),
    f"DELETE {ADMIN}/supplier-contacts/{{id}}": Route(path=("supplier_contact",)),
    f"GET {ADMIN}/supplier-products/{{id}}": Route(path=("supplier_product",)),
    f"PUT {ADMIN}/supplier-products/{{id}}": Route(
        path=("supplier_product",),
        body=lambda ids: {"productId": ids["product"], "purchasePrice": "4.00"},
        refs=("product",),
    ),
    f"DELETE {ADMIN}/supplier-products/{{id}}": Route(path=("supplier_product",)),
    f"GET {ADMIN}/supplier-products/by-product/{{product_id}}": Route(
        path=("product",)
    ),
    # Purchasing
    f"POST {ADMIN}/purchase-orders": Route(
        body=lambda ids: {"supplierId": ids["supplier"]}, refs=("supplier",)
    ),
    f"GET {ADMIN}/purchase-orders": Route(
        query=lambda ids: {"supplierId": ids["supplier"]}, refs=("supplier",)
    ),
    f"GET {ADMIN}/purchase-orders/{{id}}": Route(path=("po_draft",)),
    f"PUT {ADMIN}/purchase-orders/{{id}}": Route(
        path=("po_draft",),
        body=lambda ids: {"supplierId": ids["supplier"]},
        refs=("supplier",),
    ),
    f"DELETE {ADMIN}/purchase-orders/{{id}}": Route(path=("po_draft",)),
    f"POST {ADMIN}/purchase-orders/{{id}}/send": Route(path=("po_draft",)),
    f"POST {ADMIN}/purchase-orders/{{id}}/cancel": Route(path=("po_draft",)),
    f"POST {ADMIN}/purchase-orders/{{id}}/receive": Route(
        path=("po_sent",), body=_receive, refs=("po_sent_item", "location")
    ),
    f"GET {ADMIN}/purchase-orders/{{id}}/items": Route(path=("po_sent",)),
    f"GET {ADMIN}/purchase-orders/{{id}}/receipts": Route(path=("po_sent",)),
    f"POST {ADMIN}/purchase-order-items": Route(
        body=lambda ids: {
            "purchaseOrderId": ids["po_draft"],
            "productId": ids["product_out"],
            "quantityOrdered": 1,
            "unitCost": "1.00",
        },
        refs=("po_draft", "product_out"),
    ),
    f"PUT {ADMIN}/purchase-order-items/{{id}}": Route(
        path=("po_draft_item",),
        body=lambda ids: {"quantityOrdered": 4, "unitCost": "5.00"},
    ),
    f"DELETE {ADMIN}/purchase-order-items/{{id}}": Route(path=("po_draft_item",)),
    # Supplier returns (S5.7): a line of B's order or a B location look missing
    f"POST {ADMIN}/supplier-returns": Route(
        body=lambda ids: {"purchaseOrderId": ids["po_received"]},
        refs=("po_received",),
    ),
    f"GET {ADMIN}/supplier-returns": Route(
        query=lambda ids: {"supplierId": ids["supplier"]}, refs=("supplier",)
    ),
    f"GET {ADMIN}/supplier-returns/{{id}}": Route(path=("supplier_return",)),
    f"PUT {ADMIN}/supplier-returns/{{id}}": Route(
        path=("supplier_return",), body=lambda ids: {"notes": f"{ids['marker']} otra"}
    ),
    f"DELETE {ADMIN}/supplier-returns/{{id}}": Route(path=("supplier_return",)),
    f"POST {ADMIN}/supplier-returns/{{id}}/confirm": Route(
        path=("supplier_return",), body=lambda ids: {}
    ),
    f"GET {ADMIN}/supplier-returns/{{id}}/items": Route(path=("supplier_return",)),
    f"POST {ADMIN}/supplier-returns/{{id}}/items": Route(
        path=("supplier_return",),
        body=lambda ids: {
            "purchaseOrderItemId": ids["po_received_item"],
            "quantity": 1,
            "locationId": ids["location"],
        },
        refs=("po_received_item", "location"),
    ),
    f"PUT {ADMIN}/supplier-return-items/{{id}}": Route(
        path=("supplier_return_item",),
        body=lambda ids: {"quantity": 1, "locationId": ids["location"]},
        refs=("location",),
    ),
    f"DELETE {ADMIN}/supplier-return-items/{{id}}": Route(
        path=("supplier_return_item",)
    ),
    # Accounts payable (S5.7)
    f"GET {ADMIN}/payables": Route(
        query=lambda ids: {"supplierId": ids["supplier"]}, refs=("supplier",)
    ),
    f"GET {ADMIN}/payables/{{id}}": Route(path=("payable",)),
    f"GET {ADMIN}/supplier-accounts/{{supplier_id}}": Route(path=("supplier",)),
    # Paid by hand: B's supplier or payable look missing
    f"POST {ADMIN}/supplier-payments": Route(
        body=lambda ids: {
            "supplierId": ids["supplier"],
            "amount": "1.00",
            "paymentMethod": "TRANSFER",
            "applications": [{"payableId": ids["payable"], "amount": "1.00"}],
        },
        refs=("supplier", "payable"),
    ),
    f"GET {ADMIN}/supplier-payments": Route(
        query=lambda ids: {"supplierId": ids["supplier"]}, refs=("supplier",)
    ),
    f"GET {ADMIN}/supplier-payments/{{id}}": Route(path=("supplier_payment",)),
    # Sales (admin)
    f"GET {ADMIN}/sales": Route(
        query=lambda ids: {"customerId": ids["customer"], "branchId": ids["branch"]},
        refs=("customer", "branch"),
    ),
    f"GET {ADMIN}/sales/{{sale_id}}": Route(path=("sale",)),
    f"GET {ADMIN}/sales/{{sale_id}}/items": Route(path=("sale",)),
    f"GET {ADMIN}/sales/{{sale_id}}/payments": Route(path=("sale",)),
    f"POST {ADMIN}/sales/{{sale_id}}/request-invoice": Route(path=("sale",)),
    f"GET {ADMIN}/invoice-discrepancies": Route(
        query=lambda ids: {"saleId": ids["sale"], "branchId": ids["branch"]},
        refs=("sale", "branch"),
    ),
    f"POST {ADMIN}/invoice-discrepancies/{{discrepancy_id}}/review": Route(
        path=("invoice_discrepancy",), body=lambda ids: {"note": f"{ids['marker']}"}
    ),
    f"POST {ADMIN}/invoice-discrepancies/{{discrepancy_id}}/credit-note": Route(
        path=("invoice_discrepancy",), body=lambda ids: {"reason": f"{ids['marker']}"}
    ),
    f"POST {ADMIN}/credit-notes/{{credit_note_id}}/request-again": Route(
        path=("credit_note",)
    ),
    # Quotes (S5.4): A's draft stays a draft, only the calls with refs change it
    f"GET {ADMIN}/quotes": Route(
        query=lambda ids: {"customerId": ids["customer"], "branchId": ids["branch"]},
        refs=("customer", "branch"),
    ),
    f"POST {ADMIN}/quotes": Route(
        body=lambda ids: {
            "branchId": ids["branch"],
            "customerId": ids["customer"],
            "validUntil": _in_a_month(),
        },
        refs=("branch", "customer"),
    ),
    f"GET {ADMIN}/quotes/{{id}}": Route(path=("quote",)),
    f"PUT {ADMIN}/quotes/{{id}}": Route(
        path=("quote",),
        body=lambda ids: {"customerId": ids["customer"], "validUntil": _in_a_month()},
        refs=("customer",),
    ),
    f"DELETE {ADMIN}/quotes/{{id}}": Route(path=("quote",)),
    f"GET {ADMIN}/quotes/{{id}}/pdf": Route(path=("quote",)),
    f"POST {ADMIN}/quotes/{{id}}/items": Route(
        path=("quote",),
        body=lambda ids: {
            "productId": ids["product"],
            "presentationId": ids["presentation"],
            "quantity": 1,
        },
        refs=("product", "presentation"),
    ),
    f"PUT {ADMIN}/quotes/{{id}}/items/{{item_id}}": Route(
        path=("quote", "quote_item"), body=lambda ids: {"quantity": 2}
    ),
    f"DELETE {ADMIN}/quotes/{{id}}/items/{{item_id}}": Route(
        path=("quote", "quote_item")
    ),
    f"POST {ADMIN}/quotes/{{id}}/send": Route(path=("quote",)),
    f"POST {ADMIN}/quotes/{{id}}/email": Route(
        path=("quote",), body=lambda ids: {"to": "obra@test.local"}
    ),
    f"POST {ADMIN}/quotes/{{id}}/accept": Route(path=("quote",)),
    f"POST {ADMIN}/quotes/{{id}}/renew": Route(
        path=("quote",), body=lambda ids: {"validUntil": _in_a_month()}
    ),
    # Users: global identities, members per tenant
    f"GET {ADMIN}/users": Route(),
    f"GET {ADMIN}/audit-log": Route(),
    # Its plan, status and usage: what the other tenant has never counts
    f"GET {ADMIN}/subscription": Route(),
    # Bulk import (S5.8)
    f"GET {ADMIN}/imports/templates": Route(),
    f"GET {ADMIN}/imports/templates/{{kind}}": Route(
        exempt="the same template for every tenant"
    ),
    f"POST {ADMIN}/imports": Route(
        files=lambda ids: {"file": _import_file(ids)},
        form=lambda ids: {
            "kind": "PRICES",
            "mode": "UPDATE",
            "priceListId": ids["price_list"],
        },
        refs=("price_list",),
        created=f"{ADMIN}/imports/{{}}",
    ),
    f"GET {ADMIN}/imports/price-lists/{{id}}/sheet": Route(path=("price_list",)),
    f"GET {ADMIN}/imports": Route(),
    f"GET {ADMIN}/imports/{{id}}": Route(path=("import",)),
    f"GET {ADMIN}/imports/{{id}}/rows": Route(path=("import",)),
    f"GET {ADMIN}/imports/{{id}}/errors": Route(path=("import",)),
    f"POST {ADMIN}/imports/{{id}}/confirm": Route(path=("import",)),
    # Export of the company's data (S8.7)
    f"POST {ADMIN}/data-exports": Route(created=f"{ADMIN}/data-exports/{{}}"),
    f"GET {ADMIN}/data-exports": Route(),
    f"GET {ADMIN}/data-exports/{{id}}": Route(path=("data_export",)),
    f"GET {ADMIN}/data-exports/{{id}}/download": Route(path=("data_export",)),
    f"POST {ADMIN}/users": Route(
        body=lambda ids: {
            "username": f"{ids['marker'].lower()}-new",
            "email": f"{ids['marker'].lower()}-new@test.local",
            "password": "Member-Pass-2026!",
            "role": 4,
        },
        created=f"{ADMIN}/users/{{}}",
    ),
    f"GET {ADMIN}/users/{{user_id}}": Route(path=("user",)),
    f"GET {ADMIN}/users/{{user_id}}/branches": Route(path=("user",)),
    f"PUT {ADMIN}/users/{{user_id}}/branches": Route(
        path=("user",),
        body=lambda ids: {"branchIds": [ids["branch"]]},
        refs=("branch",),
    ),
    f"PUT {ADMIN}/users/{{user_id}}/role": Route(
        path=("user",), body=lambda ids: {"role": 3}
    ),
    f"PUT {ADMIN}/users/{{user_id}}/profile": Route(
        path=("user",), body=lambda ids: {"fullName": "Otro nombre"}
    ),
    f"POST {ADMIN}/users/{{user_id}}/activate": Route(path=("user",)),
    f"POST {ADMIN}/users/{{user_id}}/deactivate": Route(path=("user",)),
    f"POST {ADMIN}/users/{{user_id}}/reset-password": Route(
        path=("user",), body=lambda ids: {"newPassword": "Reset-Pass-2026!"}
    ),
    f"POST {ADMIN}/users/{{user_id}}/revoke-sessions": Route(path=("user",)),
    f"POST {ADMIN}/users/{{user_id}}/reset-two-factor": Route(path=("user",)),
    # Integration clients (S6.2)
    f"POST {ADMIN}/integrations": Route(
        body=lambda ids: {"name": f"{ids['marker']} ERP", "scopes": ["sales:read"]},
        created=f"{ADMIN}/integrations/{{}}",
    ),
    f"GET {ADMIN}/integrations": Route(),
    f"GET {ADMIN}/integrations/{{id}}": Route(path=("integration",)),
    f"PUT {ADMIN}/integrations/{{id}}": Route(
        path=("integration",),
        body=lambda ids: {
            "name": f"{ids['marker']} Tienda web",
            "scopes": ["stock:read"],
            "branchIds": [ids["branch"]],
        },
        refs=("branch",),
    ),
    f"POST {ADMIN}/integrations/{{id}}/revoke": Route(path=("integration",)),
    f"POST {ADMIN}/integrations/{{id}}/secrets": Route(
        path=("integration",), body=lambda ids: {}
    ),
    f"POST {ADMIN}/integrations/{{id}}/secrets/{{secret_id}}/revoke": Route(
        path=("integration", "integration_secret")
    ),
    f"GET {ADMIN}/integrations/{{id}}/usage": Route(path=("integration",)),
    # Webhook endpoints (S6.4)
    f"POST {ADMIN}/webhook-endpoints": Route(
        body=lambda ids: {
            "url": webhook_url(ids),
            "eventTypes": ["stock.changed"],
            "integrationClientId": ids["integration"],
        },
        refs=("integration",),
        created=f"{ADMIN}/webhook-endpoints/{{}}",
    ),
    f"GET {ADMIN}/webhook-endpoints": Route(),
    f"GET {ADMIN}/webhook-endpoints/{{id}}": Route(path=("webhook_endpoint",)),
    f"PUT {ADMIN}/webhook-endpoints/{{id}}": Route(
        path=("webhook_endpoint",), body=_webhook_endpoint
    ),
    f"DELETE {ADMIN}/webhook-endpoints/{{id}}": Route(path=("webhook_endpoint",)),
    f"POST {ADMIN}/webhook-endpoints/{{id}}/enable": Route(path=("webhook_endpoint",)),
    f"POST {ADMIN}/webhook-endpoints/{{id}}/disable": Route(path=("webhook_endpoint",)),
    f"GET {ADMIN}/webhook-endpoints/{{id}}/secret": Route(path=("webhook_endpoint",)),
    f"POST {ADMIN}/webhook-endpoints/{{id}}/rotate-secret": Route(
        path=("webhook_endpoint",), body=lambda ids: {}
    ),
    f"POST {ADMIN}/webhook-endpoints/{{id}}/test": Route(path=("webhook_endpoint",)),
    f"GET {ADMIN}/webhook-endpoints/{{id}}/deliveries": Route(
        path=("webhook_endpoint",)
    ),
    f"POST {ADMIN}/webhook-endpoints/{{id}}/deliveries/{{delivery_id}}/retry": Route(
        path=("webhook_endpoint", "webhook_delivery")
    ),
    # Reports
    f"GET {ADMIN}/reports/inventory/valuation": Route(
        query=_warehouse, refs=("warehouse",)
    ),
    f"GET {ADMIN}/reports/inventory/rotation": Route(
        query=_warehouse, refs=("warehouse",)
    ),
    f"GET {ADMIN}/reports/inventory/movements": Route(
        query=lambda ids: {
            "productId": ids["product"],
            "warehouseId": ids["warehouse"],
        },
        refs=("product", "warehouse"),
    ),
    f"GET {ADMIN}/reports/inventory/summary": Route(
        query=_warehouse, refs=("warehouse",)
    ),
    # The other tenant's product or warehouse answers NOT_FOUND (S5.6)
    f"GET {ADMIN}/reports/inventory/kardex": Route(
        query=lambda ids: {
            "productId": ids["product"],
            "warehouseId": ids["warehouse"],
        },
        refs=("product", "warehouse"),
        needs_query=True,
    ),
    f"GET {ADMIN}/dashboard": Route(),
    # Accounts receivable (S5.5)
    f"GET {ADMIN}/receivables": Route(
        query=lambda ids: {"customerId": ids["credit_customer"]},
        refs=("credit_customer",),
    ),
    f"GET {ADMIN}/receivables/aging": Route(),
    f"GET {ADMIN}/receivables/{{id}}": Route(path=("receivable",)),
    f"GET {ADMIN}/customer-accounts/{{customer_id}}": Route(path=("credit_customer",)),
    f"GET {ADMIN}/customer-accounts/{{customer_id}}/statement": Route(
        path=("credit_customer",)
    ),
    # Paid off the receivable by hand: B's customer or receivable look missing
    f"POST {ADMIN}/customer-payments": Route(
        body=lambda ids: {
            "customerId": ids["credit_customer"],
            "amount": "1.00",
            "paymentMethod": "TRANSFER",
            "applications": [{"receivableId": ids["receivable"], "amount": "1.00"}],
        },
        refs=("credit_customer", "receivable"),
    ),
    f"GET {ADMIN}/customer-payments": Route(
        query=lambda ids: {"customerId": ids["credit_customer"]},
        refs=("credit_customer",),
    ),
    f"GET {ADMIN}/customer-payments/{{id}}": Route(path=("customer_payment",)),
    # POS
    f"POST {POS}/sales": Route(
        body=lambda ids: {"customerId": ids["customer"]},
        headers=_at_terminal(),
        refs=("customer", "branch", "terminal"),
    ),
    f"POST {POS}/sales/quick": Route(
        body=lambda ids: {
            "customerId": ids["customer"],
            "items": [{"productId": ids["product"], "quantity": 1}],
            "payments": [{"amount": "11.50", "paymentMethod": "CASH"}],
        },
        headers=_at_terminal(),
        refs=("customer", "product", "branch", "terminal"),
    ),
    f"GET {POS}/sales/parked": Route(
        headers=_at_terminal(), refs=("branch", "terminal")
    ),
    f"GET {POS}/sales/{{sale_id}}": Route(
        path=("pos_draft",), headers=_in_branch, refs=("branch",)
    ),
    f"POST {POS}/sales/{{sale_id}}/items": Route(
        path=("pos_draft",),
        body=lambda ids: {
            "productId": ids["product"],
            "quantity": 1,
            "unitPrice": "10.00",
        },
        headers=_in_branch,
        refs=("product",),
    ),
    f"GET {POS}/sales/{{sale_id}}/items": Route(
        path=("pos_draft",), headers=_in_branch, refs=("branch",)
    ),
    # An item of A's sale vs one of B's
    f"PUT {POS}/sales/{{sale_id}}/items/{{item_id}}": Route(
        path=("pos_draft", "pos_draft_item"),
        body=lambda ids: {"quantity": 2},
        headers=_in_branch,
        refs=("pos_draft_item",),
    ),
    f"DELETE {POS}/sales/{{sale_id}}/items/{{item_id}}": Route(
        path=("pos_draft", "pos_draft_item"), headers=_in_branch
    ),
    f"PUT {POS}/sales/{{sale_id}}/items/{{item_id}}/price": Route(
        path=("pos_draft", "pos_draft_item"),
        body=lambda ids: {"newPrice": "9.00", "reason": "Cliente frecuente"},
        headers=_in_branch,
    ),
    f"POST {POS}/sales/{{sale_id}}/confirm": Route(
        path=("pos_draft",), headers=_in_branch
    ),
    f"POST {POS}/sales/{{sale_id}}/cancel": Route(
        path=("pos_draft",), headers=_in_branch
    ),
    f"POST {POS}/sales/{{sale_id}}/park": Route(
        path=("pos_draft",), headers=_in_branch
    ),
    f"POST {POS}/sales/{{sale_id}}/resume": Route(
        path=("pos_draft",), headers=_in_branch
    ),
    f"POST {POS}/sales/{{sale_id}}/discount": Route(
        path=("pos_draft",),
        body=lambda ids: {"discountType": "AMOUNT", "discountValue": "1.00"},
        headers=_in_branch,
    ),
    f"POST {POS}/sales/{{sale_id}}/payments": Route(
        path=("pos_draft",), body=_payment("1.00"), headers=_in_branch
    ),
    f"GET {POS}/sales/{{sale_id}}/payments": Route(
        path=("sale",), headers=_in_branch, refs=("branch",)
    ),
    f"GET {POS}/sales/{{sale_id}}/receipt": Route(
        path=("sale",), headers=_in_branch, refs=("branch",)
    ),
    # At the terminal without a shift: B's terminal or branch look missing
    f"POST {POS}/shifts/open": Route(
        body=lambda ids: {"openingBalance": "0"},
        headers=_at_terminal("terminal2"),
        refs=("branch", "terminal2"),
    ),
    f"POST {POS}/shifts/{{shift_id}}/close": Route(
        path=("shift",),
        body=lambda ids: {"closingBalance": "100.00"},
        headers=_in_branch,
    ),
    f"GET {POS}/shifts/active": Route(
        headers=_at_terminal(), refs=("branch", "terminal")
    ),
    f"GET {POS}/shifts/{{shift_id}}": Route(path=("shift",)),
    f"GET {POS}/shifts": Route(query=_placement, refs=("branch", "terminal")),
    f"POST {POS}/shifts/{{shift_id}}/cash-movements": Route(
        path=("shift",),
        body=lambda ids: {"type": "OUT", "amount": "1.00"},
        headers=_in_branch,
    ),
    f"GET {POS}/shifts/{{shift_id}}/cash-movements": Route(
        path=("shift",), headers=_in_branch, refs=("branch",)
    ),
    f"GET {POS}/shifts/{{shift_id}}/cash-summary": Route(
        path=("shift",), headers=_in_branch, refs=("branch",)
    ),
    f"GET {POS}/products": Route(),
    f"GET {POS}/products/search": Route(
        query=lambda ids: {"term": ids["sku"]}, refs=("sku",), needs_query=True
    ),
    f"GET {POS}/products/barcode": Route(
        query=lambda ids: {"code": ids["presentation_barcode"]},
        refs=("presentation_barcode",),
        needs_query=True,
    ),
    f"GET {POS}/products/{{id}}": Route(path=("product",)),
    # The builder's box takes its list's unit price × 10 (90.00, not 95.00) and
    # the other product the branch's list (1.00, not 10.00)
    f"POST {POS}/prices/resolve": Route(
        body=lambda ids: {
            "customerId": ids["wholesale_customer"],
            "items": [
                {
                    "productId": ids["product"],
                    "presentationId": ids["presentation"],
                    "quantity": 1,
                },
                {"productId": ids["product_out"], "quantity": 1},
            ],
        },
        headers=_in_branch,
        refs=("wholesale_customer", "product", "presentation", "product_out", "branch"),
    ),
    f"GET {POS}/quotes": Route(headers=_in_branch, refs=("branch",)),
    f"GET {POS}/quotes/{{id}}": Route(
        path=("quote",), headers=_at_terminal(), refs=("branch", "terminal")
    ),
    f"POST {POS}/customers": Route(
        body=lambda ids: {
            "name": f"{ids['marker']} Cliente POS",
            "taxId": customer_tax_id(ids["seed"] + 30),
            "taxType": 2,
        },
        created=f"{POS}/customers/{{}}",
    ),
    f"GET {POS}/customers": Route(),
    f"GET {POS}/customers/search/by-tax-id": Route(
        query=lambda ids: {"taxId": ids["tax_id"]}, refs=("tax_id",), needs_query=True
    ),
    f"GET {POS}/customers/{{id}}": Route(path=("customer",)),
    f"GET {POS}/customer-accounts/{{customer_id}}": Route(path=("credit_customer",)),
    f"POST {POS}/customer-payments": Route(
        body=lambda ids: {
            "customerId": ids["credit_customer"],
            "amount": "1.00",
            "paymentMethod": "CASH",
        },
        headers=_at_terminal(),
        refs=("credit_customer", "branch", "terminal"),
    ),
    f"POST {POS}/refunds": Route(
        body=lambda ids: {
            "originalSaleId": ids["sale"],
            "items": [{"saleItemId": ids["sale_item"], "quantity": 1}],
        },
        headers=_at_terminal(),
        refs=("sale", "sale_item", "branch", "terminal"),
    ),
    f"POST {POS}/refunds/{{refund_id}}/process": Route(
        path=("refund",),
        body=lambda ids: {"payments": [_payment("11.50")(ids)]},
        headers=_in_branch,
    ),
    f"POST {POS}/refunds/{{refund_id}}/cancel": Route(
        path=("refund",), headers=_in_branch
    ),
    f"GET {POS}/refunds/{{refund_id}}": Route(path=("refund",)),
    f"GET {POS}/refunds": Route(
        query=lambda ids: {"saleId": ids["sale"], **_placement(ids)},
        refs=("sale", "branch", "terminal"),
    ),
    f"GET {POS}/reports/x-report": Route(
        query=lambda ids: {"shiftId": ids["shift"]}, refs=("shift",), needs_query=True
    ),
    f"GET {POS}/reports/z-report": Route(
        query=lambda ids: {"shiftId": ids["shift"]}, refs=("shift",), needs_query=True
    ),
    f"GET {POS}/reports/daily": Route(query=_placement, refs=("branch", "terminal")),
    f"GET {POS}/reports/by-payment-method": Route(
        query=_placement, refs=("branch", "terminal")
    ),
    # Platform: no tenant data, or covered elsewhere
    # The company's own checklist (S8.5): counts of the caller's tenant only
    "GET /api/admin/onboarding": Route(),
    # The platform console (S8.5): a token without tenant that reads every
    # tenant on purpose; its scenarios are in test_platform_console.py
    "POST /api/platform/auth/login": Route(exempt="a platform operator, no tenant"),
    "POST /api/platform/auth/login/two-factor": Route(
        exempt="a platform operator, no tenant"
    ),
    "POST /api/platform/auth/login/two-factor/setup": Route(
        exempt="a platform operator, no tenant"
    ),
    "POST /api/platform/auth/login/two-factor/enroll": Route(
        exempt="a platform operator, no tenant"
    ),
    "POST /api/platform/account/change-password": Route(
        exempt="a platform operator, no tenant"
    ),
    "GET /api/platform/account/two-factor": Route(
        exempt="a platform operator, no tenant"
    ),
    "POST /api/platform/account/two-factor/recovery-codes": Route(
        exempt="a platform operator, no tenant"
    ),
    "POST /api/platform/account/two-factor/disable": Route(
        exempt="a platform operator, no tenant"
    ),
    "GET /api/platform/tenants": Route(exempt="the console lists every tenant"),
    "POST /api/platform/tenants": Route(exempt="the console creates a tenant"),
    "GET /api/platform/tenants/{tenant_id}": Route(
        exempt="the console reads any tenant"
    ),
    "POST /api/platform/tenants/{tenant_id}/suspend": Route(
        exempt="the console acts on any tenant"
    ),
    "POST /api/platform/tenants/{tenant_id}/activate": Route(
        exempt="the console acts on any tenant"
    ),
    "PUT /api/platform/tenants/{tenant_id}/subscription": Route(
        exempt="the console acts on any tenant"
    ),
    "POST /api/platform/tenants/{tenant_id}/offboarding": Route(
        exempt="the console starts a company's offboarding"
    ),
    "DELETE /api/platform/tenants/{tenant_id}/offboarding": Route(
        exempt="the console takes a company's offboarding back"
    ),
    "GET /api/platform/plans": Route(exempt="plans are platform data"),
    "POST /api/auth/login": Route(exempt="before any tenant (test_tenancy.py)"),
    "POST /api/auth/select-tenant": Route(
        exempt="checks the membership of the chosen tenant (test_tenancy.py)"
    ),
    "POST /api/auth/login/two-factor": Route(
        exempt="before any tenant, like the login (test_two_factor.py)"
    ),
    "POST /api/auth/login/two-factor/setup": Route(
        exempt="before any tenant, like the login (test_two_factor.py)"
    ),
    "POST /api/auth/login/two-factor/enroll": Route(
        exempt="before any tenant, like the login (test_two_factor.py)"
    ),
    "GET /api/auth/two-factor": Route(exempt="the caller's own second factor"),
    "POST /api/auth/two-factor/setup": Route(exempt="the caller's own second factor"),
    "POST /api/auth/two-factor/enable": Route(exempt="the caller's own second factor"),
    "POST /api/auth/two-factor/recovery-codes": Route(
        exempt="the caller's own second factor"
    ),
    "POST /api/auth/two-factor/disable": Route(exempt="the caller's own second factor"),
    "POST /api/auth/refresh": Route(exempt="keeps the session's tenant"),
    "POST /api/auth/logout": Route(exempt="revokes the caller's session"),
    "GET /api/auth/me": Route(
        exempt="the caller's own tenants and branches (test_tenancy.py, "
        "test_organization.py)"
    ),
    "POST /api/auth/change-password": Route(exempt="the caller's own password"),
    # The user's own sessions (S9.4): a user's, not a tenant's; another user's
    # session answers NOT_FOUND (test_sessions.py)
    "GET /api/auth/session": Route(exempt="the caller's own session"),
    "GET /api/auth/sessions": Route(exempt="the caller's own sessions"),
    "POST /api/auth/sessions/revoke-others": Route(exempt="the caller's own sessions"),
    "POST /api/auth/sessions/{session_id}/revoke": Route(
        exempt="only the caller's own sessions (test_sessions.py)"
    ),
    "GET /health/live": Route(exempt="no data"),
    "GET /health/ready": Route(exempt="no data"),
    "GET /.well-known/jwks.json": Route(exempt="no data"),
    # Public API (S6.3): with the tenant's integration client
    f"GET {V1}/branches": Route(),
    f"GET {V1}/products": Route(),
    f"GET {V1}/products/{{product_id}}": Route(path=("product",)),
    f"POST {V1}/products": Route(
        body=lambda ids: {
            "sku": f"{ids['marker']}-API-1",
            "name": f"{ids['marker']} Pala",
            "unitOfMeasureId": ids["uom"],
            "salePrice": "15.00",
        },
        created=f"{V1}/products/{{}}",
    ),
    f"PUT {V1}/products/{{product_id}}": Route(
        path=("product",), body=_public_product, refs=("category", "uom")
    ),
    f"GET {V1}/price-lists": Route(),
    f"GET {V1}/price-lists/{{price_list_id}}/items": Route(path=("price_list",)),
    f"GET {V1}/stock": Route(
        query=lambda ids: {"branchId": ids["branch"], "productId": ids["product"]},
        refs=("branch", "product"),
        needs_query=True,
    ),
    f"GET {V1}/customers": Route(),
    f"GET {V1}/customers/{{customer_id}}": Route(path=("customer",)),
    f"POST {V1}/customers": Route(
        body=lambda ids: {
            "name": f"{ids['marker']} Cliente web",
            "identificationType": "NATIONAL_ID",
            "identification": customer_tax_id(ids["seed"] + 20),
        },
        created=f"{V1}/customers/{{}}",
    ),
    f"PUT {V1}/customers/{{customer_id}}": Route(
        path=("customer",),
        body=lambda ids: {
            "name": f"{ids['marker']} Cliente",
            "identificationType": "NATIONAL_ID",
            "identification": ids["tax_id"],
        },
    ),
    f"POST {V1}/sales": Route(
        headers=lambda ids: {"X-Branch-Id": str(ids["branch"])},
        body=lambda ids: {
            "emissionPointId": ids["emission_point"],
            "locationId": ids["location"],
            "customer": {"id": ids["customer"]},
            "items": [{"productId": ids["product"], "quantity": "1"}],
            "payments": [{"method": "TRANSFER", "amount": "11.50"}],
        },
        refs=("branch", "emission_point", "location", "customer", "product"),
    ),
    f"GET {V1}/sales": Route(),
    f"GET {V1}/sales/{{sale_id}}": Route(path=("sale",)),
    f"POST {V1}/sales/{{sale_id}}/cancel": Route(path=("api_sale",)),
    f"GET {V1}/webhook-endpoints": Route(),
    f"POST {V1}/webhook-endpoints": Route(
        body=_webhook_endpoint, created=f"{V1}/webhook-endpoints/{{}}"
    ),
    f"GET {V1}/webhook-endpoints/{{endpoint_id}}": Route(path=("webhook_endpoint",)),
    f"PUT {V1}/webhook-endpoints/{{endpoint_id}}": Route(
        path=("webhook_endpoint",), body=_webhook_endpoint
    ),
    f"DELETE {V1}/webhook-endpoints/{{endpoint_id}}": Route(path=("webhook_endpoint",)),
    f"POST {V1}/webhook-endpoints/{{endpoint_id}}/enable": Route(
        path=("webhook_endpoint",)
    ),
    f"POST {V1}/webhook-endpoints/{{endpoint_id}}/disable": Route(
        path=("webhook_endpoint",)
    ),
    f"GET {V1}/webhook-endpoints/{{endpoint_id}}/secret": Route(
        path=("webhook_endpoint",)
    ),
    f"POST {V1}/webhook-endpoints/{{endpoint_id}}/rotate-secret": Route(
        path=("webhook_endpoint",), body=lambda ids: {}
    ),
    f"POST {V1}/webhook-endpoints/{{endpoint_id}}/test": Route(
        path=("webhook_endpoint",)
    ),
    f"GET {V1}/webhook-endpoints/{{endpoint_id}}/deliveries": Route(
        path=("webhook_endpoint",)
    ),
    f"POST {V1}/webhook-endpoints/{{endpoint_id}}/deliveries/{{delivery_id}}/retry": (
        Route(path=("webhook_endpoint", "webhook_delivery"))
    ),
    "POST /api/oauth/token": Route(
        exempt="authenticates with the client's credentials; the client_id says "
        "its tenant (test_integrations.py)"
    ),
    "GET /openapi/public.json": Route(exempt="the same contract for every tenant"),
    "GET /docs/public": Route(exempt="docs"),
    "GET /openapi/public-docs.json": Route(
        exempt="the same documentation for every tenant"
    ),
    "GET /": Route(exempt="docs"),
    "GET /docs": Route(exempt="docs"),
    "GET /docs/admin": Route(exempt="docs"),
    "GET /docs/pos": Route(exempt="docs"),
    "GET /openapi/admin.json": Route(exempt="docs"),
    "GET /openapi/pos.json": Route(exempt="docs"),
}


@dataclass(frozen=True)
class Probe:
    """One more id of a route, tried alone with another tenant's value"""

    key: str
    # The dataset key swapped for the other tenant's
    name: str
    body: Body | None = None
    query: Body | None = None


def _quick_sale(**extra: Any) -> Body:
    return lambda ids: {
        "customerId": ids["customer"],
        "items": [{"productId": ids["product"], "quantity": 1, **extra}],
        "payments": [{"amount": "200.00", "paymentMethod": "CASH"}],
    }


PROBES: list[Probe] = [
    Probe(
        f"POST {ADMIN}/branches",
        "price_list",
        body=lambda ids: {
            "establishmentCode": "008",
            "name": f"{ids['marker']} Norte",
            "priceListId": ids["price_list"],
        },
    ),
    Probe(
        f"POST {ADMIN}/integrations",
        "branch",
        body=lambda ids: {
            "name": f"{ids['marker']} ERP",
            "scopes": ["sales:read"],
            "branchIds": [ids["branch"]],
        },
    ),
    Probe(
        f"POST {ADMIN}/purchase-order-items",
        "presentation",
        body=lambda ids: {
            "purchaseOrderId": ids["po_draft"],
            "productId": ids["product"],
            "presentationId": ids["presentation"],
            "quantityOrdered": 1,
            "unitCost": "1.00",
        },
    ),
    # Listing filters: another tenant's id narrows A's listing like a missing one
    Probe(
        f"GET {ADMIN}/price-lists/{{id}}/items",
        "product",
        query=lambda ids: {"productId": ids["product"]},
    ),
    Probe(
        f"GET {ADMIN}/supplier-returns",
        "po_received",
        query=lambda ids: {"purchaseOrderId": ids["po_received"]},
    ),
    Probe(
        f"GET {ADMIN}/payables",
        "po_sent",
        query=lambda ids: {"purchaseOrderId": ids["po_sent"]},
    ),
    Probe(
        f"GET {ADMIN}/receivables",
        "branch",
        query=lambda ids: {"branchId": ids["branch"]},
    ),
    Probe(f"GET {ADMIN}/audit-log", "user", query=lambda ids: {"actorId": ids["user"]}),
    Probe(
        f"GET {ADMIN}/audit-log",
        "integration",
        query=lambda ids: {"actorIntegrationId": ids["integration"]},
    ),
    Probe(
        f"GET {ADMIN}/audit-log",
        "branch",
        query=lambda ids: {"branchId": ids["branch"]},
    ),
    Probe(
        f"GET {ADMIN}/audit-log",
        "product",
        query=lambda ids: {"resourceType": "product", "resourceId": ids["product"]},
    ),
    Probe(
        f"GET {V1}/price-lists/{{price_list_id}}/items",
        "product",
        query=lambda ids: {"productId": ids["product"]},
    ),
    Probe(f"GET {V1}/sales", "branch", query=lambda ids: {"branchId": ids["branch"]}),
    # The POS: a box of A's product, a quote that is still a draft
    Probe(
        f"POST {POS}/sales/quick",
        "presentation",
        body=lambda ids: _quick_sale(presentationId=ids["presentation"])(ids),
    ),
    Probe(
        f"POST {POS}/sales/quick",
        "quote",
        body=lambda ids: {**_quick_sale()(ids), "quoteId": ids["quote"]},
    ),
    Probe(
        f"POST {POS}/sales/{{sale_id}}/items",
        "presentation",
        body=lambda ids: {
            "productId": ids["product"],
            "presentationId": ids["presentation"],
            "quantity": 1,
        },
    ),
    Probe(
        f"POST {POS}/customer-payments",
        "receivable",
        body=lambda ids: {
            "customerId": ids["credit_customer"],
            "amount": "1.00",
            "paymentMethod": "CASH",
            "applications": [{"receivableId": ids["receivable"], "amount": "1.00"}],
        },
    ),
    # The public API
    Probe(
        f"POST {V1}/products",
        "category",
        body=lambda ids: {
            "sku": f"{ids['marker']}-API-2",
            "name": f"{ids['marker']} Pico",
            "categoryId": ids["category"],
            "unitOfMeasureId": ids["uom"],
            "salePrice": "15.00",
        },
    ),
    Probe(
        f"POST {V1}/products",
        "uom",
        body=lambda ids: {
            "sku": f"{ids['marker']}-API-3",
            "name": f"{ids['marker']} Barra",
            "unitOfMeasureId": ids["uom"],
            "salePrice": "15.00",
        },
    ),
    Probe(
        f"POST {V1}/sales",
        "presentation",
        body=lambda ids: {
            "emissionPointId": ids["emission_point"],
            "locationId": ids["location"],
            "customer": {"id": ids["customer"]},
            "items": [
                {
                    "productId": ids["product"],
                    "presentationId": ids["presentation"],
                    "quantity": "1",
                }
            ],
            "payments": [{"method": "TRANSFER", "amount": "109.25"}],
        },
    ),
]


def kind(key: str, route: Route) -> str:
    method = key.split(" ", 1)[0]
    if route.exempt:
        return "exempt"
    if route.path:
        return "foreign"
    if method == "GET":
        return "search" if route.needs_query else "listing"
    if route.refs:
        return "references"
    return "creates"


def keys(*kinds: str) -> list[str]:
    return [key for key, route in ROUTES.items() if kind(key, route) in kinds]


def with_refs() -> list[str]:
    """The reads first: a write's own call changes A's data"""
    found = [key for key, route in ROUTES.items() if route.refs and not route.exempt]
    return sorted(found, key=lambda key: not key.startswith("GET "))
