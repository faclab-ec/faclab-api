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


BEFORE_CATALOG_CASE = "9b4e2d7c1a68"
CATALOG_TENANT = "6f1c2b9e-0000-4000-8000-000000000001"


@pytest.fixture
def before_catalog_case(pg_engine):
    """The database before category names and SKUs stopped depending on their
    case (FQA-H-34, FQA-H-42), with a company and a unit"""
    down = _alembic("downgrade", BEFORE_CATALOG_CASE)
    assert down.returncode == 0, down.stderr
    with pg_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tenants (id, ruc, legal_name, status, created_at) "
                "VALUES (:id, '1790000000001', 'Ferretería', 'active', now())"
            ),
            {"id": CATALOG_TENANT},
        )
        connection.execute(
            text(
                "INSERT INTO units_of_measure "
                "(id, tenant_id, name, symbol, is_active, decimals) "
                "VALUES (1, :tenant, 'Unidad', 'und', true, 0)"
            ),
            {"tenant": CATALOG_TENANT},
        )
    yield
    with pg_engine.begin() as connection:
        for table in ("products", "categories", "units_of_measure", "tenants"):
            connection.execute(text(f"DELETE FROM {table}"))  # noqa: S608
    up = _alembic("upgrade", "head")
    assert up.returncode == 0, up.stderr


def _insert_categories(pg_engine, *rows: tuple[int, str]) -> None:
    with pg_engine.begin() as connection:
        for id, name in rows:
            connection.execute(
                text(
                    "INSERT INTO categories (id, tenant_id, name) "
                    "VALUES (:id, :tenant, :name)"
                ),
                {"id": id, "tenant": CATALOG_TENANT, "name": name},
            )


def _insert_products(pg_engine, *rows: tuple[int, str]) -> None:
    with pg_engine.begin() as connection:
        for id, sku in rows:
            connection.execute(
                text(
                    "INSERT INTO products (id, tenant_id, name, sku, tax_code, "
                    "is_active, is_service, min_stock, reorder_point, created_at, "
                    "updated_at, unit_of_measure_id) VALUES (:id, :tenant, 'P', "
                    ":sku, 'VAT_15', true, false, 0, 0, now(), now(), 1)"
                ),
                {"id": id, "tenant": CATALOG_TENANT, "sku": sku},
            )


def _column(pg_engine, table: str, column: str) -> list[str]:
    with pg_engine.connect() as connection:
        rows = connection.execute(
            text(f"SELECT {column} FROM {table} ORDER BY id")  # noqa: S608
        )
        return [row[0] for row in rows]


def test_existing_names_and_skus_lose_the_spaces_around_them(
    pg_engine, before_catalog_case
):
    _insert_categories(pg_engine, (901, " Agro "), (902, "Pinturas"))
    _insert_products(pg_engine, (901, "MART-16 "), (902, "mart-17"))

    up = _alembic("upgrade", "head")

    assert up.returncode == 0, up.stderr
    assert _column(pg_engine, "categories", "name") == ["Agro", "Pinturas"]
    # Kept as written, only without the spaces
    assert _column(pg_engine, "products", "sku") == ["MART-16", "mart-17"]


def test_names_and_skus_that_only_differ_in_case_stop_the_migration(
    pg_engine, before_catalog_case
):
    _insert_categories(pg_engine, (901, "Agro"), (902, "agro "), (903, "Pinturas"))
    _insert_products(pg_engine, (901, "MART-16"), (902, "mart-16"))

    up = _alembic("upgrade", "head")

    assert up.returncode != 0
    assert "categories 901, 902 are the same" in up.stderr
    assert "products 901, 902 are the same" in up.stderr
    assert "agro" not in up.stderr.lower() and "mart-16" not in up.stderr.lower()
    # Nothing was written
    assert _column(pg_engine, "categories", "name") == ["Agro", "agro ", "Pinturas"]
