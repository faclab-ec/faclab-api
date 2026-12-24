from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import IntegrityError

from src.shared.domain.entities import Entity
from src.shared.domain.exceptions import (
    AlreadyExistsError,
    RecordInUseError,
    ReferencedRecordNotFoundError,
)
from src.shared.infra.repositories import SqlAlchemyRepository


@dataclass
class FakeEntity(Entity):
    name: str = ""
    id: int | None = None


class NameTakenError(AlreadyExistsError):
    error_code = "NAME_ALREADY_EXISTS"

    def __init__(self):
        super().__init__("name already taken")


class FakeRepo(SqlAlchemyRepository[FakeEntity]):
    __model__ = MagicMock
    __unique_errors__ = {"fakes_name_key": NameTakenError}


def _make_repo():
    session = MagicMock()
    mapper = MagicMock()
    mapper.to_dict.return_value = {"name": "test"}
    mapper.to_entity.return_value = FakeEntity(id=1, name="test")
    repo = FakeRepo(session, mapper)
    return repo, session, mapper


def test_save_always_flushes():
    repo, session, _ = _make_repo()
    repo._save()
    session.flush.assert_called_once()
    session.commit.assert_not_called()


def test_create_flushes():
    repo, session, _ = _make_repo()
    entity = FakeEntity(name="test")
    repo.create(entity)
    session.flush.assert_called_once()
    session.commit.assert_not_called()


def test_update_flushes():
    repo, session, _ = _make_repo()
    model = MagicMock()
    session.get.return_value = model
    entity = FakeEntity(id=1, name="updated")
    repo.update(entity)
    session.flush.assert_called_once()
    session.commit.assert_not_called()


def test_delete_flushes():
    repo, session, _ = _make_repo()
    model = MagicMock()
    session.get.return_value = model
    repo.delete(1)
    session.flush.assert_called_once()
    session.commit.assert_not_called()


def _violation(
    constraint: str,
    message: str = "duplicate key value violates unique constraint",
    pgcode: str | None = "23505",
) -> IntegrityError:
    orig = Exception(message)
    orig.diag = SimpleNamespace(constraint_name=constraint)  # ty: ignore[unresolved-attribute]
    orig.pgcode = pgcode  # ty: ignore[unresolved-attribute]
    return IntegrityError(statement="INSERT ...", params={}, orig=orig)


def _foreign_key_violation() -> IntegrityError:
    return _violation(
        "fk_fakes_owner",
        'update or delete on table "owners" violates foreign key constraint',
        "23503",
    )


def test_known_unique_violation_becomes_its_domain_error():
    repo, session, _ = _make_repo()
    session.flush.side_effect = _violation("fakes_name_key")

    with pytest.raises(NameTakenError):
        repo.create(FakeEntity(name="test"))


def test_another_unique_violation_becomes_a_generic_already_exists():
    """QA FQA-H-39: the handler gets a domain error, not the driver's"""
    repo, session, _ = _make_repo()
    session.flush.side_effect = _violation("some_other_key")

    with pytest.raises(AlreadyExistsError) as error:
        repo.create(FakeEntity(name="test"))

    assert error.value.error_code == "ALREADY_EXISTS"


def test_deleting_a_record_others_point_to_is_record_in_use():
    repo, session, _ = _make_repo()
    session.flush.side_effect = _foreign_key_violation()

    with pytest.raises(RecordInUseError) as error:
        repo.delete(1)

    assert error.value.error_code == "RECORD_IN_USE"


def test_writing_a_reference_to_a_missing_record_is_reference_not_found():
    repo, session, _ = _make_repo()
    session.flush.side_effect = _violation(
        "fk_fakes_owner",
        'insert or update on table "fakes" violates foreign key constraint',
        "23503",
    )

    with pytest.raises(ReferencedRecordNotFoundError) as error:
        repo.create(FakeEntity(name="test"))

    assert error.value.error_code == "REFERENCE_NOT_FOUND"


def test_a_sqlite_foreign_key_violation_is_translated_too():
    repo, session, _ = _make_repo()
    session.flush.side_effect = _violation(
        "", "FOREIGN KEY constraint failed", pgcode=None
    )

    with pytest.raises(RecordInUseError):
        repo.delete(1)


def test_other_integrity_errors_propagate():
    repo, session, _ = _make_repo()
    session.flush.side_effect = _violation(
        "ck_fakes_positive",
        'new row for relation "fakes" violates check constraint',
        "23514",
    )

    with pytest.raises(IntegrityError):
        repo.create(FakeEntity(name="test"))


def test_a_translated_violation_logs_its_constraint_but_not_the_row(json_logs):
    repo, session, _ = _make_repo()
    session.flush.side_effect = _foreign_key_violation()

    with pytest.raises(RecordInUseError):
        repo.delete(1)

    [event] = json_logs.event("integrity_error_translated")
    assert event["error_code"] == "RECORD_IN_USE"
    assert event["constraint"] == "fk_fakes_owner"
    assert not any("violates" in str(line) for line in json_logs())


def test_first_for_update_locks_the_row():
    repo, session, _ = _make_repo()

    repo.first_for_update()

    session.query.return_value.filter.return_value.with_for_update.assert_called_once()
