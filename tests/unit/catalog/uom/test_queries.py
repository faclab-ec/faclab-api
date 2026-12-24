"""Unit tests for UnitOfMeasure query handlers."""

from typing import Any
from unittest.mock import Mock

import pytest

from src.catalog.uom.app.queries.get_uom import (
    GetAllUnitsOfMeasureQuery,
    GetAllUnitsOfMeasureQueryHandler,
    GetUnitOfMeasureByIdQuery,
    GetUnitOfMeasureByIdQueryHandler,
)
from src.catalog.uom.domain.entities import UnitOfMeasure
from src.shared.domain.exceptions import NotFoundError

# --- Helpers ---


def _make_uom(**overrides) -> UnitOfMeasure:
    defaults: dict[str, Any] = {
        "id": 1,
        "name": "Kilogram",
        "symbol": "kg",
        "description": "Unit of mass",
        "is_active": True,
    }
    defaults.update(overrides)
    return UnitOfMeasure(**defaults)


# --- GetAll ---


def _repo_with(uoms: list[UnitOfMeasure]) -> Mock:
    repo = Mock()
    repo.paginate_by_spec.return_value = {
        "total": len(uoms),
        "limit": None,
        "offset": None,
        "items": [u.dict() for u in uoms],
    }
    return repo


def test_get_all_uom_returns_all():
    uoms = [_make_uom(id=1), _make_uom(id=2, name="Liter", symbol="L")]
    repo = _repo_with(uoms)

    result = GetAllUnitsOfMeasureQueryHandler(repo).handle(GetAllUnitsOfMeasureQuery())

    assert [u["id"] for u in result["items"]] == [1, 2]
    assert result["total"] == 2
    spec = repo.paginate_by_spec.call_args.args[0]
    assert spec.to_query_criteria() == []


def test_get_all_uom_filters_by_is_active():
    repo = _repo_with([_make_uom(is_active=False, symbol="ar")])

    GetAllUnitsOfMeasureQueryHandler(repo).handle(
        GetAllUnitsOfMeasureQuery(is_active=False)
    )

    spec = repo.paginate_by_spec.call_args.args[0]
    assert spec.is_satisfied_by(_make_uom(is_active=False))
    assert not spec.is_satisfied_by(_make_uom(is_active=True))


@pytest.mark.parametrize(
    ("term", "found"), [("KILO", True), ("kg", True), ("metro", False)]
)
def test_get_all_uom_searches_the_name_and_the_symbol(term, found):
    """QA FQA-H-37: the product's unit select searches on the server"""
    repo = _repo_with([])

    GetAllUnitsOfMeasureQueryHandler(repo).handle(
        GetAllUnitsOfMeasureQuery(search=term)
    )

    spec = repo.paginate_by_spec.call_args.args[0]
    assert spec.is_satisfied_by(_make_uom(name="Kilogramo", symbol="kg")) is found


def test_get_all_uom_with_pagination():
    repo = _repo_with([_make_uom()])

    GetAllUnitsOfMeasureQueryHandler(repo).handle(
        GetAllUnitsOfMeasureQuery(limit=10, offset=20)
    )

    assert repo.paginate_by_spec.call_args.kwargs == {"limit": 10, "offset": 20}


# --- GetById ---


def test_get_uom_by_id_found():
    uom = _make_uom()
    repo = Mock()
    repo.get_by_id.return_value = uom
    handler = GetUnitOfMeasureByIdQueryHandler(repo)

    result = handler.handle(GetUnitOfMeasureByIdQuery(uom_id=1))

    assert result["id"] == 1
    assert result["name"] == "Kilogram"
    assert result["symbol"] == "kg"
    repo.get_by_id.assert_called_once_with(1)


def test_get_uom_by_id_not_found_raises():
    repo = Mock()
    repo.get_by_id.return_value = None
    handler = GetUnitOfMeasureByIdQueryHandler(repo)

    with pytest.raises(NotFoundError):
        handler.handle(GetUnitOfMeasureByIdQuery(uom_id=999))


def test_get_uom_by_id_returns_all_fields():
    uom = _make_uom(description="Unit of mass", is_active=False)
    repo = Mock()
    repo.get_by_id.return_value = uom
    handler = GetUnitOfMeasureByIdQueryHandler(repo)

    result = handler.handle(GetUnitOfMeasureByIdQuery(uom_id=1))

    assert result["description"] == "Unit of mass"
    assert result["is_active"] is False
