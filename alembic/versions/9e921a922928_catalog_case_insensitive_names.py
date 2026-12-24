"""catalog case insensitive names

A category's name and a product's SKU identify one record of the company
whatever their case (QA FQA-H-34, FQA-H-42): «Agro» was accepted next to
«agro», and «mart-16» next to «MART-16». Both are kept as written, without the
spaces around them (the existing ones lose them here), and two unique indexes
compare them in lowercase: `uq_categories_tenant_name` on (tenant_id,
lower(name)), as the imports already compared them, and
`uq_products_tenant_sku`, which stops being the exact constraint, on
(tenant_id, lower(sku)).

Two records of a company that only differ in case can't be merged here: the
migration stops before writing anything and names their ids, and one of them
is renamed (or deleted) by hand first. Its downgrade drops the category index
and puts back the exact SKU constraint; the names stay trimmed.

Revision ID: 9e921a922928
Revises: 9b4e2d7c1a68
Create Date: 2026-12-24 09:00:00.000000

"""

from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9e921a922928"
down_revision: str | None = "9b4e2d7c1a68"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

categories = sa.table(
    "categories",
    sa.column("id", sa.Integer),
    sa.column("tenant_id", sa.Uuid),
    sa.column("name", sa.String),
)
products = sa.table(
    "products",
    sa.column("id", sa.Integer),
    sa.column("tenant_id", sa.Uuid),
    sa.column("sku", sa.String),
)


def _on_postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


@contextmanager
def _every_tenant(*tables: str) -> Iterator[None]:
    """Reads and writes the rows of every tenant of these tables"""
    if _on_postgresql():
        for table in tables:
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    try:
        yield
    finally:
        if _on_postgresql():
            for table in tables:
                op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")


def _normalized(value: str) -> str:
    """As the unique indexes compare them"""
    return value.strip().lower()


def _repeated(
    rows: Sequence[sa.Row], value: Callable[[sa.Row], str], what: str
) -> list[str]:
    """Never prints the values: only the ids that share one in a company"""
    ids = defaultdict(list)
    for row in rows:
        ids[(row.tenant_id, _normalized(value(row)))].append(row.id)
    return [
        f"{what} {', '.join(map(str, same))}" for same in ids.values() if len(same) > 1
    ]


def upgrade() -> None:
    connection = op.get_bind()
    with _every_tenant("categories", "products"):
        category_rows = connection.execute(
            sa.select(
                categories.c.id, categories.c.tenant_id, categories.c.name
            ).order_by(categories.c.id)
        ).all()
        product_rows = connection.execute(
            sa.select(products.c.id, products.c.tenant_id, products.c.sku).order_by(
                products.c.id
            )
        ).all()
        problems = _repeated(
            category_rows, lambda row: row.name, "categories"
        ) + _repeated(product_rows, lambda row: row.sku, "products")
        if problems:
            raise RuntimeError(
                "Records of a company that only differ in case: "
                + "; ".join(f"{problem} are the same" for problem in problems)
                + ". Rename or delete one of each by hand and run the migration "
                "again"
            )
        connection.execute(
            sa.update(categories)
            .where(categories.c.name != sa.func.trim(categories.c.name))
            .values(name=sa.func.trim(categories.c.name))
        )
        connection.execute(
            sa.update(products)
            .where(products.c.sku != sa.func.trim(products.c.sku))
            .values(sku=sa.func.trim(products.c.sku))
        )

    op.create_index(
        "uq_categories_tenant_name",
        "categories",
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
    )
    op.drop_constraint("uq_products_tenant_sku", "products", type_="unique")
    op.create_index(
        "uq_products_tenant_sku",
        "products",
        ["tenant_id", sa.text("lower(sku)")],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_products_tenant_sku", table_name="products")
    op.create_unique_constraint(
        "uq_products_tenant_sku", "products", ["tenant_id", "sku"]
    )
    op.drop_index("uq_categories_tenant_name", table_name="categories")
