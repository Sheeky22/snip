"""Add expiring read-only link shares."""
from alembic import op
import sqlalchemy as sa

revision = "aa41d932c600"
down_revision = "f10108d3c10c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "link_share",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("link_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("shared_by", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["link_id"], ["links.link_id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["shared_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("link_id", "user_id"),
    )
    op.create_index("ix_link_share_link_id", "link_share", ["link_id"])
    op.create_index("ix_link_share_user_id", "link_share", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_link_share_user_id", table_name="link_share")
    op.drop_index("ix_link_share_link_id", table_name="link_share")
    op.drop_table("link_share")
