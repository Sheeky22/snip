"""Add a creator-configured per-link click limit."""
from alembic import op
import sqlalchemy as sa


revision = "d7b8a9c1e4f2"
down_revision = "c24a8f7e91b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "links",
        sa.Column("max_clicks_per_min", sa.Integer(), server_default="5000", nullable=False),
    )
    op.create_check_constraint(
        "ck_links_max_clicks_per_min_positive",
        "links",
        "max_clicks_per_min > 0",
    )


def downgrade() -> None:
    op.drop_constraint("ck_links_max_clicks_per_min_positive", "links", type_="check")
    op.drop_column("links", "max_clicks_per_min")
