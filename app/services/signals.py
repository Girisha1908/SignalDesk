"""Sources (where a quote came from) and signals (requests, opportunities, risks)."""

import hashlib
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PRIORITIES, SIGNAL_TYPES, SOURCE_KINDS, TAGS, Signal, Source
from app.services import NotFound, ServiceError, activity, categories, quotes
from app.services.accounts import get_account


def parse_when(value: str | None) -> datetime:
    """ISO date or datetime -> aware datetime (UTC if no zone). None -> now."""
    if not value:
        return datetime.now(timezone.utc)
    try:
        when = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise ServiceError(f"'{value}' is not an ISO date like 2026-12-11.") from exc
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def get_source(session: Session, workspace_id: int, source_id: int) -> Source:
    src = session.scalar(select(Source).where(Source.id == source_id, Source.workspace_id == workspace_id))
    if not src:
        raise NotFound(f"No source {source_id} in this workspace. Call log_source first.")
    return src


def get_signal(session: Session, workspace_id: int, signal_id: int) -> Signal:
    sig = session.scalar(select(Signal).where(Signal.id == signal_id, Signal.workspace_id == workspace_id))
    if not sig:
        raise NotFound(f"No signal {signal_id} in this workspace.")
    return sig


def check_body(body: str | None) -> str:
    if not body or not body.strip():
        raise ServiceError("body is required: pass the full call note, transcript or email text, "
                           "so quotes can be checked against it.")
    if len(body.encode("utf-8")) > quotes.MAX_BODY_CHARS:
        raise ServiceError("body is over 200 KB. Split the source into parts and log each one.")
    return body


def log_source(session: Session, workspace_id: int, actor: str, account_id: int, kind: str, title: str,
               body: str | None = None, occurred_at: str | None = None, url: str | None = None,
               inbox_item_id: int | None = None, action: str = "log_source") -> Source:
    """Record one call note, transcript, email or chat, with its full text.
    With inbox_item_id, the body defaults to the item's text and the item is
    marked processed and linked to the new source."""
    from app.services import inbox

    get_account(session, workspace_id, account_id)
    item = inbox.unprocessed_item(session, workspace_id, inbox_item_id) if inbox_item_id is not None else None
    if item is not None and not (body and body.strip()):
        body = item.body
    if kind not in SOURCE_KINDS:
        raise ServiceError(f"kind must be one of {', '.join(SOURCE_KINDS)}.")
    if not title or not title.strip():
        raise ServiceError("Source title is required.")
    body = check_body(body)
    src = Source(workspace_id=workspace_id, account_id=account_id, kind=kind, title=title.strip(),
                 occurred_at=parse_when(occurred_at), url=(url or "").strip() or None, body=body,
                 body_hash=hashlib.sha256(body.encode("utf-8")).hexdigest())
    session.add(src)
    session.flush()
    activity.record(session, workspace_id, actor, action, "source", src.id,
                    {"title": src.title, "kind": kind, "account_id": account_id,
                     "inbox_item_id": inbox_item_id})
    if item is not None:
        inbox.mark_processed(session, workspace_id, actor, item, src.id, account_id)
    return src


def check_signal_fields(signal_type: str, title: str, quote: str, priority: str, tag: str) -> None:
    if signal_type not in SIGNAL_TYPES:
        raise ServiceError(f"type must be one of {', '.join(SIGNAL_TYPES)}.")
    if not quote or not quote.strip():
        raise ServiceError("quote is required: copy the customer's exact words from the source.")
    if not title or not title.strip():
        raise ServiceError("title is required.")
    if priority not in PRIORITIES:
        raise ServiceError(f"priority must be one of {', '.join(PRIORITIES)}.")
    if tag not in TAGS:
        raise ServiceError(f"tag must be one of {', '.join(TAGS)}.")


