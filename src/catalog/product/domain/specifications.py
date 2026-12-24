from src.shared.domain.specifications import Specification, contains_pattern


class ProductInCategory(Specification):
    def __init__(self, category_id: int):
        self.category_id = category_id

    def is_satisfied_by(self, candidate) -> bool:
        return candidate.category_id == self.category_id

    def to_query_criteria(self):
        from src.catalog.product.infra.models import ProductModel

        return [ProductModel.category_id == self.category_id]


class ProductByActiveStatus(Specification):
    """Los activos (o los inactivos): el punto de venta solo ofrece activos (QA
    FQA-H-45)"""

    def __init__(self, is_active: bool = True):
        self.is_active = is_active

    def is_satisfied_by(self, candidate) -> bool:
        return candidate.is_active == self.is_active

    def to_query_criteria(self):
        from src.catalog.product.infra.models import ProductModel

        return [ProductModel.is_active.is_(self.is_active)]


class ProductByName(Specification):
    def __init__(self, name_pattern: str):
        self.name_pattern = name_pattern

    def is_satisfied_by(self, candidate) -> bool:
        return self.name_pattern.lower() in candidate.name.lower()

    def to_query_criteria(self):
        from src.catalog.product.infra.models import ProductModel

        return [ProductModel.name.ilike(f"%{self.name_pattern}%")]


class CategoryBySearchTerm(Specification):
    """Categorías cuyo nombre contiene el término, sin mayúsculas (el selector del
    producto busca en el servidor, QA FQA-H-37)"""

    def __init__(self, term: str):
        self.term = term

    def is_satisfied_by(self, candidate) -> bool:
        return self.term.lower() in candidate.name.lower()

    def to_query_criteria(self):
        from src.catalog.product.infra.models import CategoryModel

        return [CategoryModel.name.ilike(contains_pattern(self.term), escape="\\")]


class ProductBySku(Specification):
    """The product with this SKU whatever its case, as the unique index compares
    it (QA FQA-H-42)"""

    def __init__(self, sku: str):
        self.sku = sku.strip().lower()

    def is_satisfied_by(self, candidate) -> bool:
        return candidate.sku.strip().lower() == self.sku

    def to_query_criteria(self):
        from sqlalchemy import func

        from src.catalog.product.infra.models import ProductModel

        return [func.lower(ProductModel.sku) == self.sku]


class ProductBySearchTerm(Specification):
    """Productos cuyo nombre o SKU contiene el término, o con una presentación
    activa de ese código de barras (S5.2: los códigos viven en las presentaciones;
    en memoria solo se comparan nombre y SKU)"""

    def __init__(self, term: str):
        self.term = term

    def is_satisfied_by(self, candidate) -> bool:
        term = self.term.lower()
        return term in candidate.sku.lower() or term in candidate.name.lower()

    def to_query_criteria(self):
        from sqlalchemy import and_, exists, or_

        from src.catalog.product.infra.models import (
            ProductModel,
            ProductPresentationModel,
        )
        from src.shared.infra.tenant import tenant_criteria

        pattern = contains_pattern(self.term)
        by_barcode = exists().where(
            and_(
                ProductPresentationModel.product_id == ProductModel.id,
                ProductPresentationModel.barcode == self.term,
                ProductPresentationModel.is_active.is_(True),
                *tenant_criteria(ProductPresentationModel),
            )
        )
        return [
            or_(
                ProductModel.sku.ilike(pattern, escape="\\"),
                ProductModel.name.ilike(pattern, escape="\\"),
                by_barcode,
            )
        ]
