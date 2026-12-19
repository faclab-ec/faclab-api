"""Especificaciones del dominio de Sales"""

from datetime import datetime
from typing import Any

from src.shared.domain.specifications import Specification


class ParkedSalesSpecification(Specification):
    """Especificacion para ventas aparcadas (DRAFT con parked_at no nulo)"""

    def is_satisfied_by(self, candidate: Any) -> bool:
        return candidate.status == "DRAFT" and candidate.parked_at is not None

    def to_query_criteria(self) -> list[Any]:
        from src.sales.infra.models import SaleModel

        return [
            SaleModel.status == "DRAFT",
            SaleModel.parked_at.isnot(None),
        ]


class SalesByTerminal(Specification):
    """Ventas de una terminal del POS"""

    def __init__(self, terminal_id: int):
        self.terminal_id = terminal_id

    def is_satisfied_by(self, candidate: Any) -> bool:
        return candidate.terminal_id == self.terminal_id

    def to_query_criteria(self) -> list[Any]:
        from src.sales.infra.models import SaleModel

        return [SaleModel.terminal_id == self.terminal_id]


class SalesByCustomer(Specification):
    """Ventas de un cliente"""

    def __init__(self, customer_id: int):
        self.customer_id = customer_id

    def is_satisfied_by(self, candidate: Any) -> bool:
        return candidate.customer_id == self.customer_id

    def to_query_criteria(self) -> list[Any]:
        from src.sales.infra.models import SaleModel

        return [SaleModel.customer_id == self.customer_id]


class SalesByStatus(Specification):
    """Ventas en un estado"""

    def __init__(self, status: str):
        self.status = str(status)

    def is_satisfied_by(self, candidate: Any) -> bool:
        return str(candidate.status) == self.status

    def to_query_criteria(self) -> list[Any]:
        from src.sales.infra.models import SaleModel

        return [SaleModel.status == self.status]


class SalesByInvoiceStatus(Specification):
    """Ventas con su factura en un estado"""

    def __init__(self, invoice_status: str):
        self.invoice_status = str(invoice_status)

    def is_satisfied_by(self, candidate: Any) -> bool:
        return (
            candidate.invoice_status is not None
            and str(candidate.invoice_status) == self.invoice_status
        )

    def to_query_criteria(self) -> list[Any]:
        from src.sales.infra.models import SaleModel

        return [SaleModel.invoice_status == self.invoice_status]


class SalesInBranches(Specification):
    """Ventas de estas sucursales (las anteriores a S2.6, sin sucursal, no)"""

    def __init__(self, branch_ids: frozenset[int]):
        self.branch_ids = branch_ids

    def is_satisfied_by(self, candidate: Any) -> bool:
        return candidate.branch_id in self.branch_ids

    def to_query_criteria(self) -> list[Any]:
        from src.sales.infra.models import SaleModel

        return [SaleModel.branch_id.in_(self.branch_ids)]


class SalesAwaitingInvoice(Specification):
    """Ventas confirmadas que siguen sin resultado de facturación desde antes de
    `older_than`: pendientes desde que se enviaron, o nunca enviadas. Sin punto
    de emisión (antes de S2.6) no se pueden facturar y no cuentan."""

    def __init__(self, older_than: datetime):
        self.older_than = older_than

    def is_satisfied_by(self, candidate: Any) -> bool:
        if candidate.status != "CONFIRMED" or candidate.emission_point_id is None:
            return False
        if candidate.invoice_status == "PENDING":
            since = candidate.invoice_requested_at
        elif candidate.invoice_status is None:
            since = candidate.sale_date
        else:
            return False
        return since is not None and since < self.older_than

    def to_query_criteria(self) -> list[Any]:
        from sqlalchemy import and_, or_

        from src.sales.infra.models import SaleModel

        return [
            SaleModel.status == "CONFIRMED",
            SaleModel.emission_point_id.isnot(None),
            or_(
                and_(
                    SaleModel.invoice_status == "PENDING",
                    SaleModel.invoice_requested_at < self.older_than,
                ),
                and_(
                    SaleModel.invoice_status.is_(None),
                    SaleModel.sale_date < self.older_than,
                ),
            ),
        ]
