from dataclasses import dataclass

from wireup import injectable

from src.catalog.product.app.repositories import CategoryRepository
from src.catalog.product.domain.specifications import CategoryBySearchTerm
from src.shared.app.queries import Query, QueryHandler
from src.shared.domain.exceptions import NotFoundError
from src.shared.domain.specifications import MatchAll


@dataclass
class GetAllCategoriesQuery(Query):
    # In the name, whatever its case (QA FQA-H-37)
    search: str | None = None
    limit: int | None = None
    offset: int | None = None


@injectable(lifetime="scoped")
class GetAllCategoriesQueryHandler(QueryHandler[GetAllCategoriesQuery, dict]):
    """By name, as a select shows them"""

    def __init__(self, repo: CategoryRepository):
        self.repo = repo

    def _handle(self, query: GetAllCategoriesQuery) -> dict:
        spec = CategoryBySearchTerm(query.search) if query.search else MatchAll()
        return self.repo.paginate_by_spec(
            spec, limit=query.limit, offset=query.offset, order_by="name"
        )


@dataclass
class GetCategoryByIdQuery(Query):
    category_id: int


@injectable(lifetime="scoped")
class GetCategoryByIdQueryHandler(QueryHandler[GetCategoryByIdQuery, dict]):
    def __init__(self, repo: CategoryRepository):
        self.repo = repo

    def _handle(self, query: GetCategoryByIdQuery) -> dict:
        category = self.repo.get_by_id(query.category_id)
        if category is None:
            raise NotFoundError(f"Category with id {query.category_id} not found")
        return category.dict()
