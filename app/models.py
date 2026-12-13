"""SQLAlchemy models: one class per table in docs/SPEC.md "Architecture: data model".

Every table carries workspace_id and every query filters by it. Choice columns
(role, kind, type, ...) are plain strings guarded by CHECK constraints, with
the allowed values listed once here so services and tests can reuse them.

Two small additions to the spec's key columns:
- workspaces.api_key_last4: the last 4 characters of the key, so Settings can
  show a masked key (we only store the hash).
- request_evidence.workspace_id and person_facts.workspace_id: the spec says
  every table has workspace_id, so these link tables carry it too.

Signal categories (expansion, competitor, ...) are a per-workspace table,
because every SignalDesk customer uses different ones.
"""

from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# ---- Allowed values -------------------------------------------------------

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
CATEGORY_APPLIES_TO = ("opportunity", "risk", "both")
# active: Claude and people can use it. suggested: Claude proposed it and a
# person must approve it. archived: hidden, kept for old signals.
CATEGORY_STATUSES = ("active", "suggested", "archived")
QUOTE_STATUSES = ("verified", "close_match", "not_found")
# "update" is a repeatable progress note for planned / building requests.
# "digest" is the Monday summary to the team (no request or contact).
EMAIL_KINDS = ("planned", "shipped", "update", "digest")
EMAIL_STATUSES = ("queued", "sent", "logged", "failed")
INBOX_KINDS = ("call", "transcript", "email", "other")
INBOX_STATUSES = ("unprocessed", "processed", "ignored")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def one_of(column: str, values: tuple[str, ...]) -> CheckConstraint:
    """CHECK constraint that keeps a string column inside a fixed set."""
    quoted = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({quoted})", name=f"ck_{column}_allowed")


def workspace_fk() -> Mapped[int]:
    """workspace_id column; deleting a workspace deletes all its rows."""
    return mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )


class Base(DeclarativeBase):
    pass


