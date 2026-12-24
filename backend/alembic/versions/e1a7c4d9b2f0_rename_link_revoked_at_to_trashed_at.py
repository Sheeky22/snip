"""Rename link revocation state to trash state."""
from alembic import op
import sqlalchemy as sa


revision = "e1a7c4d9b2f0"
down_revision = "d7b8a9c1e4f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("links", "revoked_at", new_column_name="trashed_at")
    op.add_column("links", sa.Column("erase_scheduled_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("links", "erase_scheduled_at")
    op.alter_column("links", "trashed_at", new_column_name="revoked_at")
