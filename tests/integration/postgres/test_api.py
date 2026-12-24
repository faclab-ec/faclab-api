"""HTTP layer against PostgreSQL: auth, error envelopes and route wiring."""

import pytest

from src.auth.domain.entities import Role
from tests.integration.postgres.api import (
    Api,
    make_customer,
    make_location,
    make_movement,
    make_product,
    make_supplier,
    make_warehouse,
    unit_id,
)


@pytest.fixture
def api(client, admin) -> Api:
    return Api(client, admin)


def test_request_without_token_is_rejected(client):
    response = client.get("/api/admin/warehouses")

    # 401, not 403: nobody identified themselves (S9.4)
    assert response.status_code == 401
    assert response.json()["errors"][0]["code"] == "AUTHENTICATION_REQUIRED"


def test_role_without_permission_is_rejected(client, auth_headers):
    api = Api(client, auth_headers(Role.CASHIER))

    error = api.error(
        "POST", "/api/admin/warehouses", 403, json={"name": "W", "code": "W"}
    )

    assert error["code"] == "PERMISSION_DENIED"


def test_invalid_body_uses_the_error_envelope(api):
    error = api.error("POST", "/api/admin/warehouses", 422, json={"name": "Main"})

    assert error["code"] == "VALIDATION_ERROR"
    assert error["field"] == "body.code"


def test_locations_are_filtered_by_warehouse_and_paginated(api, client, admin):
    main = make_warehouse(api, "MAIN")
    other = make_warehouse(api, "OTHER")
    for code in ("A1", "A2", "A3"):
        make_location(api, main["id"], code)
    make_location(api, other["id"], "B1")

    response = client.get(
        "/api/admin/locations",
        params={"warehouseId": main["id"], "limit": 2},
        headers=admin,
    )

    body = response.json()
    assert response.status_code == 200
    assert len(body["data"]) == 2
    assert {loc["warehouseId"] for loc in body["data"]} == {main["id"]}
    assert body["meta"]["pagination"] == {"total": 3, "limit": 2, "offset": 0}


def test_updating_a_customer_contact_keeps_its_customer(api):
    customer = make_customer(api)
    contact = api.post(
        f"/api/admin/customers/{customer['id']}/contacts", {"name": "Ana"}
    )

    updated = api.put(
        f"/api/admin/customer-contacts/{contact['id']}",
        {"name": "Ana María", "email": "ana@example.com"},
    )

    assert updated["customerId"] == customer["id"]
    assert updated["name"] == "Ana María"


def test_updating_a_supplier_contact_keeps_its_supplier(api):
    supplier = make_supplier(api)
    contact = api.post(
        f"/api/admin/suppliers/{supplier['id']}/contacts", {"name": "Luis"}
    )

    updated = api.put(
        f"/api/admin/supplier-contacts/{contact['id']}", {"name": "Luis P."}
    )

    assert updated["supplierId"] == supplier["id"]


def test_stock_lists_product_and_location_names(api):
    warehouse = make_warehouse(api)
    location = make_location(api, warehouse["id"])
    product = make_product(api)
    make_movement(api, product["id"], 5, location["id"])

    [stock] = api.get("/api/admin/stock", params={"productId": product["id"]})

    assert stock["quantity"] == 5
    assert stock["productName"] == product["name"]
    assert stock["locationName"] == location["name"]


def test_product_with_movements_cannot_be_deleted(api):
    warehouse = make_warehouse(api)
    location = make_location(api, warehouse["id"])
    product = make_product(api)
    make_movement(api, product["id"], 3, location["id"])

    error = api.error("DELETE", f"/api/admin/products/{product['id']}", 409)

    assert error["code"] == "RECORD_IN_USE"
    assert api.get(f"/api/admin/products/{product['id']}")["id"] == product["id"]


