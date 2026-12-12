"""Monday digest: the weekly summary email goes through the outbox.

- outbox_emails.kind gains "digest". A digest is not about one request or
  customer contact, so request_id and contact_id become nullable.
- outbox_emails.digest_week: the Monday (IST) of the digest's week. A partial
  unique index on (workspace_id, to_email, digest_week) for kind = 'digest'
  means nobody gets the same week's digest twice, however often the cron or
  "Send now" runs.

Revision ID: 0005_monday_digest
Revises: 0004_waiting_on_us
Create Date: 2026-12-12
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_monday_digest"
down_revision = "0004_waiting_on_us"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("outbox_emails", "request_id", existing_type=sa.Integer, nullable=True)
    op.alter_column("outbox_emails", "contact_id", existing_type=sa.Integer, nullable=True)
    op.add_column("outbox_emails", sa.Column("digest_week", sa.Date, nullable=True))
    op.drop_constraint("ck_kind_allowed", "outbox_emails", type_="check")
    op.create_check_constraint("ck_kind_allowed", "outbox_emails",
                               "kind IN ('planned', 'shipped', 'update', 'digest')")
    op.create_index("uq_outbox_digest_week", "outbox_emails", ["workspace_id", "to_email", "digest_week"],
                    unique=True, postgresql_where=sa.text("kind = 'digest'"))


def downgrade() -> None:
    op.execute("DELETE FROM outbox_emails WHERE kind = 'digest'")
    op.drop_index("uq_outbox_digest_week", table_name="outbox_emails")
    op.drop_constraint("ck_kind_allowed", "outbox_emails", type_="check")
    op.create_check_constraint("ck_kind_allowed", "outbox_emails", "kind IN ('planned', 'shipped', 'update')")
    op.drop_column("outbox_emails", "digest_week")
    op.alter_column("outbox_emails", "contact_id", existing_type=sa.Integer, nullable=False)
    op.alter_column("outbox_emails", "request_id", existing_type=sa.Integer, nullable=False)
