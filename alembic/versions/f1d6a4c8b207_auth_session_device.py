"""auth session device

Sessions and passwords (S9.4): `auth_sessions.user_agent` and `ip_address`,
where each session was opened from, so the user recognizes them in their
active sessions. Nullable: the sessions before it have none. Personal data:
deleted with the session (the worker's purge, the offboarding's
PURGE_ON_ANONYMIZE) and never exported. `auth_sessions` has no row-level
security (auth reads it across tenants). Its downgrade drops them.

Revision ID: f1d6a4c8b207
Revises: e6b2a9c4d715
Create Date: 2026-11-30 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1d6a4c8b207"
down_revision: str | None = "e6b2a9c4d715"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "auth_sessions", sa.Column("user_agent", sa.String(length=255), nullable=True)
    )
    op.add_column(
        "auth_sessions", sa.Column("ip_address", sa.String(length=45), nullable=True)
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("auth_sessions", "ip_address")
    op.drop_column("auth_sessions", "user_agent")
