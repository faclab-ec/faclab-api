"""user two factor

Second factor (S9.5): `user_two_factor` (one per user: the TOTP seed encrypted
with SECRET_ENCRYPTION_KEYS, when it was turned on, the step of the last code
accepted) and `user_recovery_codes` (the SHA-256 of each one-time recovery
code and when it was used). Platform tables, like `users`: no tenant, no
row-level security; faclab_app writes them at login, so its default privileges
stay. Users anonymized by the offboarding lose their rows. Its downgrade drops
them (every user goes back to the password alone).

Revision ID: 2e7ccc7acf6c
Revises: f1d6a4c8b207
Create Date: 2026-12-03 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2e7ccc7acf6c"
down_revision: str | None = "f1d6a4c8b207"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "user_two_factor",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("secret_ciphertext", sa.Text(), nullable=False),
        sa.Column("enabled_at", sa.DateTime(), nullable=True),
        sa.Column("last_used_step", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_table(
        "user_recovery_codes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "code_hash", name="uq_user_recovery_codes_hash"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("user_recovery_codes")
    op.drop_table("user_two_factor")
