from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock

import pytest

from src.auth.domain.exceptions import BranchAccessDeniedError
from src.customers.domain.entities import Customer
from src.sales.app.queries import (
    GetAllSalesQuery,
    GetAllSalesQueryHandler,
    GetSaleByIdQuery,
    GetSaleByIdQueryHandler,
    GetSaleItemsQuery,
    GetSaleItemsQueryHandler,
    GetSalePaymentsQuery,
    GetSalePaymentsQueryHandler,
)
from src.sales.app.scope import SaleBranchScope
from src.sales.domain.entities import (
    InvoiceStatus,
    Payment,
    PaymentMethod,
    Sale,
    SaleItem,
    SaleStatus,
)
from src.shared.domain.exceptions import NotFoundError


def _make_sale(**overrides) -> Sale:
    defaults: dict[str, Any] = {
        "id": 1,
        "customer_id": 10,
        "status": SaleStatus.DRAFT,
        "subtotal": Decimal("0"),
        "total": Decimal("0"),
    }
    defaults.update(overrides)
    return Sale(**defaults)


def _make_sale_item(**overrides) -> SaleItem:
    defaults: dict[str, Any] = {
        "id": 1,
        "sale_id": 1,
        "product_id": 100,
        "quantity": 10,
        "unit_price": Decimal("100.00"),
        "discount": Decimal("0"),
    }
    defaults.update(overrides)
    return SaleItem(**defaults)


def _make_payment(**overrides) -> Payment:
    defaults: dict[str, Any] = {
        "id": 1,
        "sale_id": 1,
        "amount": Decimal("500.00"),
        "payment_method": PaymentMethod.CASH,
    }
    defaults.update(overrides)
    return Payment(**defaults)


def _mock_repo(entity=None, entities=None):
    repo = MagicMock()
    if entity is not None:
        repo.get_by_id.return_value = entity
    if entities is not None:
        repo.filter_by.return_value = entities
        repo.get_all.return_value = entities
    return repo


def _listing(repo: MagicMock) -> dict:
    """La página que pidió el handler"""
    repo.paginate_by_spec.assert_called_once()
    return repo.paginate_by_spec.call_args.kwargs


def _assert_lists(repo: MagicMock, listed: list[Sale], left_out: list[Sale]) -> None:
    _listing(repo)
    [spec] = repo.paginate_by_spec.call_args.args
    assert all(spec.is_satisfied_by(sale) for sale in listed)
    assert not any(spec.is_satisfied_by(sale) for sale in left_out)


def _customer_repo(*customers: Customer) -> MagicMock:
    by_id = {c.id: c for c in customers}
    repo = MagicMock()
    repo.get_by_ids.side_effect = lambda ids: [by_id[i] for i in ids if i in by_id]
    repo.get_by_id.side_effect = by_id.get
    return repo


def test_get_all_sales_query_handler():
    """Test obtener todas las ventas"""
    sales = [
        _make_sale(id=1, customer_id=10),
        _make_sale(id=2, customer_id=20),
    ]
    repo = _mock_repo(entities=sales)
    repo.paginate_by_spec.return_value = {
        "total": 2,
        "limit": None,
        "offset": None,
        "items": [s.dict() for s in sales],
    }
    handler = GetAllSalesQueryHandler(repo, _customer_repo())

    query = GetAllSalesQuery()
    result = handler.handle(query)

    assert len(result["items"]) == 2
    assert result["items"][0]["id"] == 1
    assert result["items"][1]["id"] == 2
    assert result["total"] == 2
    assert _listing(repo) == {"limit": None, "offset": None}


def test_get_all_sales_with_customer_filter():
    """Test filtrar ventas por cliente"""
    sales = [_make_sale(id=1, customer_id=10)]
    repo = _mock_repo(entities=sales)
    repo.paginate_by_spec.return_value = {
        "total": 1,
        "limit": None,
        "offset": None,
        "items": [s.dict() for s in sales],
    }
    handler = GetAllSalesQueryHandler(repo, _customer_repo())

    query = GetAllSalesQuery(customer_id=10)
    result = handler.handle(query)

    _assert_lists(repo, [_make_sale(customer_id=10)], [_make_sale(customer_id=20)])
    assert len(result["items"]) == 1
    assert result["items"][0]["customer_id"] == 10
    assert result["total"] == 1


