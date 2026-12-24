from src.catalog.uom.app.repositories import UnitOfMeasureRepository
from src.catalog.uom.domain.entities import UnitOfMeasure

# The units most hardware stores use (QA FQA-H-33), with the decimals their
# quantities take. A box, a roll or a sack aren't units but presentations of
# one (a box of 100, a roll of 50 m)
DEFAULT_UNITS: tuple[tuple[str, str, int], ...] = (
    ("Unidad", "und", 0),
    ("Par", "par", 0),
    ("Juego", "jgo", 0),
    ("Metro", "m", 2),
    ("Metro cuadrado", "m2", 2),
    ("Metro cúbico", "m3", 2),
    ("Kilogramo", "kg", 3),
    ("Libra", "lb", 2),
    ("Litro", "L", 2),
    ("Galón", "gal", 2),
)


def ensure_default_units(units: UnitOfMeasureRepository) -> list[UnitOfMeasure]:
    """Creates the default units the company lacks, comparing symbols whatever
    their case; those it has stay as they are. Returns the ones created."""
    existing = {unit.symbol.strip().casefold() for unit in units.get_all()}
    return [
        units.create(UnitOfMeasure(name=name, symbol=symbol, decimals=decimals))
        for name, symbol, decimals in DEFAULT_UNITS
        if symbol.casefold() not in existing
    ]
