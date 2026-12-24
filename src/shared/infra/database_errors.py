"""What a database integrity error means, for the repositories that turn it
into a domain error and for the error middleware that answers the ones left."""

from enum import StrEnum

from sqlalchemy.exc import IntegrityError

UNIQUE_VIOLATION = "23505"
FOREIGN_KEY_VIOLATION = "23503"


class IntegrityViolation(StrEnum):
    UNIQUE = "unique"
    FOREIGN_KEY = "foreign_key"


def integrity_violation(exc: IntegrityError) -> IntegrityViolation | None:
    """A unique or a foreign key violation, by SQLSTATE or by the text of
    PostgreSQL or SQLite; None for any other (a CHECK, a NOT NULL)"""
    pgcode = getattr(exc.orig, "pgcode", None)
    text = str(exc.orig)
    if (
        pgcode == UNIQUE_VIOLATION
        or "violates unique constraint" in text
        or "UNIQUE constraint failed" in text
    ):
        return IntegrityViolation.UNIQUE
    if (
        pgcode == FOREIGN_KEY_VIOLATION
        or "violates foreign key constraint" in text
        or "FOREIGN KEY constraint failed" in text
    ):
        return IntegrityViolation.FOREIGN_KEY
    return None


def constraint_name(exc: IntegrityError) -> str:
    return getattr(getattr(exc.orig, "diag", None), "constraint_name", None) or ""


def database_error_fields(exc: IntegrityError) -> dict[str, str]:
    """What a log may say about a database error: its type, SQLSTATE and the
    name of the constraint, never the driver's message (it quotes values)."""
    fields = {"error_type": type(exc.orig).__name__}
    pgcode = getattr(exc.orig, "pgcode", None)
    if pgcode:
        fields["pgcode"] = pgcode
    constraint = constraint_name(exc)
    if constraint:
        fields["constraint"] = constraint
    return fields
