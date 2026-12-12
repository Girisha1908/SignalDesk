""""Waiting on us" tracker: when a request's status last changed, and a
repeatable "update" email kind.

- feature_requests.status_changed_at: set whenever a person changes status.
  Existing rows start at created_at.
- outbox_emails.kind gains "update" (a progress note for planned / building
  requests). "planned" and "shipped" still go to a contact at most once per
  request; "update" may be sent again later, so the unique key becomes a
  partial unique index that skips it.

Revision ID: 0004_waiting_on_us
Revises: 0003_trust_and_follow_up
Create Date: 2026-12-12
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_waiting_on_us"
down_revision = "0003_trust_and_follow_up"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("feature_requests", sa.Column("status_changed_at", sa.DateTime(timezone=True),
                                                nullable=False, server_default=sa.func.now()))
    op.execute("UPDATE feature_requests SET status_changed_at = created_at")

    op.drop_constraint("ck_kind_allowed", "outbox_emails", type_="check")
    op.create_check_constraint("ck_kind_allowed", "outbox_emails", "kind IN ('planned', 'shipped', 'update')")
    op.drop_constraint("uq_outbox_request_contact_kind", "outbox_emails", type_="unique")
    op.create_index("uq_outbox_request_contact_kind", "outbox_emails", ["request_id", "contact_id", "kind"],
                    unique=True, postgresql_where=sa.text("kind <> 'update'"))


def downgrade() -> None:
    op.execute("DELETE FROM outbox_emails WHERE kind = 'update'")
    op.drop_index("uq_outbox_request_contact_kind", table_name="outbox_emails")
    op.create_unique_constraint("uq_outbox_request_contact_kind", "outbox_emails",
                                ["request_id", "contact_id", "kind"])
    op.drop_constraint("ck_kind_allowed", "outbox_emails", type_="check")
    op.create_check_constraint("ck_kind_allowed", "outbox_emails", "kind IN ('planned', 'shipped')")
    op.drop_column("feature_requests", "status_changed_at")
