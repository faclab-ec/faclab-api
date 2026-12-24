from wireup import injectable

from src.invoicing.app.repositories import (
    CreditNoteRepository,
    InvoiceDiscrepancyRepository,
)
from src.pos.terminal.app.scope import in_scope
from src.sales.app.repositories import SaleRepository
from src.shared.domain.exceptions import NotFoundError


@injectable(lifetime="scoped")
class InvoicingBranchScope:
    """A user limited to some branches only reviews the discrepancies and asks
    for the credit notes of their sales (QA FQA-H-30, like the sales of
    FQA-H-23): another branch's answers as one that doesn't exist. The routes
    call it before their handler."""

    def __init__(
        self,
        discrepancies: InvoiceDiscrepancyRepository,
        credit_notes: CreditNoteRepository,
        sales: SaleRepository,
    ):
        self.discrepancies = discrepancies
        self.credit_notes = credit_notes
        self.sales = sales

    def ensure_discrepancy(
        self, discrepancy_id: int, branch_ids: frozenset[int] | None
    ) -> None:
        if branch_ids is None:
            return
        discrepancy = self.discrepancies.get_by_id(discrepancy_id)
        if discrepancy is None or not self._sale_in_scope(
            discrepancy.sale_id, branch_ids
        ):
            raise NotFoundError(f"Invoice discrepancy {discrepancy_id} not found")

    def ensure_credit_note(
        self, credit_note_id: int, branch_ids: frozenset[int] | None
    ) -> None:
        if branch_ids is None:
            return
        note = self.credit_notes.get_by_id(credit_note_id)
        if note is None or not self._sale_in_scope(note.sale_id, branch_ids):
            raise NotFoundError(f"Credit note {credit_note_id} not found")

    def _sale_in_scope(self, sale_id: int, branch_ids: frozenset[int]) -> bool:
        sale = self.sales.get_by_id(sale_id)
        return sale is not None and in_scope(sale.branch_id, branch_ids)
