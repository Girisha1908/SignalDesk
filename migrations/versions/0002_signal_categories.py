"""Per-workspace signal categories, and signals.category_id.

Revision ID: 0002_signal_categories
Revises: 0001_initial
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_signal_categories"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signal_categories",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("workspace_id", sa.Integer, sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("applies_to", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_by", sa.String(50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("applies_to IN ('opportunity', 'risk', 'both')", name="ck_applies_to_allowed"),
        sa.CheckConstraint("status IN ('active', 'suggested', 'archived')", name="ck_status_allowed"),
    )
    # Unique per workspace, ignoring case.
    op.create_index(
        "uq_signal_categories_workspace_lower_name",
        "signal_categories",
        ["workspace_id", sa.text("lower(name)")],
        unique=True,
    )
    op.add_column(
        "signals",
        sa.Column("category_id", sa.Integer,
                  sa.ForeignKey("signal_categories.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_signals_category_id", "signals", ["category_id"])


def downgrade() -> None:
    op.drop_index("ix_signals_category_id", table_name="signals")
    op.drop_column("signals", "category_id")
    op.drop_index("uq_signal_categories_workspace_lower_name", table_name="signal_categories")
    op.drop_table("signal_categories")
