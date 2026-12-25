"""Presentations and price list prices (S5.8)"""

from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from src.catalog.product.app.commands.presentations import (
    CreateProductPresentationCommand,
    UpdateProductPresentationCommand,
)
from src.imports.app.kinds.presentations import PresentationImporter
from src.imports.app.kinds.prices import PriceImporter
from src.imports.app.lookups import PresentationRef, PriceItemRef, PriceListRef
from src.imports.app.queries.price_list_sheet import (
    GetPriceListSheetQuery,
    GetPriceListSheetQueryHandler,
)
from src.imports.domain.entities import (
    ImportJob,
    ImportKind,
    ImportMode,
    ImportRowAction,
)
from src.imports.domain.exceptions import ImportFileInvalidError
from src.pricing.app.commands.items import (
    CreatePriceListItemCommand,
    UpdatePriceListItemCommand,
)
from src.shared.domain.exceptions import NotFoundError
from tests.imports import METER, FakeImportLookups, base, mocked, product, rows

A = ImportRowAction
JOB = ImportJob(
    id=1,
    kind=ImportKind.PRESENTATIONS,
    mode=ImportMode.UPDATE,
    file_name="f",
    file_size=1,
)


def _box(product_id: int) -> PresentationRef:
    return PresentationRef(
        id=700,
        product_id=product_id,
        name="Caja x100",
        factor=Decimal(100),
        barcode="786100",
        sale_price=Decimal("13.50"),
        purchase_price=None,
        is_base=False,
        is_active=True,
    )


def _catalog() -> FakeImportLookups:
    lookups = FakeImportLookups()
    screw = product(1, "TOR-1")
    cable = product(2, "CAB-1", unit=METER)
    lookups.product_list = [screw, cable]
    lookups.presentation_list = [
        base(screw, "786001"),
        base(cable, unit=METER),
        _box(1),
    ]
    return lookups


def _presentations(lookups: FakeImportLookups) -> PresentationImporter:
    create = MagicMock()
    create.handle.return_value = {"id": 901}
    return PresentationImporter(lookups, create, MagicMock())


def _prices(lookups: FakeImportLookups) -> PriceImporter:
    create = MagicMock()
    create.handle.return_value = {"id": 801}
    return PriceImporter(lookups, create, MagicMock())


# -- presentations -------------------------------------------------------------


def test_a_presentation_is_created_updated_or_rejected():
    plans = _presentations(_catalog()).plan(
        rows(
            {"sku": "TOR-1", "presentacion": "Funda x10", "factor": "10"},
            {"sku": "TOR-1", "presentacion": "caja X100", "precio_venta": "12.00"},
            {"sku": "TOR-1", "presentacion": "Unidad", "factor": "1"},
            {"sku": "NO-1", "presentacion": "Caja", "factor": "5"},
            {"sku": "TOR-1", "presentacion": "Media", "factor": "0.5"},
            {
                "sku": "TOR-1",
                "presentacion": "Paca",
                "factor": "50",
                "codigo_barras": "786001",
            },
            {"sku": "TOR-1", "presentacion": "Bolsa"},
            {"sku": "CAB-1", "presentacion": "Rollo", "factor": "50.5"},
        ),
        ImportMode.UPDATE,
    )

    assert [(p.action, [e.code for e in p.errors]) for p in plans] == [
        (A.CREATE, []),
        (A.UPDATE, []),
        (A.ERROR, ["NOT_ALLOWED"]),  # the base one goes with the product
        (A.ERROR, ["NOT_FOUND"]),
        (A.ERROR, ["INVALID_VALUE"]),  # the unit takes whole numbers
        (A.ERROR, ["ALREADY_IN_USE"]),
        (A.ERROR, ["REQUIRED"]),  # a new one needs its factor
        (A.CREATE, []),  # meters take two decimals
    ]
    assert plans[1].payload["name"] == "Caja x100"
    assert plans[1].payload["factor"] == Decimal(100)
    assert plans[1].payload["sale_price"] == Decimal("12.00")