@pytest.mark.parametrize(
    ("path", "payload", "code"),
    [
        (
            "/api/admin/products",
            {"name": "Other", "sku": "SKU-1"},
            "PRODUCT_SKU_ALREADY_EXISTS",
        ),
        (
            "/api/admin/products",
            {"name": "Other", "sku": "SKU-2", "barcode": "7860000000001"},
            "PRODUCT_BARCODE_ALREADY_EXISTS",
        ),
        (
            "/api/admin/warehouses",
            {"name": "Other", "code": "WH1"},
            "WAREHOUSE_CODE_ALREADY_EXISTS",
        ),
        (
            "/api/admin/units-of-measure",
            {"name": "Other", "symbol": "u"},
            "UNIT_OF_MEASURE_SYMBOL_ALREADY_EXISTS",
        ),
    ],
)
def test_duplicate_unique_values_return_409(api, path, payload, code):
    make_product(api, "SKU-1", barcode="7860000000001")
    warehouse = make_warehouse(api, "WH1")
    api.post("/api/admin/units-of-measure", {"name": "Unidad", "symbol": "u"})
    if path == "/api/admin/warehouses":
        payload = {**payload, "branchId": warehouse["branchId"]}
    if path == "/api/admin/products":
        payload = {**payload, "unitOfMeasureId": unit_id(api)}

    error = api.error("POST", path, 409, json=payload)

    assert error["code"] == code


def test_category_names_and_skus_are_unique_whatever_their_case(api):
    """QA FQA-H-34, FQA-H-42"""
    api.post("/api/admin/categories", {"name": "Herramientas"})
    product = make_product(api, "MART-16")

    category_error = api.error(
        "POST", "/api/admin/categories", 409, json={"name": " herramientas "}
    )
    sku_error = api.error(
        "POST",
        "/api/admin/products",
        409,
        json={"name": "Otro", "sku": "mart-16 ", "unitOfMeasureId": unit_id(api)},
    )

    assert category_error["code"] == "CATEGORY_NAME_ALREADY_EXISTS"
    assert sku_error["code"] == "PRODUCT_SKU_ALREADY_EXISTS"
    # Kept as written
    assert api.get(f"/api/admin/products/{product['id']}")["sku"] == "MART-16"


def test_a_category_with_products_is_not_deleted(api):
    """QA FQA-H-35: deleting it emptied the category of its products"""
    category = api.post("/api/admin/categories", {"name": "Herramientas"})
    product = make_product(api, categoryId=category["id"])

    error = api.error("DELETE", f"/api/admin/categories/{category['id']}", 409)

    assert error["code"] == "RECORD_IN_USE"
    assert error["productCount"] == 1
    assert (
        api.get(f"/api/admin/products/{product['id']}")["categoryId"]
        == (category["id"])
    )


def test_a_unit_in_use_is_a_domain_error_not_a_failure(api, json_logs):
    """QA FQA-H-39: the repository translates the database's refusal, so the
    handler logs a rejection and no ERROR"""
    unit = unit_id(api, "kg", "Kilogramo", 3)
    make_product(api, unitOfMeasureId=unit)

    error = api.error("DELETE", f"/api/admin/units-of-measure/{unit}", 409)

    assert error["code"] == "RECORD_IN_USE"
    [rejected] = json_logs.event("command_rejected")
    assert rejected["error_code"] == "RECORD_IN_USE"
    assert rejected["level"] == "warning"
    assert json_logs.event("command_failed") == []


def test_categories_and_units_are_searched_on_the_server(api, client, admin):
    """QA FQA-H-37: the product form's selects look beyond the first 100"""
    for name in ("Pinturas", "Herramientas eléctricas", "Herramientas manuales"):
        api.post("/api/admin/categories", {"name": name})
    unit_id(api, "kg", "Kilogramo", 3)
    unit_id(api, "gal", "Galón", 2)

    categories = api.get("/api/admin/categories", params={"search": "HERRAM"})
    units = api.get("/api/admin/units-of-measure", params={"search": "KG"})
    escaped = api.get("/api/admin/categories", params={"search": "%"})

    assert [c["name"] for c in categories] == [
        "Herramientas eléctricas",
        "Herramientas manuales",
    ]
    assert [u["symbol"] for u in units] == ["kg"]
    assert escaped == []


def test_the_list_of_products_names_their_category(api):
    """QA FQA-H-37: the column doesn't depend on the first 100 categories"""
    category = api.post("/api/admin/categories", {"name": "Herramientas"})
    make_product(api, "SKU-1", categoryId=category["id"])
    make_product(api, "SKU-2")

    products = api.get("/api/admin/products")

    assert {p["sku"]: p["categoryName"] for p in products} == {
        "SKU-1": "Herramientas",
        "SKU-2": None,
    }


