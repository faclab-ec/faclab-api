from wireup import injectable

from src.pos.terminal.app.scope import in_scope
from src.sales.app.repositories import SaleRepository
from src.shared.domain.exceptions import NotFoundError


@injectable(lifetime="scoped")
class SaleBranchScope:
    """The admin API only shows a user the sales of the branches they may
    enter (FQA-H-23), as the POS histories and the quotes do: another branch's
    answers as one that doesn't exist. The routes call it before their
    handler, so the queries shared with the POS stay as they are."""

    def __init__(self, sales: SaleRepository):
        self.sales = sales

    def ensure(self, sale_id: int, branch_ids: frozenset[int] | None) -> None:
        if branch_ids is None:
            # Every branch: the handler answers for a sale that isn't there
            return
        sale = self.sales.get_by_id(sale_id)
        if sale is None or not in_scope(sale.branch_id, branch_ids):
            raise NotFoundError(f"Sale with id {sale_id} not found")
