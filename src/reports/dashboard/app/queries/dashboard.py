from dataclasses import dataclass

from wireup import injectable

from src.inventory.alert.app.queries.alerts import (
    GetExpiringLotsAlertsQuery,
    GetExpiringLotsAlertsQueryHandler,
    GetLowStockAlertsQuery,
    GetLowStockAlertsQueryHandler,
    GetOutOfStockAlertsQuery,
    GetOutOfStockAlertsQueryHandler,
    GetReorderPointAlertsQuery,
    GetReorderPointAlertsQueryHandler,
)
from src.reports.inventory.app.queries.valuation import (
    GetInventoryValuationQuery,
    GetInventoryValuationQueryHandler,
)
from src.reports.inventory.app.queries.warehouse_summary import (
    GetWarehouseSummaryQuery,
    GetWarehouseSummaryQueryHandler,
)
from src.sales.app.repositories import SaleRepository
from src.sales.domain.entities import SaleStatus
from src.sales.domain.specifications import SalesByStatus, SalesInBranches
from src.shared.app.queries import Query, QueryHandler


@dataclass
class GetDashboardQuery(Query):
    expiring_days: int = 30
    # The user's branches (None: all): the sales it counts (QA FQA-H-30)
    branch_ids: frozenset[int] | None = None


@injectable(lifetime="scoped")
class GetDashboardQueryHandler(QueryHandler[GetDashboardQuery, dict]):
    """Lo que muestra la página de inicio, en una sola llamada.

    Reúne el valor del inventario, el resumen por almacén, cuántas alertas hay
    de cada tipo y cuántas ventas esperan su factura; la web hacía seis llamadas
    y descargaba la valoración y las alertas completas solo para mostrar totales.
    """

    def __init__(
        self,
        valuation: GetInventoryValuationQueryHandler,
        warehouse_summary: GetWarehouseSummaryQueryHandler,
        low_stock: GetLowStockAlertsQueryHandler,
        out_of_stock: GetOutOfStockAlertsQueryHandler,
        reorder_point: GetReorderPointAlertsQueryHandler,
        expiring_lots: GetExpiringLotsAlertsQueryHandler,
        sale_repo: SaleRepository,
    ):
        self.valuation = valuation
        self.warehouse_summary = warehouse_summary
        self.low_stock = low_stock
        self.out_of_stock = out_of_stock
        self.reorder_point = reorder_point
        self.expiring_lots = expiring_lots
        self.sale_repo = sale_repo

    def _handle(self, query: GetDashboardQuery) -> dict:
        valuation = self.valuation.handle(GetInventoryValuationQuery())
        return {
            "inventory_value": valuation["total_value"],
            "warehouses": self.warehouse_summary.handle(GetWarehouseSummaryQuery()),
            "alerts": {
                "low_stock": len(self.low_stock.handle(GetLowStockAlertsQuery())),
                "out_of_stock": len(
                    self.out_of_stock.handle(GetOutOfStockAlertsQuery())
                ),
                "reorder_point": len(
                    self.reorder_point.handle(GetReorderPointAlertsQuery())
                ),
                "expiring_soon": len(
                    self.expiring_lots.handle(
                        GetExpiringLotsAlertsQuery(days=query.expiring_days)
                    )
                ),
            },
            # CONFIRMED: el SRI aún no autoriza su factura (pendiente, con error
            # o nunca llegó a faclab-invoicing)
            "uninvoiced_sales": self._uninvoiced_sales(query.branch_ids),
        }

    def _uninvoiced_sales(self, branch_ids: frozenset[int] | None) -> int:
        """Those of the user's branches, as the list of sales shows them"""
        if branch_ids is None:
            return self.sale_repo.count_by(status=SaleStatus.CONFIRMED)
        return self.sale_repo.count_by_spec(
            SalesByStatus(SaleStatus.CONFIRMED) & SalesInBranches(branch_ids)
        )
