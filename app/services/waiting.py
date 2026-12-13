""""Waiting on us": customers who have heard nothing about a planned or
building request for too long.

For each (account, request) pair, where the account has a quote in the
request's evidence and the request is planned or building (and not merged):

    last update = the latest outbox email about that request delivered to one
                  of the account's contacts (status sent or logged),
                  or, if none was sent, when the request's status last changed
    days waiting = whole days since the last update

A pair is "waiting" once days waiting >= config.STALE_AFTER_DAYS (or the
min_days the caller passes). Plain SQL and dates; nothing is stored.
Team-only: the portal never calls this module.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import config
from app.models import Account, AccountContact, FeatureRequest, OutboxEmail, RequestEvidence, Signal

WAITING_STATUSES = ("planned", "building")
DELIVERED = ("sent", "logged")


@dataclass
class WaitingItem:
    account_id: int
    account_name: str
    request_id: int
    title: str
    status: str
    days: int
    arr: int | None  # this account's ARR (None when nobody has entered it)
    last_update: datetime


def pairs(session: Session, workspace_id: int) -> list[tuple[FeatureRequest, Account]]:
    """Distinct (request, account) pairs for planned / building requests."""
    stmt = (select(FeatureRequest, Account)
            .join(RequestEvidence, RequestEvidence.request_id == FeatureRequest.id)
            .join(Signal, Signal.id == RequestEvidence.signal_id)
            .join(Account, Account.id == Signal.account_id)
            .where(FeatureRequest.workspace_id == workspace_id, RequestEvidence.workspace_id == workspace_id,
                   FeatureRequest.merged_into_id.is_(None), FeatureRequest.status.in_(WAITING_STATUSES))
            .distinct())
    return [(req, acc) for req, acc in session.execute(stmt)]


def last_emails(session: Session, workspace_id: int) -> dict[tuple[int, int], datetime]:
    """{(request_id, account_id): when the latest delivered email went out}."""
    sent = func.max(func.coalesce(OutboxEmail.sent_at, OutboxEmail.created_at))
    stmt = (select(OutboxEmail.request_id, AccountContact.account_id, sent)
            .join(AccountContact, AccountContact.id == OutboxEmail.contact_id)
            .where(OutboxEmail.workspace_id == workspace_id, OutboxEmail.status.in_(DELIVERED))
            .group_by(OutboxEmail.request_id, AccountContact.account_id))
    return {(rid, aid): when for rid, aid, when in session.execute(stmt)}


def all_items(session: Session, workspace_id: int, now: datetime | None = None) -> list[WaitingItem]:
    """Every pair with its days since the last update, most days first."""
    now = now or datetime.now(timezone.utc)
    emailed = last_emails(session, workspace_id)
    items = []
    for req, acc in pairs(session, workspace_id):
        last = emailed.get((req.id, acc.id)) or req.status_changed_at
        items.append(WaitingItem(account_id=acc.id, account_name=acc.name, request_id=req.id, title=req.title,
                                 status=req.status, days=max(0, (now - last).days), arr=acc.arr,
                                 last_update=last))
    items.sort(key=lambda i: (-i.days, -(i.arr or 0), i.account_name, i.request_id))
    return items


def waiting_items(session: Session, workspace_id: int, min_days: int | None = None,
                  now: datetime | None = None) -> list[WaitingItem]:
    """Pairs waiting at least min_days (default STALE_AFTER_DAYS)."""
    limit = config.STALE_AFTER_DAYS if min_days is None else min_days
    return [i for i in all_items(session, workspace_id, now) if i.days >= limit]


def waiting_arr(items: list[WaitingItem]) -> int:
    """Known ARR involved: each waiting account counted once."""
    return sum({i.account_id: i.arr or 0 for i in items}.values())


def item_json(item: WaitingItem) -> dict:
    """Plain dict for MCP and the digest."""
    return {"account_id": item.account_id, "account": item.account_name, "request_id": item.request_id,
            "request": item.title, "status": item.status, "days": item.days, "arr": item.arr,
            "last_update": item.last_update.date().isoformat()}
