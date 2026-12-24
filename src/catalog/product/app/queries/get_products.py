from dataclasses import dataclass

from wireup import injectable

from src.catalog.product.app.presentations import ProductPresentations
from src.catalog.product.app.quantities import ProductQuantities
from src.catalog.product.app.repositories import CategoryRepository, ProductRepository
from src.catalog.product.domain.specifications import (
    ProductByActiveStatus,
    ProductBySearchTerm,
    ProductInCategory,
)
from src.shared.app.queries import Query, QueryHandler
from src.shared.domain.exceptions import NotFoundError
from src.shared.domain.specifications import Specification, all_of


@dataclass
class GetAllProductsQuery(Query):
    category_id: int | None = None
    search: str | None = None
    # None: active and inactive
    is_active: bool | None = None
    limit: int | None = None
    offset: int | None = None


@injectable(lifetime="scoped")
class GetAllProductsQueryHandler(QueryHandler[GetAllProductsQuery, dict]):
    """The page's products with their unit, presentations and the name of their
    category, read for that page alone (QA FQA-H-37: the list doesn't depend on
    the first categories)"""

    def __init__(
        self,
        repo: ProductRepository,
        quantities: ProductQuantities,
        presentations: ProductPresentations,
        categories: CategoryRepository,
    ):
        self.repo = repo
        self.quantities = quantities
        self.presentations = presentations
        self.categories = categories

    def _handle(self, query: GetAllProductsQuery) -> dict:
        specs: list[Specification] = []
        if query.category_id is not None:
            specs.append(ProductInCategory(query.category_id))
        if query.search:
            specs.append(ProductBySearchTerm(query.search))
        if query.is_active is not None:
            specs.append(ProductByActiveStatus(query.is_active))
        page = self.repo.paginate_by_spec(
            all_of(specs), limit=query.limit, offset=query.offset
        )
        names = {
            category.id: category.name
            for category in self.categories.get_by_ids(
                p["category_id"] for p in page["items"] if p["category_id"]
            )
        }
        items = self.presentations.describe(self.quantities.describe(page["items"]))
        return {
            **page,
            "items": [
                {**item, "category_name": names.get(item["category_id"])}
                for item in items
            ],
        }


@dataclass
class GetProductByIdQuery(Query):
    product_id: int


@injectable(lifetime="scoped")
class GetProductByIdQueryHandler(QueryHandler[GetProductByIdQuery, dict]):
    def __init__(
        self,
        repo: ProductRepository,
        quantities: ProductQuantities,
        presentations: ProductPresentations,
    ):
        self.repo = repo
        self.quantities = quantities
        self.presentations = presentations

    def _handle(self, query: GetProductByIdQuery) -> dict:
        product = self.repo.get_by_id(query.product_id)
        if product is None:
            raise NotFoundError(f"Product with id {query.product_id} not found")
        [described] = self.presentations.describe(
            self.quantities.describe([product.dict()])
        )
        return described


@dataclass
class SearchProductsQuery(Query):
    """La búsqueda del punto de venta: solo productos activos (QA FQA-H-45)"""

    search_term: str
    limit: int | None = 20


@injectable(lifetime="scoped")
class SearchProductsQueryHandler(QueryHandler[SearchProductsQuery, list[dict]]):
    def __init__(
        self,
        repo: ProductRepository,
        quantities: ProductQuantities,
        presentations: ProductPresentations,
    ):
        self.repo = repo
        self.quantities = quantities
        self.presentations = presentations

    def _handle(self, query: SearchProductsQuery) -> list[dict]:
        spec = ProductBySearchTerm(query.search_term) & ProductByActiveStatus()
        products = self.repo.filter_by_spec(spec, limit=query.limit)
        return self.presentations.describe(
            self.quantities.describe([p.dict() for p in products])
        )


@dataclass
class GetProductByBarcodeQuery(Query):
    barcode: str


@injectable(lifetime="scoped")
class GetProductByBarcodeQueryHandler(QueryHandler[GetProductByBarcodeQuery, dict]):
    """El producto y la presentación de un código de barras escaneado (S5.2):
    ambos activos"""

    def __init__(
        self, quantities: ProductQuantities, presentations: ProductPresentations
    ):
        self.quantities = quantities
        self.presentations = presentations

    def _handle(self, query: GetProductByBarcodeQuery) -> dict:
        found = self.presentations.by_barcode(query.barcode)
        if found is None:
            raise NotFoundError(f"No product with barcode {query.barcode}")
        product, presentation = found
        described = self.presentations.describe(
            self.quantities.describe([product.dict()])
        )[0]
        view = next(p for p in described["presentations"] if p["id"] == presentation.id)
        return {"product": described, "presentation": view}


@dataclass
class GetProductPresentationsQuery(Query):
    product_id: int


@injectable(lifetime="scoped")
class GetProductPresentationsQueryHandler(
    QueryHandler[GetProductPresentationsQuery, list[dict]]
):
    """Las presentaciones del producto: la base primero y luego por factor"""

    def __init__(
        self,
        repo: ProductRepository,
        quantities: ProductQuantities,
        presentations: ProductPresentations,
    ):
        self.repo = repo
        self.quantities = quantities
        self.presentations = presentations

    def _handle(self, query: GetProductPresentationsQuery) -> list[dict]:
        product = self.repo.get_by_id(query.product_id)
        if product is None:
            raise NotFoundError(f"Product with id {query.product_id} not found")
        [described] = self.presentations.describe(
            self.quantities.describe([product.dict()])
        )
        return described["presentations"]
