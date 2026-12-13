"""Workspace-level reads: API key lookup, open counts and the board."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import auth
from app.models import Account, FeatureRequest, RequestEvidence, Signal, Task, Workspace
from app.services import requests as request_service
from app.services import tasks as task_service

CLOSED_REQUEST_STATUSES = ("shipped", "declined")


def by_api_key(session: Session, key: str | None) -> Workspace | None:
    """The workspace for a raw API key, or None. Only hashes are compared."""
    if not key:
        return None
    return session.scalar(select(Workspace).where(Workspace.api_key_hash == auth.hash_api_key(key)))


def count(session: Session, model, *where) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*where)) or 0


def open_counts(session: Session, workspace_id: int) -> dict:
    """Counts for whoami and the left menu."""
    open_signal = (Signal.workspace_id == workspace_id, Signal.status == "open")
    return {
        "open_requests": count(session, FeatureRequest, FeatureRequest.workspace_id == workspace_id,
                               FeatureRequest.merged_into_id.is_(None),
                               FeatureRequest.status.not_in(CLOSED_REQUEST_STATUSES)),
        "open_opportunities": count(session, Signal, *open_signal, Signal.type == "opportunity"),
        "open_risks": count(session, Signal, *open_signal, Signal.type == "risk"),
        "open_tasks": count(session, Task, Task.workspace_id == workspace_id, Task.status == "open"),
    }


def account_count(session: Session, workspace_id: int) -> int:
    return count(session, Account, Account.workspace_id == workspace_id)


def top_requests(session: Session, workspace_id: int, account_id: int | None = None, limit: int = 10) -> list[dict]:
    """Open requests in the Requests page's order (known ARR, then accounts,
    then mentions; request_service.list_requests), so "What should we build
    next?" in Claude matches the page. With account_id, only requests that
    account has evidence on."""
    rows = [row for row in request_service.list_requests(session, workspace_id)
            if row.request.status not in CLOSED_REQUEST_STATUSES]
    if account_id is not None:
        stmt = (select(RequestEvidence.request_id).join(Signal, Signal.id == RequestEvidence.signal_id)
                .where(RequestEvidence.workspace_id == workspace_id, Signal.account_id == account_id))
        mine = set(session.scalars(stmt))
        rows = [row for row in rows if row.request.id in mine]
    return [{"id": row.request.id, "title": row.request.title, "status": row.request.status,
             "accounts": row.accounts, "mentions": row.mentions, "arr": row.arr, "arr_not_set": row.arr_missing}
            for row in rows[:limit]]


def open_signals(session: Session, workspace_id: int, signal_type: str, account_id: int | None = None,
                 limit: int = 20) -> list[Signal]:
    stmt = select(Signal).where(Signal.workspace_id == workspace_id, Signal.type == signal_type,
                                Signal.status == "open")
    if account_id is not None:
        stmt = stmt.where(Signal.account_id == account_id)
    return list(session.scalars(stmt.order_by(Signal.created_at.desc()).limit(limit)))


def board(session: Session, workspace_id: int, account_id: int | None = None) -> dict:
    """Top requests, open opportunities and risks, and open tasks."""
    return {
        "top_requests": top_requests(session, workspace_id, account_id),
        "opportunities": open_signals(session, workspace_id, "opportunity", account_id),
        "risks": open_signals(session, workspace_id, "risk", account_id),
        "tasks": task_service.open_tasks(session, workspace_id, account_id),
    }
