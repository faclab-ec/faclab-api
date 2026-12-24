"""An inactive product (QA FQA-H-45): a discontinued article isn't offered at the
POS nor enters a new line of a sale, a quote or a purchase order, whoever sends
it; what already has it goes on."""

from datetime import date, timedelta

import pytest

from src.auth.domain.entities import Role
from tests.integration.postgres.api import (
    Api,
    at_terminal,
    make_location,
    make_movement,
    make_product,
    make_supplier,
    make_terminal,
    make_warehouse,
    with_key,
)
from tests.integration.postgres.public_api import integration_headers

NEXT_MONTH = (date.today() + timedelta(days=30)).isoformat()


@pytest.fixture
def admin_api(client, admin) -> Api:
    return Api(client, admin)


@pytest.fixture
def shelf(admin_api) -> dict:
    return make_location(admin_api, make_warehouse(admin_api)["id"])


@pytest.fixture
def terminal(admin_api, shelf) -> dict:
    return make_terminal(admin_api, shelf["id"])


@pytest.fixture
def cashier(client, auth_headers, terminal) -> Api:
    api = Api(client, at_terminal(auth_headers(Role.CASHIER), terminal))
    api.post("/api/pos/shifts/open", {"openingBalance": "0"})
    return api


@pytest.fixture
def paint(admin_api, shelf) -> dict:
    """On sale at 10.00 with 20 in stock, until `_discontinue`"""
    product = make_product(admin_api, "DESC-01", name="Pintura descontinuada")
    make_movement(admin_api, product["id"], 20, shelf["id"])
    return product


def _set_active(admin_api: Api, product: dict, active: bool) -> None:
    admin_api.put(
        f"/api/admin/products/{product['id']}",
        {
            "name": product["name"],
            "sku": product["sku"],
            "unitOfMeasureId": product["unitOfMeasureId"],
            "purchasePrice": "6.00",
            "salePrice": "10.00",
            "isActive": active,
        },
    )


def _discontinue(admin_api: Api, product: dict) -> None:
    _set_active(admin_api, product, False)


def _quick_sale(product: dict, quantity: int = 1) -> dict:
    return {
        "items": [{"productId": product["id"], "quantity": quantity}],
        "payments": [{"amount": f"{11.5 * quantity:.2f}", "paymentMethod": "CASH"}],
    }


def _assert_inactive(error: dict, product: dict) -> None:
    assert error["code"] == "PRODUCT_INACTIVE"
    assert (error["productId"], error["productName"]) == (
        product["id"],
        product["name"],
    )


def test_the_pos_only_offers_active_products(admin_api, cashier, paint):
    active = make_product(admin_api, "PIN-02", name="Pintura blanca")
    _discontinue(admin_api, paint)

    found = cashier.get("/api/pos/products/search", params={"term": "pintura"})
    by_sku = cashier.get("/api/pos/products/search", params={"term": "DESC-01"})

    assert [p["id"] for p in found] == [active["id"]]
    assert by_sku == []
    assert [p["id"] for p in cashier.get("/api/pos/products")] == [active["id"]]
    # The back office still sees both, and may ask for either
    path = "/api/admin/products"
    assert len(admin_api.get(path)) == 2
    for wanted, product in ((True, active), (False, paint)):
        [only] = admin_api.get(path, params={"isActive": wanted})
        assert only["id"] == product["id"]


def test_it_enters_no_new_line(admin_api, cashier, client, terminal, shelf, paint):
    quote = admin_api.post(
        "/api/admin/quotes",
        {"branchId": terminal["branchId"], "validUntil": NEXT_MONTH},
    )
    order = admin_api.post(
        "/api/admin/purchase-orders", {"supplierId": make_supplier(admin_api)["id"]}
    )
    sale = cashier.post("/api/pos/sales", {"isFinalConsumer": True})
    integration = integration_headers(admin_api, client)
    _discontinue(admin_api, paint)
    line = {"productId": paint["id"], "quantity": 1}

    for api, path, body in (
        (cashier, "/api/pos/sales/quick", _quick_sale(paint)),
        (cashier, f"/api/pos/sales/{sale['id']}/items", line),
        (admin_api, f"/api/admin/quotes/{quote['id']}/items", line),
        (
            admin_api,
            "/api/admin/purchase-order-items",
            {
                "purchaseOrderId": order["id"],
                "productId": paint["id"],
                "quantityOrdered": 1,
                "unitCost": "6.00",
            },
        ),
    ):
        _assert_inactive(api.error("POST", path, 400, json=body), paint)

    response = client.post(
        "/api/v1/sales",
        headers=with_key(integration) | {"X-Branch-Id": str(terminal["branchId"])},
        json={
            "emissionPointId": terminal["emissionPointId"],
            "locationId": shelf["id"],
            "items": [{"productId": paint["id"], "quantity": "1"}],
            "payments": [{"method": "TRANSFER", "amount": "11.50"}],
        },
    )
    assert response.status_code == 400, response.text
    [error] = response.json()["errors"]
    _assert_inactive(error, paint)
    assert error["field"] == "items.0.productId"
    # Nothing was sold
    [stock] = admin_api.get("/api/admin/stock", params={"productId": paint["id"]})
    assert stock["quantity"] == 20


