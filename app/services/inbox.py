"""The inbox queue: call notes, transcripts and emails dropped in by people
(or a mail forwarder) for Claude to process later in one go.

An item is unprocessed until Claude logs a source from it (log_source with
inbox_item_id), which marks it processed and links the source; or until
Claude ignores it (ignore_inbox_item).
"""

from datetime import datetime, timezone
from email.utils import parseaddr

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import auth
from app.models import INBOX_KINDS, Account, InboxItem, Workspace
from app.services import NotFound, ServiceError, activity, quotes
from app.services.accounts import get_account


def check_body(body: str | None) -> str:
    if not body or not body.strip():
        raise ServiceError("The inbox item needs some text.")
    if len(body.encode("utf-8")) > quotes.MAX_BODY_CHARS:
        raise ServiceError("The text is over 200 KB. Split it into parts.")
    return body


def add_item(session: Session, workspace_id: int, actor: str, kind: str, title: str, body: str,
             account_id: int | None = None, received_at: datetime | None = None,
             action: str = "add_inbox_item") -> InboxItem:
    if kind not in INBOX_KINDS:
        raise ServiceError(f"kind must be one of {', '.join(INBOX_KINDS)}.")
    if account_id is not None:
        get_account(session, workspace_id, account_id)
    item = InboxItem(workspace_id=workspace_id, account_id=account_id, kind=kind,
                     title=(title or "").strip()[:300] or "Untitled", body=check_body(body),
                     received_at=received_at or datetime.now(timezone.utc), status="unprocessed",
                     created_by=actor)
    session.add(item)
    session.flush()
    activity.record(session, workspace_id, actor, action, "inbox_item", item.id,
                    {"title": item.title, "kind": kind, "account_id": account_id})
    return item


def get_item(session: Session, workspace_id: int, item_id: int) -> InboxItem:
    item = session.scalar(select(InboxItem).where(InboxItem.id == item_id, InboxItem.workspace_id == workspace_id))
    if not item:
        raise NotFound(f"No inbox item {item_id} in this workspace.")
    return item


def list_items(session: Session, workspace_id: int, statuses: tuple[str, ...], limit: int = 100) -> list[InboxItem]:
    stmt = (select(InboxItem).where(InboxItem.workspace_id == workspace_id, InboxItem.status.in_(statuses))
            .order_by(InboxItem.received_at.asc(), InboxItem.id.asc()).limit(limit))
    return list(session.scalars(stmt))


def unprocessed_count(session: Session, workspace_id: int) -> int:
    return session.scalar(select(func.count()).select_from(InboxItem).where(
        InboxItem.workspace_id == workspace_id, InboxItem.status == "unprocessed")) or 0


def unprocessed_item(session: Session, workspace_id: int, item_id: int) -> InboxItem:
    item = get_item(session, workspace_id, item_id)
    if item.status != "unprocessed":
        raise ServiceError(f"Inbox item {item_id} is already {item.status}.")
    return item


def mark_processed(session: Session, workspace_id: int, actor: str, item: InboxItem, source_id: int,
                   account_id: int) -> None:
    """Called by log_source: link the new source and flip the status."""
    item.status, item.processed_source_id, item.account_id = "processed", source_id, account_id
    session.flush()
    activity.record(session, workspace_id, actor, "process_inbox_item", "inbox_item", item.id,
                    {"title": item.title, "source_id": source_id, "account_id": account_id})


def ignore(session: Session, workspace_id: int, actor: str, item_id: int, reason: str | None,
           action: str = "ignore_inbox_item") -> InboxItem:
    item = unprocessed_item(session, workspace_id, item_id)
    item.status = "ignored"
    session.flush()
    activity.record(session, workspace_id, actor, action, "inbox_item", item.id,
                    {"title": item.title, "reason": (reason or "").strip() or None})
    return item


# ---- POST /inbound/<token> -------------------------------------------------------


def workspace_for_token(session: Session, token: str | None) -> Workspace | None:
    if not token:
        return None
    return session.scalar(select(Workspace).where(Workspace.inbound_token_hash == auth.hash_api_key(token)))


def account_for_sender(session: Session, workspace_id: int, sender: str) -> int | None:
    """Match the sender's email domain to an account domain in THIS workspace."""
    address = parseaddr(sender or "")[1].lower()
    domain = address.rsplit("@", 1)[-1] if "@" in address else ""
    if not domain:
        return None
    return session.scalar(select(Account.id).where(Account.workspace_id == workspace_id,
                                                   func.lower(Account.domain) == domain))


def add_inbound_email(session: Session, workspace_id: int, sender: str, subject: str, text: str,
                      received_at: datetime | None) -> InboxItem:
    body = f"From: {sender}\nSubject: {subject}\n\n{text}"
    return add_item(session, workspace_id, "inbound", "email", subject or "(no subject)", body,
                    account_for_sender(session, workspace_id, sender), received_at, action="inbound_email")