def test_get_all_sales_with_status_filter():
    """Test filtrar ventas por estado"""
    sales = [_make_sale(id=1, status=SaleStatus.CONFIRMED)]
    repo = _mock_repo(entities=sales)
    repo.paginate_by_spec.return_value = {
        "total": 1,
        "limit": None,
        "offset": None,
        "items": [s.dict() for s in sales],
    }
    handler = GetAllSalesQueryHandler(repo, _customer_repo())

    query = GetAllSalesQuery(status="CONFIRMED")
    result = handler.handle(query)

    _assert_lists(
        repo,
        [_make_sale(status=SaleStatus.CONFIRMED)],
        [_make_sale(status=SaleStatus.DRAFT)],
    )
    assert len(result["items"]) == 1
    assert result["total"] == 1


def test_get_all_sales_with_pagination():
    """Test paginacion de ventas"""
    sales = [_make_sale(id=i) for i in range(1, 6)]
    repo = _mock_repo(entities=sales)
    repo.paginate_by_spec.return_value = {
        "total": 10,
        "limit": 5,
        "offset": 0,
        "items": [s.dict() for s in sales],
    }
    handler = GetAllSalesQueryHandler(repo, _customer_repo())

    query = GetAllSalesQuery(limit=5, offset=0)
    result = handler.handle(query)

    assert _listing(repo) == {"limit": 5, "offset": 0}
    assert len(result["items"]) == 5
    assert result["total"] == 10


def test_get_all_sales_empty():
    """Test obtener ventas cuando no hay ninguna"""
    repo = _mock_repo(entities=[])
    repo.paginate_by_spec.return_value = {
        "total": 0,
        "limit": None,
        "offset": None,
        "items": [],
    }
    handler = GetAllSalesQueryHandler(repo, _customer_repo())

    query = GetAllSalesQuery()
    result = handler.handle(query)

    assert _listing(repo) == {"limit": None, "offset": None}
    assert len(result["items"]) == 0
    assert result["total"] == 0


def test_get_sale_by_id_query_handler():
    """Test obtener una venta por ID"""
    sale = _make_sale(id=1, customer_id=10)
    repo = _mock_repo(entity=sale)
    handler = GetSaleByIdQueryHandler(repo, _customer_repo())

    query = GetSaleByIdQuery(sale_id=1)
    result = handler.handle(query)

    repo.get_by_id.assert_called_once_with(1)
    assert result is not None
    assert result["id"] == 1
    assert result["customer_id"] == 10


def test_get_all_sales_adds_customer_name():
    sales = [
        _make_sale(id=1, customer_id=10),
        _make_sale(id=2, customer_id=None, is_final_consumer=True),
    ]
    repo = MagicMock()
    repo.paginate_by_spec.return_value = {
        "total": 2,
        "limit": None,
        "offset": None,
        "items": [sale.dict() for sale in sales],
    }
    customers = _customer_repo(Customer(id=10, name="Ana Pérez", tax_id="0102030405"))
    handler = GetAllSalesQueryHandler(repo, customers)

    result = handler.handle(GetAllSalesQuery())

    assert [s["customer_name"] for s in result["items"]] == ["Ana Pérez", None]


def test_get_sale_by_id_adds_customer_name():
    repo = _mock_repo(entity=_make_sale(id=1, customer_id=10))
    customers = _customer_repo(Customer(id=10, name="Ana Pérez", tax_id="0102030405"))
    handler = GetSaleByIdQueryHandler(repo, customers)

    result = handler.handle(GetSaleByIdQuery(sale_id=1))

    assert result["customer_name"] == "Ana Pérez"


def test_get_sale_by_id_final_consumer_has_no_customer_name():
    repo = _mock_repo(entity=_make_sale(id=1, customer_id=None))
    customers = _customer_repo()
    handler = GetSaleByIdQueryHandler(repo, customers)

    result = handler.handle(GetSaleByIdQuery(sale_id=1))

    assert result["customer_name"] is None
    customers.get_by_id.assert_not_called()


def test_get_sale_by_id_not_found():
    """Test obtener una venta que no existe lanza NotFoundError"""
    repo = _mock_repo()
    repo.get_by_id.return_value = None
    handler = GetSaleByIdQueryHandler(repo, _customer_repo())

    with pytest.raises(NotFoundError):
        handler.handle(GetSaleByIdQuery(sale_id=999))


def test_get_sale_items_query_handler():
    """Test obtener items de una venta"""
    items = [
        _make_sale_item(id=1, product_id=100, quantity=10),
        _make_sale_item(id=2, product_id=200, quantity=5),
    ]
    repo = _mock_repo(entities=items)
    handler = GetSaleItemsQueryHandler(repo, MagicMock(), MagicMock())

    query = GetSaleItemsQuery(sale_id=1)
    result = handler.handle(query)

    repo.filter_by.assert_called_once_with(sale_id=1)
    assert len(result) == 2
    assert result[0]["product_id"] == 100
    assert result[1]["product_id"] == 200