def test_a_cart_that_has_it_still_gets_its_prices(admin_api, cashier, paint):
    """The refusal comes when charging, naming it: without a price for one line
    the POS would keep the old prices of the whole cart"""
    _discontinue(admin_api, paint)

    resolved = cashier.post(
        "/api/pos/prices/resolve",
        {"items": [{"productId": paint["id"], "quantity": 1}]},
    )

    assert [line["unitPrice"] for line in resolved] == [10]


def test_a_line_added_before_is_sold_or_removed_but_not_changed(
    admin_api, cashier, paint
):
    sale = cashier.post("/api/pos/sales", {"isFinalConsumer": True})
    items = f"/api/pos/sales/{sale['id']}/items"
    item = cashier.post(items, {"productId": paint["id"], "quantity": 1})
    other = cashier.post(items, {"productId": paint["id"], "quantity": 2})
    _discontinue(admin_api, paint)

    error = cashier.error("PUT", f"{items}/{item['id']}", 400, json={"quantity": 3})
    _assert_inactive(error, paint)
    cashier.delete(f"{items}/{other['id']}")

    cashier.post(
        f"/api/pos/sales/{sale['id']}/payments",
        {"amount": "11.50", "paymentMethod": "CASH"},
    )
    confirmed = cashier.post(f"/api/pos/sales/{sale['id']}/confirm")
    assert confirmed["status"] == "CONFIRMED"


def test_what_was_sold_or_ordered_is_refunded_cancelled_and_received(
    admin_api, cashier, client, auth_headers, terminal, shelf, paint
):
    manager = Api(client, at_terminal(auth_headers(Role.MANAGER), terminal))
    sold = cashier.post("/api/pos/sales/quick", _quick_sale(paint, 2))
    mistaken = cashier.post("/api/pos/sales/quick", _quick_sale(paint))
    order = admin_api.post(
        "/api/admin/purchase-orders", {"supplierId": make_supplier(admin_api)["id"]}
    )
    ordered = admin_api.post(
        "/api/admin/purchase-order-items",
        {
            "purchaseOrderId": order["id"],
            "productId": paint["id"],
            "quantityOrdered": 5,
            "unitCost": "6.00",
        },
    )
    admin_api.post(f"/api/admin/purchase-orders/{order['id']}/send")
    _discontinue(admin_api, paint)

    cashier.post(f"/api/pos/sales/{mistaken['id']}/cancel")
    [line] = cashier.get(f"/api/pos/sales/{sold['id']}/items")
    refund = cashier.post(
        "/api/pos/refunds",
        {
            "originalSaleId": sold["id"],
            "items": [{"saleItemId": line["id"], "quantity": 1}],
        },
    )
    manager.post(
        f"/api/pos/refunds/{refund['id']}/process",
        {"payments": [{"amount": "11.50", "paymentMethod": "CASH"}]},
    )
    admin_api.post(
        f"/api/admin/purchase-orders/{order['id']}/receive",
        {
            "items": [
                {
                    "purchaseOrderItemId": ordered["id"],
                    "quantityReceived": 5,
                    "locationId": shelf["id"],
                }
            ]
        },
    )

    # 20 − 2 sold + 1 refunded + 5 received
    [stock] = admin_api.get("/api/admin/stock", params={"productId": paint["id"]})
    assert stock["quantity"] == 24


def test_a_quote_with_it_is_charged_once_it_is_active_again(
    admin_api, cashier, terminal, paint
):
    quote = admin_api.post(
        "/api/admin/quotes",
        {"branchId": terminal["branchId"], "validUntil": NEXT_MONTH},
    )
    admin_api.post(
        f"/api/admin/quotes/{quote['id']}/items",
        {"productId": paint["id"], "quantity": 1},
    )
    charge = {**_quick_sale(paint), "quoteId": quote["id"]}
    _discontinue(admin_api, paint)

    # The cashier still opens it, with its prices
    assert cashier.get(f"/api/pos/quotes/{quote['id']}")["items"][0]["listPrice"] == 10
    error = cashier.error("POST", "/api/pos/sales/quick", 400, json=charge)
    _assert_inactive(error, paint)

    _set_active(admin_api, paint, True)
    assert cashier.post("/api/pos/sales/quick", charge)["quoteId"] == quote["id"]
