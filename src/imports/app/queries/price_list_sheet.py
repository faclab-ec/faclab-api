"""La hoja de precios de una lista (QA FQA-H-47): todo el catálogo que se vende con
su precio en la lista, para llenarla en Excel e importarla de vuelta"""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from wireup import injectable

from src.imports.app.columns import header_name
from src.imports.app.kinds.prices import PriceImporter
from src.imports.app.lookups import ImportLookups, PriceItemRef
from src.shared.app.queries import Query, QueryHandler
from src.shared.domain.exceptions import NotFoundError


@dataclass
class GetPriceListSheetQuery(Query):
    price_list_id: int


@injectable(lifetime="scoped")
class GetPriceListSheetQueryHandler(QueryHandler[GetPriceListSheetQuery, dict]):
    """Una fila por presentación activa de cada producto activo, con su precio o
    vacía, y una más por cada escala (cantidad mínima) que ya tenga. Son las
    columnas de la plantilla de precios más las de consulta: subirla sin cambios
    no escribe nada."""

    def __init__(self, lookups: ImportLookups):
        self.lookups = lookups

    def _handle(self, query: GetPriceListSheetQuery) -> dict[str, Any]:
        price_list = next(
            (
                ref
                for ref in self.lookups.price_lists().values()
                if ref.id == query.price_list_id
            ),
            None,
        )
        if price_list is None:
            raise NotFoundError(f"Price list with id {query.price_list_id} not found")

        catalog = self.lookups.catalog()
        items: dict[int, list[PriceItemRef]] = defaultdict(list)
        for item in self.lookups.price_items(
            [price_list.id], (row.product_id for row in catalog)
        ).values():
            items[item.presentation_id].append(item)

        # The general list has no base price (it is the product's): its empty row
        # waits for the quantity from which the price applies
        no_quantity = None if price_list.is_default else Decimal(0)
        rows: list[list[Any]] = []
        for row in catalog:
            prices: list[tuple[Decimal | None, Decimal | None]] = [
                (item.min_quantity, item.price)
                for item in sorted(
                    items[row.presentation_id], key=lambda item: item.min_quantity
                )
            ]
            if not prices or prices[0][0] != 0:
                prices.insert(0, (no_quantity, None))
            rows += [
                [
                    price_list.name,
                    row.sku,
                    row.presentation_name,
                    min_quantity,
                    price,
                    row.product_name,
                    row.category,
                    row.sale_price,
                    row.purchase_price,
                ]
                for min_quantity, price in prices
            ]

        columns = PriceImporter.columns
        references = PriceImporter.reference_columns
        slug = "".join(
            c if c.isascii() and c.isalnum() else "-"
            for c in header_name(price_list.name)
        ).strip("-")
        return {
            "file_name": f"precios-{slug or price_list.id}",
            "header": [column.name for column in (*columns, *references)],
            "rows": rows,
            "numbers": [c.name for c in (*columns, *references) if c.is_number],
            "columns": [column.dict() for column in columns],
            "references": [column.dict() for column in references],
        }
