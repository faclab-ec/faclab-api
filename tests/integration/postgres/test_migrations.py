"""Alembic migrations against PostgreSQL."""

import subprocess
import sys

import pytest
from sqlalchemy import inspect, text

from tests.integration.postgres.support import ROOT


def _alembic(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_models_match_the_migrations(pg_engine):
    result = _alembic("check")

    assert result.returncode == 0, result.stdout + result.stderr


def test_the_baseline_goes_down_and_up_again(pg_engine):
    tables = set(inspect(pg_engine).get_table_names())

    down = _alembic("downgrade", "base")
    assert down.returncode == 0, down.stderr
    assert set(inspect(pg_engine).get_table_names()) == {"alembic_version"}

    up = _alembic("upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert set(inspect(pg_engine).get_table_names()) == tables


BEFORE_LOWERCASE = "2e7ccc7acf6c"


@pytest.fixture
def before_lowercase(pg_engine):
    """The database before the users' case stopped mattering (FQA-H-27)"""
    down = _alembic("downgrade", BEFORE_LOWERCASE)
    assert down.returncode == 0, down.stderr
    yield
    with pg_engine.begin() as connection:
        connection.execute(text("DELETE FROM users"))
    up = _alembic("upgrade", "head")
    assert up.returncode == 0, up.stderr


def _insert_users(pg_engine, *rows: tuple[int, str, str]) -> None:
    with pg_engine.begin() as connection:
        for id, username, email in rows:
            connection.execute(
                text(
                    "INSERT INTO users (id, username, email, password_hash, "
                    "is_active, must_change_password, created_at) "
                    "VALUES (:id, :username, :email, 'h', true, false, now())"
                ),
                {"id": id, "username": username, "email": email},
            )


def _users(pg_engine) -> list[tuple[str, str]]:
    with pg_engine.connect() as connection:
        rows = connection.execute(text("SELECT username, email FROM users ORDER BY id"))
        return [(row.username, row.email) for row in rows]


def test_existing_users_are_written_in_lowercase(pg_engine, before_lowercase):
    _insert_users(
        pg_engine, (901, "Ana", "Ana@Test.local"), (902, "luis", "luis@test.local")
    )

    up = _alembic("upgrade", "head")

    assert up.returncode == 0, up.stderr
    assert _users(pg_engine) == [
        ("ana", "ana@test.local"),
        ("luis", "luis@test.local"),
    ]


def test_users_that_only_differ_in_case_stop_the_migration(pg_engine, before_lowercase):
    rows = [(901, "cajero1", "uno@test.local"), (902, "Cajero1", "dos@test.local")]
    _insert_users(pg_engine, *rows)

    up = _alembic("upgrade", "head")

    assert up.returncode != 0
    assert "users 901, 902 have the same username" in up.stderr
    assert "test.local" not in up.stderr
    # Nothing was written
    assert _users(pg_engine) == [(username, email) for _, username, email in rows]