def test_get_sale_items_empty():
    """Test obtener items de una venta sin items"""
    repo = _mock_repo(entities=[])
    handler = GetSaleItemsQueryHandler(repo, MagicMock(), MagicMock())

    query = GetSaleItemsQuery(sale_id=1)
    result = handler.handle(query)

    assert len(result) == 0


def test_get_sale_payments_query_handler():
    """Test obtener pagos de una venta"""
    payments = [
        _make_payment(id=1, amount=Decimal("500.00")),
        _make_payment(id=2, amount=Decimal("300.00")),
    ]
    repo = _mock_repo(entities=payments)
    handler = GetSalePaymentsQueryHandler(repo)

    query = GetSalePaymentsQuery(sale_id=1)
    result = handler.handle(query)

    repo.filter_by.assert_called_once_with(sale_id=1)
    assert len(result) == 2
    assert result[0]["amount"] == Decimal("500.00")
    assert result[1]["amount"] == Decimal("300.00")


def test_get_sale_payments_empty():
    """Test obtener pagos de una venta sin pagos"""
    repo = _mock_repo(entities=[])
    handler = GetSalePaymentsQueryHandler(repo)

    query = GetSalePaymentsQuery(sale_id=1)
    result = handler.handle(query)

    assert len(result) == 0


def test_get_all_sales_multiple_filters():
    """Test filtrar ventas con multiples criterios"""
    sales = [_make_sale(id=1, customer_id=10, status=SaleStatus.CONFIRMED)]
    repo = _mock_repo(entities=sales)
    repo.paginate_by_spec.return_value = {
        "total": 1,
        "limit": 10,
        "offset": None,
        "items": [s.dict() for s in sales],
    }
    handler = GetAllSalesQueryHandler(repo, _customer_repo())

    query = GetAllSalesQuery(customer_id=10, status="CONFIRMED", limit=10)
    handler.handle(query)

    # Verificar que se aplicaron los filtros
    _assert_lists(
        repo,
        [_make_sale(customer_id=10, status=SaleStatus.CONFIRMED)],
        [
            _make_sale(customer_id=20, status=SaleStatus.CONFIRMED),
            _make_sale(customer_id=10, status=SaleStatus.DRAFT),
        ],
    )
    assert _listing(repo)["limit"] == 10


def _list_sales(**query) -> MagicMock:
    repo = _mock_repo()
    repo.paginate_by_spec.return_value = {"total": 0, "items": []}
    GetAllSalesQueryHandler(repo, _customer_repo()).handle(GetAllSalesQuery(**query))
    return repo


_NORTH, _SOUTH, _OLD = (
    _make_sale(id=n, branch_id=branch) for n, branch in ((1, 1), (2, 2), (3, None))
)


def test_the_list_only_has_the_branches_the_user_may_enter():
    """Como los turnos: una venta sin sucursal solo la ve quien entra a todas"""
    _assert_lists(_list_sales(branch_ids=frozenset({1})), [_NORTH], [_SOUTH, _OLD])
    _assert_lists(_list_sales(), [_NORTH, _SOUTH, _OLD], [])
    _assert_lists(_list_sales(branch_id=2), [_SOUTH], [_NORTH, _OLD])


def test_the_list_refuses_a_branch_the_user_may_not_enter():
    with pytest.raises(BranchAccessDeniedError):
        _list_sales(branch_id=2, branch_ids=frozenset({1}))


def test_the_list_filters_by_invoice_status():
    _assert_lists(
        _list_sales(invoice_status="REJECTED"),
        [_make_sale(invoice_status=InvoiceStatus.REJECTED)],
        [_make_sale(invoice_status=InvoiceStatus.PENDING), _make_sale()],
    )


@pytest.mark.parametrize(
    ("branch_id", "branch_ids", "seen"),
    [
        (1, None, True),
        (None, None, True),
        (1, frozenset({1}), True),
        (2, frozenset({1}), False),
        (None, frozenset({1}), False),
    ],
)
def test_a_sale_of_another_branch_is_not_found(branch_id, branch_ids, seen):
    scope = SaleBranchScope(_mock_repo(entity=_make_sale(branch_id=branch_id)))

    if seen:
        scope.ensure(1, branch_ids)
    else:
        with pytest.raises(NotFoundError, match="Sale with id 1 not found"):
            scope.ensure(1, branch_ids)