def test_location_codes_are_unique_per_warehouse(api):
    main = make_warehouse(api, "MAIN")
    other = make_warehouse(api, "OTHER")
    make_location(api, main["id"], "A1")

    make_location(api, other["id"], "A1")
    error = api.error(
        "POST",
        "/api/admin/locations",
        409,
        json={"warehouseId": main["id"], "name": "Again", "code": "A1"},
    )

    assert error["code"] == "LOCATION_CODE_ALREADY_EXISTS"


def test_duplicate_tax_ids_return_409(api):
    customer = make_customer(api, seed=7)
    supplier = make_supplier(api, seed=8)

    customer_error = api.error(
        "POST",
        "/api/admin/customers",
        409,
        json={"name": "Copy", "taxId": customer["taxId"], "taxType": 2},
    )
    supplier_error = api.error(
        "POST",
        "/api/admin/suppliers",
        409,
        json={"name": "Copy", "taxId": supplier["taxId"], "taxType": 1},
    )

    assert customer_error["code"] == "CUSTOMER_TAX_ID_ALREADY_EXISTS"
    assert supplier_error["code"] == "SUPPLIER_TAX_ID_ALREADY_EXISTS"


def test_duplicate_lot_and_serial_return_409(api):
    product = make_product(api)
    lot = {"productId": product["id"], "lotNumber": "L-1", "initialQuantity": 1}
    serial = {"productId": product["id"], "serialNumber": "SN-1"}
    api.post("/api/admin/lots", lot)
    api.post("/api/admin/serials", serial)

    lot_error = api.error("POST", "/api/admin/lots", 409, json=lot)
    serial_error = api.error("POST", "/api/admin/serials", 409, json=serial)

    assert lot_error["code"] == "LOT_ALREADY_EXISTS"
    assert serial_error["code"] == "SERIAL_NUMBER_ALREADY_EXISTS"


def test_referencing_a_missing_record_returns_422(api):
    error = api.error(
        "POST",
        "/api/admin/movements",
        422,
        json={"productId": 999, "quantity": 1, "type": "IN"},
    )

    assert error["code"] == "REFERENCE_NOT_FOUND"


def test_status_errors_carry_a_specific_code_and_detail(api, client):
    supplier = make_supplier(api)
    po = api.post("/api/admin/purchase-orders", {"supplierId": supplier["id"]})
    api.post(f"/api/admin/purchase-orders/{po['id']}/cancel")

    error = api.error("POST", f"/api/admin/purchase-orders/{po['id']}/send", 400)

    assert error["code"] == "INVALID_PURCHASE_ORDER_STATUS"
    assert error["detail"] == "current_status=cancelled, operation=send"


def test_a_construction_material_keeps_its_code_at_its_rate(api):
    """Anexo 23: the code of the SRI's Table 31, only at the materials' rate"""
    path = "/api/admin/products"
    body = {
        "name": "Cemento 50 kg",
        "sku": "CEM-50",
        "salePrice": "8.50",
        "unitOfMeasureId": unit_id(api),
    }

    error = api.error(
        "POST",
        path,
        400,
        json={**body, "taxCode": "VAT_15", "constructionMaterialCode": "F010401"},
    )
    assert error["code"] == "CONSTRUCTION_MATERIAL_TAX_MISMATCH"

    product = make_product(
        api, "CEM-50", taxCode="VAT_5", constructionMaterialCode="F010401"
    )
    assert product["constructionMaterialCode"] == "F010401"
    item = f"{path}/{product['id']}"
    assert api.get(item)["constructionMaterialCode"] == "F010401"

    error = api.error(
        "PUT",
        item,
        400,
        json={**body, "taxCode": "VAT_15", "constructionMaterialCode": "F010401"},
    )
    assert error["code"] == "CONSTRUCTION_MATERIAL_TAX_MISMATCH"
    assert api.get(item)["taxCode"] == "VAT_5"

    # A PUT replaces the product: without the code it stops being a material
    updated = api.put(item, {**body, "taxCode": "VAT_15"})
    assert updated["constructionMaterialCode"] is None
    assert api.get(item)["constructionMaterialCode"] is None


def test_a_code_outside_the_catalog_is_refused(api):
    error = api.error(
        "POST",
        "/api/admin/products",
        422,
        json={
            "name": "Cemento 50 kg",
            "sku": "CEM-50",
            "taxCode": "VAT_5",
            "constructionMaterialCode": "CEMENTO",
        },
    )

    assert error["code"] == "VALIDATION_ERROR"
