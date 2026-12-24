from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import update
from sqlalchemy.orm import Session
from wireup import injectable

from src.catalog.product.app.repositories import (
    CategoryRepository,
    ProductPresentationRepository,
    ProductRepository,
)
from src.catalog.product.domain.entities import Category, Product, ProductPresentation
from src.catalog.product.domain.exceptions import (
    CategoryNameAlreadyExistsError,
    ProductBarcodeAlreadyExistsError,
    ProductPresentationNameAlreadyExistsError,
    ProductSkuAlreadyExistsError,
)
from src.catalog.product.infra.mappers import (
    CategoryMapper,
    ProductMapper,
    ProductPresentationMapper,
)
from src.catalog.product.infra.models import (
    CategoryModel,
    ProductModel,
    ProductPresentationModel,
)
from src.shared.infra.repositories import SqlAlchemyRepository
from src.shared.infra.tenant import tenant_criteria


@injectable(lifetime="scoped", as_type=CategoryRepository)
class SqlAlchemyCategoryRepository(SqlAlchemyRepository[Category], CategoryRepository):
    __model__ = CategoryModel
    __unique_errors__ = {"uq_categories_tenant_name": CategoryNameAlreadyExistsError}

    def __init__(self, session: Session, mapper: CategoryMapper):
        super().__init__(session, mapper)


@injectable(lifetime="scoped", as_type=ProductRepository)
class SqlAlchemyProductRepository(SqlAlchemyRepository[Product], ProductRepository):
    __model__ = ProductModel
    __unique_errors__ = {
        "uq_products_tenant_sku": ProductSkuAlreadyExistsError,
    }

    def __init__(self, session: Session, mapper: ProductMapper):
        super().__init__(session, mapper)


@injectable(lifetime="scoped", as_type=ProductPresentationRepository)
class SqlAlchemyProductPresentationRepository(
    SqlAlchemyRepository[ProductPresentation], ProductPresentationRepository
):
    __model__ = ProductPresentationModel
    __unique_errors__ = {
        "uq_product_presentations_tenant_barcode": ProductBarcodeAlreadyExistsError,
        "uq_product_presentations_tenant_product_name": (
            ProductPresentationNameAlreadyExistsError
        ),
    }

    def __init__(self, session: Session, mapper: ProductPresentationMapper):
        super().__init__(session, mapper)

    # A product's presentations are part of it in the public API (S6.3): every
    # write of one marks its product as updated, so `updatedSince` returns it

    def create(self, entity: ProductPresentation) -> ProductPresentation:
        created = super().create(entity)
        self._touch_product(created.product_id)
        return created

    def update(self, entity: ProductPresentation) -> ProductPresentation:
        updated = super().update(entity)
        self._touch_product(updated.product_id)
        return updated

    def delete(self, id: int) -> None:
        presentation = self.get_by_id(id)
        super().delete(id)
        if presentation is not None:
            self._touch_product(presentation.product_id)

    def _touch_product(self, product_id: int) -> None:
        self.session.execute(
            update(ProductModel)
            .where(*tenant_criteria(ProductModel), ProductModel.id == product_id)
            .values(updated_at=datetime.now())
        )

    def for_products(self, product_ids: Iterable[int]) -> list[ProductPresentation]:
        ids = set(product_ids)
        if not ids:
            return []
        models = (
            self._query()
            .filter(ProductPresentationModel.product_id.in_(ids))
            .order_by(
                ProductPresentationModel.product_id,
                ProductPresentationModel.is_base.desc(),
                ProductPresentationModel.factor,
                ProductPresentationModel.id,
            )
            .all()
        )
        return [self.mapper.to_entity(model) for model in models]

    def base_of(self, product_id: int) -> ProductPresentation | None:
        return self.first(product_id=product_id, is_base=True)

    def by_barcode(self, barcode: str) -> ProductPresentation | None:
        return self.first(barcode=barcode)
