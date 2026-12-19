"""lowercase user identity

A username and an email identify the same person whatever their case (QA
FQA-H-27): `Cajero1` was accepted next to `cajero1`. Existing users and login
failures are rewritten without spaces around them and in lowercase, and two
CHECKs keep it so; the unique indexes stay as they are, now over values that
can only be written one way.

Two users that only differ in case can't be merged here: the migration stops
before writing anything and names their ids, and one of them is renamed by
hand first. Its downgrade drops the CHECKs; the values stay in lowercase.

Revision ID: 9b4e2d7c1a68
Revises: 2e7ccc7acf6c
Create Date: 2026-12-18 12:00:00.000000

"""

from collections import defaultdict
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9b4e2d7c1a68"
down_revision: str | None = "2e7ccc7acf6c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

users = sa.table(
    "users",
    sa.column("id", sa.Integer),
    sa.column("username", sa.String),
    sa.column("email", sa.String),
)
login_failures = sa.table("login_failures", sa.column("username", sa.String))


def _normalized(value: str) -> str:
    """As `normalize_identifier` did when this migration was written"""
    return value.strip().lower()


def _ensure_no_duplicates(rows: Sequence[sa.Row]) -> None:
    """Never prints the values: an email is personal data"""
    problems = []
    for field in ("username", "email"):
        ids = defaultdict(list)
        for row in rows:
            ids[_normalized(getattr(row, field))].append(row.id)
        problems += [
            f"users {', '.join(map(str, same))} have the same {field}"
            for same in ids.values()
            if len(same) > 1
        ]
    if problems:
        raise RuntimeError(
            "Users that only differ in case: " + "; ".join(problems) + ". "
            "Rename one of each by hand and run the migration again"
        )


def upgrade() -> None:
    connection = op.get_bind()
    rows = connection.execute(
        sa.select(users.c.id, users.c.username, users.c.email).order_by(users.c.id)
    ).all()
    _ensure_no_duplicates(rows)
    for row in rows:
        username, email = _normalized(row.username), _normalized(row.email)
        if (username, email) != (row.username, row.email):
            connection.execute(
                sa.update(users)
                .where(users.c.id == row.id)
                .values(username=username, email=email)
            )
    connection.execute(
        sa.update(login_failures).values(
            username=sa.func.lower(sa.func.trim(login_failures.c.username))
        )
    )
    op.create_check_constraint(
        "ck_users_username_lowercase", "users", "username = lower(username)"
    )
    op.create_check_constraint(
        "ck_users_email_lowercase", "users", "email = lower(email)"
    )


def downgrade() -> None:
    op.drop_constraint("ck_users_email_lowercase", "users", type_="check")
    op.drop_constraint("ck_users_username_lowercase", "users", type_="check")
