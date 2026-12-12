"""Initial schema: every table in docs/SPEC.md data model.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def ts(name: str, **kw) -> sa.Column:
    """Timezone-aware timestamp column."""
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def workspace_id() -> sa.Column:
    return sa.Column(
        "workspace_id",
        sa.Integer,
        sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


def one_of(column: str, values: tuple[str, ...]) -> sa.CheckConstraint:
    quoted = ", ".join(f"'{v}'" for v in values)
    return sa.CheckConstraint(f"{column} IN ({quoted})", name=f"ck_{column}_allowed")


ROLES = ("admin", "member", "customer")
SOURCE_KINDS = ("call", "transcript", "email", "chat", "other")
SIGNAL_TYPES = ("request", "opportunity", "risk")
PRIORITIES = ("high", "medium", "low")
TAGS = ("V", "A", "C")
SIGNAL_STATUSES = ("open", "actioned", "dismissed")
CLASSIFICATIONS = ("blocker", "scale_blocker", "nice_to_have")
REQUEST_STATUSES = ("new", "planned", "building", "shipped", "declined")
DEAL_ROLES = ("decides", "pays", "uses", "blocks", "unknown")
TASK_STATUSES = ("open", "done")


def upgrade() -> None:
    op.create_table(
        "workspaces",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("slug", sa.String(100), nullable=False, unique=True),
        sa.Column("api_key_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("api_key_last4", sa.String(4), nullable=False),
        ts("created_at", nullable=False),
    )

    # accounts first, without its owner FK; users references accounts.
    op.create_table(
        "accounts",
        sa.Column("id", sa.Integer, primary_key=True),
        workspace_id(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("domain", sa.String(200)),
        sa.Column("segment", sa.String(100)),
        sa.Column("owner_user_id", sa.Integer),
        ts("created_at", nullable=False),
    )

    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        workspace_id(),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("password_hash", sa.String(100), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id", ondelete="CASCADE")),
        ts("created_at", nullable=False),
        one_of("role", ROLES),
    )

    op.create_foreign_key(
        "fk_accounts_owner_user", "accounts", "users", ["owner_user_id"], ["id"], ondelete="SET NULL"
    )

    op.create_table(
        "sources",
        sa.Column("id", sa.Integer, primary_key=True),
        workspace_id(),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        ts("occurred_at", nullable=False),
        sa.Column("url", sa.String(1000)),
        ts("created_at", nullable=False),
        one_of("kind", SOURCE_KINDS),
    )

    op.create_table(
        "signals",
        sa.Column("id", sa.Integer, primary_key=True),
        workspace_id(),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("summary", sa.Text),
        sa.Column("quote", sa.Text, nullable=False),
        sa.Column("priority", sa.String(10), nullable=False),
        sa.Column("tag", sa.String(1), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_by", sa.String(50), nullable=False),
        ts("created_at", nullable=False),
        one_of("type", SIGNAL_TYPES),
        one_of("priority", PRIORITIES),
        one_of("tag", TAGS),
        one_of("status", SIGNAL_STATUSES),
        sa.CheckConstraint("length(trim(quote)) > 0", name="ck_signals_quote_not_empty"),
    )

    op.create_table(
        "feature_requests",
        sa.Column("id", sa.Integer, primary_key=True),
        workspace_id(),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("why_needed", sa.Text),
        sa.Column("urgency", sa.String(10), nullable=False),
        sa.Column("classification", sa.String(20), nullable=False),
        sa.Column("impact_type", sa.String(100)),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("claude_summary", sa.Text),
        sa.Column("portal_visible", sa.Boolean, nullable=False),
        sa.Column("portal_title", sa.String(300)),
        sa.Column("portal_note", sa.Text),
        ts("first_mentioned_at", nullable=False),
        sa.Column("merged_into_id", sa.Integer, sa.ForeignKey("feature_requests.id", ondelete="SET NULL")),
        ts("created_at", nullable=False),
        one_of("urgency", PRIORITIES),
        one_of("classification", CLASSIFICATIONS),
        one_of("status", REQUEST_STATUSES),
    )

    op.create_table(
        "request_evidence",
        sa.Column("request_id", sa.Integer, sa.ForeignKey("feature_requests.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("signal_id", sa.Integer, sa.ForeignKey("signals.id", ondelete="CASCADE"), primary_key=True),
        workspace_id(),
    )

    op.create_table(
        "people",
        sa.Column("id", sa.Integer, primary_key=True),
        workspace_id(),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("title", sa.String(200)),
        sa.Column("deal_role", sa.String(20), nullable=False),
        one_of("deal_role", DEAL_ROLES),
    )

    op.create_table(
        "person_facts",
        sa.Column("id", sa.Integer, primary_key=True),
        workspace_id(),
        sa.Column("person_id", sa.Integer, sa.ForeignKey("people.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("fact", sa.String(300), nullable=False),
        sa.Column("detail", sa.Text),
        sa.Column("tag", sa.String(1), nullable=False),
        sa.Column("source_label", sa.String(300)),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id", ondelete="SET NULL")),
        one_of("tag", TAGS),
    )

    op.create_table(
        "tasks",
        sa.Column("id", sa.Integer, primary_key=True),
        workspace_id(),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("signal_id", sa.Integer, sa.ForeignKey("signals.id", ondelete="SET NULL")),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("owner_user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("due_date", sa.Date),
        sa.Column("status", sa.String(10), nullable=False),
        ts("created_at", nullable=False),
        one_of("status", TASK_STATUSES),
    )

    op.create_table(
        "activity",
        sa.Column("id", sa.Integer, primary_key=True),
        workspace_id(),
        sa.Column("actor", sa.String(50), nullable=False),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity", sa.String(50), nullable=False),
        sa.Column("entity_id", sa.Integer),
        sa.Column("detail_json", sa.JSON),
        ts("created_at", nullable=False, index=True),
    )


def downgrade() -> None:
    for table in (
        "activity",
        "tasks",
        "person_facts",
        "people",
        "request_evidence",
        "feature_requests",
        "signals",
        "sources",
    ):
        op.drop_table(table)
    op.drop_constraint("fk_accounts_owner_user", "accounts", type_="foreignkey")
    op.drop_table("users")
    op.drop_table("accounts")
    op.drop_table("workspaces")