def test_presentations_are_written_with_the_catalogs_commands():
    importer = _presentations(_catalog())
    plans = importer.plan(
        rows(
            {"sku": "TOR-1", "presentacion": "Funda x10", "factor": "10"},
            {"sku": "TOR-1", "presentacion": "Caja x100", "activo": "NO"},
        ),
        ImportMode.UPDATE,
    )

    importer.execute(JOB, plans)

    assert mocked(importer.create).handle.call_args.args[
        0
    ] == CreateProductPresentationCommand(
        product_id=1, name="Funda x10", factor=Decimal(10)
    )
    update = mocked(importer.update).handle.call_args.args[0]
    assert isinstance(update, UpdateProductPresentationCommand)
    assert (update.presentation_id, update.is_active, update.barcode) == (
        700,
        False,
        "786100",
    )
    assert [p.record_id for p in plans] == [901, 700]


# -- prices --------------------------------------------------------------------


def _price_lookups() -> FakeImportLookups:
    lookups = _catalog()
    lookups.price_list_refs = [
        PriceListRef(1, "General", True),
        PriceListRef(2, "Mayorista", False),
    ]
    lookups.price_item_list = [
        PriceItemRef(40, 2, 700, Decimal("0"), Decimal("12.90")),
    ]
    return lookups


def test_a_price_needs_its_list_product_and_presentation():
    plans = _prices(_price_lookups()).plan(
        rows(
            {"lista": "mayorista", "sku": "TOR-1", "precio": "0.12"},
            {
                "lista": "Mayorista",
                "sku": "TOR-1",
                "presentacion": "Caja x100",
                "precio": "12.50",
            },
            {
                "lista": "Mayorista",
                "sku": "TOR-1",
                "presentacion": "Caja x100",
                "cantidad_minima": "0",
                "precio": "12.90",
            },
            {"lista": "General", "sku": "TOR-1", "precio": "0.10"},
            {
                "lista": "General",
                "sku": "TOR-1",
                "cantidad_minima": "100",
                "precio": "0.10",
            },
            {"lista": "VIP", "sku": "TOR-1", "precio": "1"},
            {
                "lista": "Mayorista",
                "sku": "TOR-1",
                "presentacion": "Paca",
                "precio": "1",
            },
            {
                "lista": "Mayorista",
                "sku": "TOR-1",
                "cantidad_minima": "1.5",
                "precio": "1",
            },
        ),
        ImportMode.UPDATE,
    )

    assert [(p.action, [e.code for e in p.errors]) for p in plans] == [
        (A.CREATE, []),
        (A.UPDATE, []),
        (A.ERROR, ["DUPLICATE_IN_FILE"]),
        (A.ERROR, ["NOT_ALLOWED"]),  # the general list only keeps tiers
        (A.CREATE, []),
        (A.ERROR, ["NOT_FOUND"]),
        (A.ERROR, ["NOT_FOUND"]),
        (A.ERROR, ["INVALID_VALUE"]),
    ]
    assert plans[1].target_id == 40


@pytest.mark.parametrize("mode", list(ImportMode))
def test_a_row_without_price_does_nothing(mode):
    """QA FQA-H-47: the sheet of a list brings the whole catalog; what is left
    empty isn't an error, and never deletes the price there is"""
    empty: dict[str, str | None] = {
        "lista": "Mayorista",
        "sku": "TOR-1",
        "cantidad_minima": "50",
    }
    plans = _prices(_price_lookups()).plan(
        rows(
            empty,
            # The same row again, now with its price
            {**empty, "precio": "0.10"},
            # The general list has no base price: its row waits for a quantity
            {"lista": "General", "sku": "TOR-1"},
            {"lista": "Mayorista", "sku": "TOR-1", "presentacion": "Caja x100"},
            {"lista": "Mayorista", "sku": "NO-HAY"},
        ),
        mode,
    )

    kept = A.UNCHANGED if mode == ImportMode.UPDATE else A.SKIP
    assert [p.action for p in plans] == [A.SKIP, A.CREATE, A.SKIP, kept, A.ERROR]


def test_a_file_of_another_list_is_refused():
    importer = _prices(_price_lookups())
    file = rows(
        {"lista": " MAYORISTA ", "sku": "TOR-1", "precio": "1"},
        {"lista": None, "sku": "TOR-1", "precio": "1"},
        {"lista": "General", "sku": "TOR-1", "precio": "1"},
    )

    importer.ensure_only_list(file[:2], 2)
    with pytest.raises(ImportFileInvalidError) as error:
        importer.ensure_only_list(file, 2)
    with pytest.raises(NotFoundError):
        importer.ensure_only_list(file, 99)

    assert error.value.message == (
        "La fila 4 es de la lista General: suba aquí solo precios de Mayorista"
    )


