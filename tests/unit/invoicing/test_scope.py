"""A user limited to some branches only acts on the discrepancies and credit
notes of their sales (QA FQA-H-30)"""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.invoicing.app.scope import InvoicingBranchScope
from src.shared.domain.exceptions import NotFoundError


def _scope(sale_branch: int | None, found: bool = True) -> InvoicingBranchScope:
    discrepancies, credit_notes, sales = Mock(), Mock(), Mock()
    discrepancies.get_by_id.return_value = SimpleNamespace(sale_id=7) if found else None
    credit_notes.get_by_id.return_value = SimpleNamespace(sale_id=7) if found else None
    sales.get_by_id.return_value = SimpleNamespace(branch_id=sale_branch)
    return InvoicingBranchScope(discrepancies, credit_notes, sales)


@pytest.mark.parametrize(
    ("branch_ids", "sale_branch", "seen"),
    [
        (None, 1, True),
        (frozenset({1}), 1, True),
        (frozenset({2}), 1, False),
        # From before S2.6: only an unlimited user
        (frozenset({1}), None, False),
    ],
)
def test_a_discrepancy_is_seen_only_from_the_branch_of_its_sale(
    branch_ids, sale_branch, seen
):
    scope = _scope(sale_branch)

    if seen:
        scope.ensure_discrepancy(3, branch_ids)
        scope.ensure_credit_note(4, branch_ids)
    else:
        with pytest.raises(NotFoundError, match="Invoice discrepancy 3 not found"):
            scope.ensure_discrepancy(3, branch_ids)
        with pytest.raises(NotFoundError, match="Credit note 4 not found"):
            scope.ensure_credit_note(4, branch_ids)


def test_a_missing_one_is_not_found_for_a_limited_user():
    scope = _scope(1, found=False)

    with pytest.raises(NotFoundError):
        scope.ensure_discrepancy(3, frozenset({1}))
    with pytest.raises(NotFoundError):
        scope.ensure_credit_note(4, frozenset({1}))


def test_an_unlimited_user_reads_nothing():
    discrepancies, credit_notes, sales = Mock(), Mock(), Mock()
    scope = InvoicingBranchScope(discrepancies, credit_notes, sales)

    scope.ensure_discrepancy(3, None)
    scope.ensure_credit_note(4, None)

    discrepancies.get_by_id.assert_not_called()
    credit_notes.get_by_id.assert_not_called()
