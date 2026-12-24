from src.shared.domain.specifications import Specification, contains_pattern


class UnitOfMeasureIsActive(Specification):
    def __init__(self, is_active: bool):
        self.is_active = is_active

    def is_satisfied_by(self, candidate) -> bool:
        return candidate.is_active == self.is_active

    def to_query_criteria(self):
        from src.catalog.uom.infra.models import UnitOfMeasureModel

        return [UnitOfMeasureModel.is_active.is_(self.is_active)]


class UnitOfMeasureBySearchTerm(Specification):
    """Unidades cuyo nombre o símbolo contiene el término, sin mayúsculas (el
    selector del producto busca en el servidor, QA FQA-H-37)"""

    def __init__(self, term: str):
        self.term = term

    def is_satisfied_by(self, candidate) -> bool:
        term = self.term.lower()
        return term in candidate.name.lower() or term in candidate.symbol.lower()

    def to_query_criteria(self):
        from sqlalchemy import or_

        from src.catalog.uom.infra.models import UnitOfMeasureModel

        pattern = contains_pattern(self.term)
        return [
            or_(
                UnitOfMeasureModel.name.ilike(pattern, escape="\\"),
                UnitOfMeasureModel.symbol.ilike(pattern, escape="\\"),
            )
        ]