# -- the sheet of a list -------------------------------------------------------


def _sheet(lookups: FakeImportLookups, price_list_id: int) -> dict:
    return GetPriceListSheetQueryHandler(lookups).handle(
        GetPriceListSheetQuery(price_list_id=price_list_id)
    )


def test_the_sheet_of_a_list_has_the_whole_catalog_with_its_prices():
    lookups = _price_lookups()
    lookups.price_item_list.append(
        PriceItemRef(41, 2, 700, Decimal(10), Decimal("11.90"))
    )

    sheet = _sheet(lookups, 2)

    assert sheet["file_name"] == "precios-mayorista"
    assert sheet["header"] == [
        "lista",
        "sku",
        "presentacion",
        "cantidad_minima",
        "precio",
        "producto",
        "categoria",
        "precio_producto",
        "costo_producto",
    ]
    assert sheet["numbers"] == [
        "cantidad_minima",
        "precio",
        "precio_producto",
        "costo_producto",
    ]
    assert [row[:5] for row in sheet["rows"]] == [
        ["Mayorista", "TOR-1", "Unidad", 0, None],
        ["Mayorista", "CAB-1", "Metro", 0, None],
        ["Mayorista", "TOR-1", "Caja x100", 0, Decimal("12.90")],
        ["Mayorista", "TOR-1", "Caja x100", 10, Decimal("11.90")],
    ]
    # Read again to import, it changes nothing
    lines = [
        {
            name: None if value is None else str(value)
            for name, value in zip(sheet["header"], row, strict=True)
        }
        for row in sheet["rows"]
    ]
    plans = _prices(lookups).plan(rows(*lines), ImportMode.UPDATE)
    assert [p.action for p in plans] == [A.SKIP, A.SKIP, A.UNCHANGED, A.UNCHANGED]


def test_the_general_list_waits_for_the_quantity_of_its_tiers():
    lookups = _price_lookups()
    lookups.price_item_list = [PriceItemRef(50, 1, 100, Decimal(100), Decimal("0.1"))]
    lookups.presentation_list = lookups.presentation_list[:1]

    assert [row[3:5] for row in _sheet(lookups, 1)["rows"]] == [
        [None, None],
        [Decimal(100), Decimal("0.1")],
    ]


def test_the_sheet_of_a_missing_list_is_not_found():
    with pytest.raises(NotFoundError):
        _sheet(_price_lookups(), 99)


def test_a_price_that_is_already_there_is_unchanged_or_skipped():
    file = rows(
        {
            "lista": "Mayorista",
            "sku": "TOR-1",
            "presentacion": "Caja x100",
            "precio": "12.9",
        }
    )

    [same] = _prices(_price_lookups()).plan(file, ImportMode.UPDATE)
    [skipped] = _prices(_price_lookups()).plan(file, ImportMode.SKIP)

    assert same.action == A.UNCHANGED
    assert skipped.action == A.SKIP


def test_prices_are_written_with_the_pricing_commands():
    importer = _prices(_price_lookups())
    plans = importer.plan(
        rows(
            {
                "lista": "Mayorista",
                "sku": "TOR-1",
                "cantidad_minima": "10",
                "precio": "0.11",
            },
            {
                "lista": "Mayorista",
                "sku": "TOR-1",
                "presentacion": "Caja x100",
                "precio": "12.00",
            },
        ),
        ImportMode.UPDATE,
    )

    importer.execute(JOB, plans)

    assert mocked(importer.create).handle.call_args.args[
        0
    ] == CreatePriceListItemCommand(
        price_list_id=2,
        product_id=1,
        presentation_id=100,
        min_quantity=Decimal(10),
        price=Decimal("0.11"),
    )
    assert mocked(importer.update).handle.call_args.args[
        0
    ] == UpdatePriceListItemCommand(
        price_list_id=2, item_id=40, price=Decimal("12.00"), min_quantity=Decimal(0)
    )