def log_signal(session: Session, workspace_id: int, actor: str, account_id: int, source_id: int | None,
               signal_type: str, title: str, quote: str, summary: str | None = None,
               priority: str = "medium", tag: str = "V", category: str | None = None,
               suggested_category: str | None = None, action: str = "log_signal") -> Signal:
    """Create a signal. Refuses an empty quote or a missing source."""
    check_signal_fields(signal_type, title, quote, priority, tag)
    if source_id is None:
        raise ServiceError("source_id is required: call log_source for the call, transcript or email first.")
    get_account(session, workspace_id, account_id)
    src = get_source(session, workspace_id, source_id)
    if src.account_id != account_id:
        raise ServiceError(f"Source {source_id} belongs to a different account.")

    cat = categories.resolve_for_signal(session, workspace_id, actor, signal_type, category, suggested_category)
    result = quotes.check(quote, src.body)
    sig = Signal(workspace_id=workspace_id, account_id=account_id, source_id=source_id,
                 category_id=cat.id if cat else None, type=signal_type, title=title.strip(),
                 summary=(summary or "").strip() or None, quote=quote.strip(), priority=priority,
                 tag=tag, status="open", created_by=actor,
                 quote_status=result.status, quote_score=result.score,
                 quote_timestamp=quotes.quote_timestamp(src.kind, src.body, result))
    session.add(sig)
    session.flush()
    activity.record(session, workspace_id, actor, action, "signal", sig.id,
                    {"title": sig.title, "type": signal_type, "account_id": account_id,
                     "category": cat.name if cat else None, "quote_status": result.status})
    return sig


def update_signal_quote(session: Session, workspace_id: int, actor: str, signal_id: int, quote: str,
                        action: str = "update_signal_quote") -> Signal:
    """Replace a signal's quote (e.g. after a not_found) and check it again."""
    if not quote or not quote.strip():
        raise ServiceError("quote is required: copy the customer's exact words from the source.")
    sig = get_signal(session, workspace_id, signal_id)
    src = get_source(session, workspace_id, sig.source_id)
    result = quotes.check(quote, src.body)
    old_status = sig.quote_status
    sig.quote, sig.quote_status, sig.quote_score = quote.strip(), result.status, result.score
    sig.quote_timestamp = quotes.quote_timestamp(src.kind, src.body, result)
    session.flush()
    activity.record(session, workspace_id, actor, action, "signal", sig.id,
                    {"title": sig.title, "type": sig.type, "account_id": sig.account_id,
                     "quote_status": result.status, "was": old_status})
    return sig


# ---- Edits by people (web app) ---------------------------------------------


def list_signals(session: Session, workspace_id: int, signal_type: str, category_id: int | None = None,
                 include_dismissed: bool = False) -> list[Signal]:
    """Signals of one type, newest first, optionally in one category."""
    stmt = select(Signal).where(Signal.workspace_id == workspace_id, Signal.type == signal_type)
    if not include_dismissed:
        stmt = stmt.where(Signal.status != "dismissed")
    if category_id is not None:
        stmt = stmt.where(Signal.category_id == category_id)
    return list(session.scalars(stmt.order_by(Signal.created_at.desc(), Signal.id.desc())))


def update_signal(session: Session, workspace_id: int, actor: str, signal_id: int, title: str | None = None,
                  priority: str | None = None, tag: str | None = None, category_id: int | None = None,
                  clear_category: bool = False, action: str = "edit_signal") -> Signal:
    """A person edits a signal's title, priority, tag or category. The quote
    is never edited: it must stay the customer's exact words."""
    sig = get_signal(session, workspace_id, signal_id)
    changes = {}
    if title is not None and title.strip() and title.strip() != sig.title:
        changes["title"] = sig.title = title.strip()
    if priority is not None and priority != sig.priority:
        if priority not in PRIORITIES:
            raise ServiceError(f"priority must be one of {', '.join(PRIORITIES)}.")
        changes["priority"] = sig.priority = priority
    if tag is not None and tag != sig.tag:
        if tag not in TAGS:
            raise ServiceError(f"tag must be one of {', '.join(TAGS)}.")
        changes["tag"] = sig.tag = tag
    if clear_category and sig.category_id is not None:
        sig.category_id = None
        changes["category"] = None
    elif category_id is not None and category_id != sig.category_id:
        cat = categories.get_category(session, workspace_id, category_id)
        if not categories.fits(cat, sig.type):
            raise ServiceError(f'Category "{cat.name}" does not apply to {sig.type}s.')
        sig.category_id = cat.id
        changes["category"] = cat.name
    if changes:
        session.flush()
        activity.record(session, workspace_id, actor, action, "signal", sig.id, {"title": sig.title, **changes})
    return sig


def dismiss_signals(session: Session, workspace_id: int, actor: str, signal_ids: list[int],
                    action: str = "dismiss_signal") -> int:
    """Mark signals as dismissed (wrong or not useful). Returns how many changed."""
    changed = 0
    for sid in dict.fromkeys(signal_ids):
        sig = get_signal(session, workspace_id, sid)
        if sig.status != "dismissed":
            sig.status = "dismissed"
            changed += 1
            activity.record(session, workspace_id, actor, action, "signal", sig.id, {"title": sig.title})
    session.flush()
    return changed
