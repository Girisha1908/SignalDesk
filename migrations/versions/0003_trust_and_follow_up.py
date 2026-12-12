"""Quote verification, revenue weighting, server-side de-duplication,
shipped emails and the inbox queue.

Revision ID: 0003_trust_and_follow_up
Revises: 0002_signal_categories
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_trust_and_follow_up"
down_revision = "0002_signal_categories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- Feature 1: quote verification --------------------------------------
    op.add_column("sources", sa.Column("body", sa.Text, nullable=True))
    op.add_column("sources", sa.Column("body_hash", sa.String(64), nullable=True))
    op.add_column("signals", sa.Column("quote_status", sa.String(20), nullable=False, server_default="not_found"))
    op.add_column("signals", sa.Column("quote_score", sa.Float, nullable=False, server_default="0"))
    op.create_check_constraint("ck_quote_status_allowed", "signals",
                               "quote_status IN ('verified', 'close_match', 'not_found')")

    # ---- Feature 2: revenue weighting ---------------------------------------
    op.add_column("workspaces", sa.Column("currency", sa.String(3), nullable=False, server_default="INR"))
    op.add_column("accounts", sa.Column("arr", sa.Integer, nullable=True))

    # ---- Feature 3: server-side de-duplication --------------------------------
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_index("ix_feature_requests_title_trgm", "feature_requests", ["title"],
                    postgresql_using="gin", postgresql_ops={"title": "gin_trgm_ops"})

    # ---- Feature 4: "shipped" emails ------------------------------------------
    op.create_table(
        "account_contacts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("workspace_id", sa.Integer, sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("notify", sa.Boolean, nullable=False, server_default="true"),
    )
    op.create_table(
        "outbox_emails",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("workspace_id", sa.Integer, sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("request_id", sa.Integer, sa.ForeignKey("feature_requests.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("contact_id", sa.Integer, sa.ForeignKey("account_contacts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("to_email", sa.String(320), nullable=False),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("body_text", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("kind IN ('planned', 'shipped')", name="ck_kind_allowed"),
        sa.CheckConstraint("status IN ('queued', 'sent', 'logged', 'failed')", name="ck_status_allowed"),
        sa.UniqueConstraint("request_id", "contact_id", "kind", name="uq_outbox_request_contact_kind"),
    )

    # ---- Feature 5: inbox queue -------------------------------------------------
    op.add_column("workspaces", sa.Column("inbound_token_hash", sa.String(64), nullable=True))
    op.create_unique_constraint("workspaces_inbound_token_hash_key", "workspaces", ["inbound_token_hash"])
    op.create_table(
        "inbox_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("workspace_id", sa.Integer, sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id", ondelete="SET NULL")),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, index=True),
        sa.Column("processed_source_id", sa.Integer, sa.ForeignKey("sources.id", ondelete="SET NULL")),
        sa.Column("created_by", sa.String(50), nullable=False),
        sa.CheckConstraint("kind IN ('call', 'transcript', 'email', 'other')", name="ck_kind_allowed"),
        sa.CheckConstraint("status IN ('unprocessed', 'processed', 'ignored')", name="ck_status_allowed"),
    )


def downgrade() -> None:
    op.drop_table("inbox_items")
    op.drop_constraint("workspaces_inbound_token_hash_key", "workspaces", type_="unique")
    op.drop_column("workspaces", "inbound_token_hash")
    op.drop_table("outbox_emails")
    op.drop_table("account_contacts")
    op.drop_index("ix_feature_requests_title_trgm", table_name="feature_requests")
    op.drop_column("accounts", "arr")
    op.drop_column("workspaces", "currency")
    op.drop_constraint("ck_quote_status_allowed", "signals", type_="check")
    op.drop_column("signals", "quote_score")
    op.drop_column("signals", "quote_status")
    op.drop_column("sources", "body_hash")
    op.drop_column("sources", "body")