# ---- Tables ---------------------------------------------------------------


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    api_key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    api_key_last4: Mapped[str] = mapped_column(String(4))
    # ISO currency for account ARR. Amounts are whole units (rupees for INR).
    currency: Mapped[str] = mapped_column(String(3), default="INR", server_default="INR")
    # SHA-256 of the token in POST /inbound/<token> (same pattern as the API key).
    inbound_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (one_of("role", ROLES),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20))
    # Set only for customer users: the one account they may see in the portal.
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str | None] = mapped_column(String(200), nullable=True)
    segment: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Annual recurring revenue in the workspace currency. A request's ARR is
    # summed over its distinct accounts in SQL, never stored.
    arr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # use_alter breaks the users <-> accounts foreign key cycle at create time.
    owner_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", use_alter=True, name="fk_accounts_owner_user"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Source(Base):
    """Where a quote came from: one call note, transcript, email or chat."""

    __tablename__ = "sources"
    __table_args__ = (one_of("kind", SOURCE_KINDS),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # The full call note, transcript or email (max 200 KB). Quotes are checked
    # against it. Nullable only for rows logged before quote verification.
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    body_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SignalCategory(Base):
    """A workspace's own label for opportunities and risks, e.g. "expansion"."""

    __tablename__ = "signal_categories"
    __table_args__ = (
        one_of("applies_to", CATEGORY_APPLIES_TO),
        one_of("status", CATEGORY_STATUSES),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    name: Mapped[str] = mapped_column(String(100))
    applies_to: Mapped[str] = mapped_column(String(20), default="both")
    status: Mapped[str] = mapped_column(String(20), default="active")
    # "claude" for MCP suggestions, otherwise the user id as a string.
    created_by: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# Names are unique per workspace, ignoring case.
Index(
    "uq_signal_categories_workspace_lower_name",
    SignalCategory.workspace_id,
    func.lower(SignalCategory.name),
    unique=True,
)


class Signal(Base):
    """A request, opportunity or risk, always backed by a verbatim quote."""

    __tablename__ = "signals"
    __table_args__ = (
        one_of("type", SIGNAL_TYPES),
        one_of("priority", PRIORITIES),
        one_of("tag", TAGS),
        one_of("status", SIGNAL_STATUSES),
        one_of("quote_status", QUOTE_STATUSES),
        CheckConstraint("length(trim(quote)) > 0", name="ck_signals_quote_not_empty"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    # Opportunities and risks have a category; request-type signals need not.
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("signal_categories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    type: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    quote: Mapped[str] = mapped_column(Text)
    # Was the quote found in the source body? (app/services/quotes.py)
    quote_status: Mapped[str] = mapped_column(String(20), default="not_found", server_default="not_found")
    quote_score: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    # Where in the call the quote was said, e.g. "00:00:40": the nearest
    # line-start time before the quote in a call, transcript or chat body.
    quote_timestamp: Mapped[str | None] = mapped_column(String(12), nullable=True)
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    tag: Mapped[str] = mapped_column(String(1), default="V")
    status: Mapped[str] = mapped_column(String(20), default="open")
    # "claude" for MCP writes, otherwise the user id as a string.
    created_by: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FeatureRequest(Base):
    """A deduplicated feature request. portal_* fields are what customers see."""

    __tablename__ = "feature_requests"
    __table_args__ = (
        one_of("urgency", PRIORITIES),
        one_of("classification", CLASSIFICATIONS),
        one_of("status", REQUEST_STATUSES),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    why_needed: Mapped[str | None] = mapped_column(Text, nullable=True)
    urgency: Mapped[str] = mapped_column(String(10), default="medium")
    classification: Mapped[str] = mapped_column(String(20), default="nice_to_have")
    impact_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="new")
    claude_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    portal_visible: Mapped[bool] = mapped_column(Boolean, default=False)
    portal_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    portal_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_mentioned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # When a person last changed status ("Waiting on us" counts from here when
    # no email has gone out since).
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Set when a person merges this request into another one.
    merged_into_id: Mapped[int | None] = mapped_column(
        ForeignKey("feature_requests.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# Trigram index for server-side de-duplication (pg_trgm, migration 0003).
Index(
    "ix_feature_requests_title_trgm",
    FeatureRequest.title,
    postgresql_using="gin",
    postgresql_ops={"title": "gin_trgm_ops"},
)


class RequestEvidence(Base):
    """Links a feature request to the signals that prove it (many-to-many)."""

    __tablename__ = "request_evidence"

    request_id: Mapped[int] = mapped_column(
        ForeignKey("feature_requests.id", ondelete="CASCADE"), primary_key=True
    )
    signal_id: Mapped[int] = mapped_column(
        ForeignKey("signals.id", ondelete="CASCADE"), primary_key=True
    )
    workspace_id: Mapped[int] = workspace_fk()


class Person(Base):
    """A stakeholder at an account."""

    __tablename__ = "people"
    __table_args__ = (one_of("deal_role", DEAL_ROLES),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    deal_role: Mapped[str] = mapped_column(String(20), default="unknown")


class PersonFact(Base):
    """One row of the champion-coach fact table."""

    __tablename__ = "person_facts"
    __table_args__ = (one_of("tag", TAGS),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"), index=True)
    fact: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    tag: Mapped[str] = mapped_column(String(1), default="V")
    source_label: Mapped[str | None] = mapped_column(String(300), nullable=True)
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"), nullable=True
    )


class Task(Base):
    """An Action Centre item."""

    __tablename__ = "tasks"
    __table_args__ = (one_of("status", TASK_STATUSES),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    signal_id: Mapped[int | None] = mapped_column(
        ForeignKey("signals.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(300))
    owner_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AccountContact(Base):
    """Someone at a customer account who can get "planned" / "shipped" emails."""

    __tablename__ = "account_contacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    # None until someone adds it: a transcript may name a person without an email.
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    notify: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class OutboxEmail(Base):
    """One email to one contact about one request. The partial unique index
    means a contact never gets the same "planned" or "shipped" email about a
    request twice; "update" emails may repeat."""

    __tablename__ = "outbox_emails"
    __table_args__ = (
        one_of("kind", EMAIL_KINDS),
        one_of("status", EMAIL_STATUSES),
        Index("uq_outbox_request_contact_kind", "request_id", "contact_id", "kind", unique=True,
              postgresql_where=text("kind <> 'update'")),
        Index("uq_outbox_digest_week", "workspace_id", "to_email", "digest_week", unique=True,
              postgresql_where=text("kind = 'digest'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    # Both empty for a "digest" email, which goes to a team member.
    request_id: Mapped[int | None] = mapped_column(
        ForeignKey("feature_requests.id", ondelete="CASCADE"), index=True, nullable=True)
    contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("account_contacts.id", ondelete="CASCADE"), nullable=True)
    kind: Mapped[str] = mapped_column(String(20))
    # Monday (IST) of the week a digest covers; one digest per person per week.
    digest_week: Mapped[date | None] = mapped_column(Date, nullable=True)
    to_email: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(300))
    body_text: Mapped[str] = mapped_column(Text)
    # queued -> sent | failed (SMTP configured) or logged (demo mode, no SMTP)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


DRAFT_KINDS = ("planned", "shipped")


class EmailDraft(Base):
    """A personal "planned" / "shipped" email Claude wrote for one contact
    (MCP save_email_drafts). Only a draft: a person reviews, may edit, and
    sends it from Request detail with the usual confirm step. Deleted once
    sent (the outbox row keeps the text). One per request, contact and kind."""

    __tablename__ = "email_drafts"
    __table_args__ = (
        one_of("kind", DRAFT_KINDS),
        Index("uq_email_draft_request_contact_kind", "request_id", "contact_id", "kind", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    request_id: Mapped[int] = mapped_column(ForeignKey("feature_requests.id", ondelete="CASCADE"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("account_contacts.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    subject: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    # Who wrote it ("claude") and, after a person changes it, their user id.
    created_by: Mapped[str] = mapped_column(String(50))
    edited_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InboxItem(Base):
    """A call note, transcript or email waiting for Claude to process it."""

    __tablename__ = "inbox_items"
    __table_args__ = (one_of("kind", INBOX_KINDS), one_of("status", INBOX_STATUSES))

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(20), default="unprocessed", index=True)
    # The source Claude logged from this item (set when it is processed).
    processed_source_id: Mapped[int | None] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"), nullable=True)
    # A user id, "inbound" (POST /inbound/...), or "seed".
    created_by: Mapped[str] = mapped_column(String(50))


class Activity(Base):
    """One row per write, by Claude or a person. Shown on the Activity page."""

    __tablename__ = "activity"

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = workspace_fk()
    # "claude" for MCP writes, otherwise the user id as a string.
    actor: Mapped[str] = mapped_column(String(50))
    # For Claude this is the MCP tool name, e.g. "log_signal".
    action: Mapped[str] = mapped_column(String(100))
    entity: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
