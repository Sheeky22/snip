"""Add click analytics records."""
from alembic import op
import sqlalchemy as sa

revision = "c24a8f7e91b2"
down_revision = "aa41d932c600"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "clicks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("link_id", sa.Uuid(), nullable=False),
        sa.Column("clicked_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("referrer", sa.String(), nullable=True),
        sa.Column("device", sa.String(), nullable=True),
        sa.Column("ip_hash", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["link_id"], ["links.link_id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_clicks_link_id", "clicks", ["link_id"])
    op.create_index("ix_clicks_ip_hash", "clicks", ["ip_hash"])


def downgrade() -> None:
    op.drop_index("ix_clicks_ip_hash", table_name="clicks")
    op.drop_index("ix_clicks_link_id", table_name="clicks")
    op.drop_table("clicks")
