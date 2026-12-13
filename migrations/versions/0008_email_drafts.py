"""Personal "planned" / "shipped" emails drafted by Claude through MCP
(save_email_drafts). Drafts only: a person reviews, edits and sends them.

Revision ID: 0008_email_drafts
Revises: 0007_contact_email_optional
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op

revision = "0008_email_drafts"
down_revision = "0007_contact_email_optional"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "email_drafts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.Integer(), sa.ForeignKey("feature_requests.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("contact_id", sa.Integer(), sa.ForeignKey("account_contacts.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("subject", sa.String(120), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(50), nullable=False),
        sa.Column("edited_by", sa.String(50), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('planned', 'shipped')", name="ck_kind_allowed"),
    )
    op.create_index("ix_email_drafts_workspace_id", "email_drafts", ["workspace_id"])
    op.create_index("ix_email_drafts_request_id", "email_drafts", ["request_id"])
    op.create_index("uq_email_draft_request_contact_kind", "email_drafts",
                    ["request_id", "contact_id", "kind"], unique=True)


def downgrade() -> None:
    op.drop_table("email_drafts")
