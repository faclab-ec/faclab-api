from dataclasses import dataclass

from wireup import injectable

from src.catalog.uom.app.repositories import UnitOfMeasureRepository
from src.catalog.uom.domain.specifications import (
    UnitOfMeasureBySearchTerm,
    UnitOfMeasureIsActive,
)
from src.shared.app.queries import Query, QueryHandler
from src.shared.domain.exceptions import NotFoundError
from src.shared.domain.specifications import Specification, all_of


@dataclass
class GetAllUnitsOfMeasureQuery(Query):
    is_active: bool | None = None
    # In the name or the symbol (QA FQA-H-37)
    search: str | None = None
    limit: int | None = None
    offset: int | None = None


@injectable(lifetime="scoped")
class GetAllUnitsOfMeasureQueryHandler(QueryHandler[GetAllUnitsOfMeasureQuery, dict]):
    def __init__(self, repo: UnitOfMeasureRepository):
        self.repo = repo

    def _handle(self, query: GetAllUnitsOfMeasureQuery) -> dict:
        specs: list[Specification] = []
        if query.is_active is not None:
            specs.append(UnitOfMeasureIsActive(query.is_active))
        if query.search:
            specs.append(UnitOfMeasureBySearchTerm(query.search))
        return self.repo.paginate_by_spec(
            all_of(specs), limit=query.limit, offset=query.offset
        )


@dataclass
class GetUnitOfMeasureByIdQuery(Query):
    uom_id: int


@injectable(lifetime="scoped")
class GetUnitOfMeasureByIdQueryHandler(QueryHandler[GetUnitOfMeasureByIdQuery, dict]):
    def __init__(self, repo: UnitOfMeasureRepository):
        self.repo = repo

    def _handle(self, query: GetUnitOfMeasureByIdQuery) -> dict:
        uom = self.repo.get_by_id(query.uom_id)
        if uom is None:
            raise NotFoundError(f"Unit of measure with id {query.uom_id} not found")
        return uom.dict()
