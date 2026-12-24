from collections.abc import Iterator

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.catalog.product.infra.models import CategoryModel, ProductModel
from src.catalog.uom.infra.models import UnitOfMeasureModel
from src.inventory.location.infra.models import LocationModel
from src.inventory.movement.domain.constants import MovementType
from src.inventory.movement.infra.models import MovementModel
from src.inventory.stock.infra.models import StockModel
from src.inventory.warehouse.infra.models import WarehouseModel
from tests.conftest import TEST_TENANT_ID
from tests.sqlite import sqlite_session

_MODELS = (
    CategoryModel,
    UnitOfMeasureModel,
    ProductModel,
    WarehouseModel,
    LocationModel,
    MovementModel,
    StockModel,
)


@pytest.fixture
def session(in_tenant) -> Iterator[Session]:
    db = sqlite_session(_MODELS, foreign_keys=True)
    db.add(UnitOfMeasureModel(id=1, name="Unidad", symbol="und"))
    db.flush()
    db.add(ProductModel(id=1, name="Product A", sku="SKU-A", unit_of_measure_id=1))
    db.commit()
    yield db
    db.close()


def test_deleting_product_with_movements_is_rejected(session):
    session.add(MovementModel(product_id=1, quantity=10, type=MovementType.IN))
    session.add(StockModel(product_id=1, quantity=10))
    session.commit()

    session.delete(session.get(ProductModel, 1))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()

    assert session.query(MovementModel).count() == 1
    assert session.query(StockModel).count() == 1


def test_deleting_product_without_history_succeeds(session):
    session.delete(session.get(ProductModel, 1))
    session.commit()

    assert session.get(ProductModel, 1) is None


def test_a_category_with_products_is_not_deleted(session):
    """QA FQA-H-35: the foreign key backs up the command; the ORM no longer
    leaves the products without their category"""
    category = CategoryModel(id=1, name="Herramientas")
    session.add(category)
    session.flush()
    product = session.get(ProductModel, 1)
    product.category = category
    session.commit()

    session.delete(category)
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()

    product = session.get(ProductModel, 1)
    assert product.category_id == 1
    assert product.tenant_id == TEST_TENANT_ID


def test_category_names_are_unique_whatever_their_case(session):
    session.add(CategoryModel(name="Herramientas"))
    session.flush()

    session.add(CategoryModel(name="HERRAMIENTAS"))
    with pytest.raises(IntegrityError, match="UNIQUE"):
        session.flush()
    session.rollback()


def test_skus_are_unique_whatever_their_case(session):
    session.add(ProductModel(name="Martillo", sku="sku-a", unit_of_measure_id=1))
    with pytest.raises(IntegrityError, match="UNIQUE"):
        session.flush()
    session.rollback()
