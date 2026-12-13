"""Action Centre tasks."""

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Activity, Task
from app.services import ServiceError, activity
from app.services.accounts import get_account
from app.services.signals import get_signal


DEFAULT_DUE_DAYS = 3
IST = timezone(timedelta(hours=5, minutes=30))


def default_due(today: date | None = None) -> str:
    """Due date for a task Claude creates without one: 3 days out (IST)."""
    today = today or datetime.now(IST).date()
    return (today + timedelta(days=DEFAULT_DUE_DAYS)).isoformat()


def created_by_claude(session: Session, workspace_id: int) -> set[int]:
    """Ids of tasks Claude created (from their create_task activity rows)."""
    return set(session.scalars(select(Activity.entity_id).where(
        Activity.workspace_id == workspace_id, Activity.entity == "task", Activity.actor == "claude",
        Activity.action == "create_task")))


def parse_due(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError as exc:
        raise ServiceError(f"'{value}' is not a date like 2026-12-18.") from exc


def create_task(session: Session, workspace_id: int, actor: str, account_id: int, title: str,
                signal_id: int | None = None, due_date: str | None = None,
                owner_user_id: int | None = None, action: str = "create_task") -> Task:
    """Create an open task, optionally linked to the signal it came from."""
    get_account(session, workspace_id, account_id)
    if not title or not title.strip():
        raise ServiceError("Task title is required.")
    if signal_id is not None:
        sig = get_signal(session, workspace_id, signal_id)
        if sig.account_id != account_id:
            raise ServiceError(f"Signal {signal_id} belongs to a different account.")
    task = Task(workspace_id=workspace_id, account_id=account_id, signal_id=signal_id, title=title.strip(),
                owner_user_id=owner_user_id, due_date=parse_due(due_date), status="open")
    session.add(task)
    session.flush()
    activity.record(session, workspace_id, actor, action, "task", task.id,
                    {"title": task.title, "account_id": account_id, "signal_id": signal_id})
    return task


def open_tasks(session: Session, workspace_id: int, account_id: int | None = None, limit: int = 50) -> list[Task]:
    stmt = select(Task).where(Task.workspace_id == workspace_id, Task.status == "open")
    if account_id is not None:
        stmt = stmt.where(Task.account_id == account_id)
    return list(session.scalars(stmt.order_by(Task.due_date.asc().nulls_last(), Task.id).limit(limit)))


# ---- Web app ------------------------------------------------------------------


def get_task(session: Session, workspace_id: int, task_id: int) -> Task:
    task = session.scalar(select(Task).where(Task.id == task_id, Task.workspace_id == workspace_id))
    if not task:
        raise ServiceError(f"No task {task_id} in this workspace.")
    return task


def list_tasks(session: Session, workspace_id: int) -> list[Task]:
    """Open tasks first (soonest due first), then done ones."""
    stmt = select(Task).where(Task.workspace_id == workspace_id)
    stmt = stmt.order_by((Task.status == "done").asc(), Task.due_date.asc().nulls_last(), Task.id.desc())
    return list(session.scalars(stmt))


def set_done(session: Session, workspace_id: int, actor: str, task_id: int, done: bool) -> Task:
    task = get_task(session, workspace_id, task_id)
    status = "done" if done else "open"
    if task.status != status:
        task.status = status
        session.flush()
        activity.record(session, workspace_id, actor, "complete_task" if done else "reopen_task", "task",
                        task.id, {"title": task.title})
    return task


def set_owner(session: Session, workspace_id: int, actor: str, task_id: int, owner_user_id: int | None) -> Task:
    from app.models import User

    task = get_task(session, workspace_id, task_id)
    if owner_user_id is not None:
        owner = session.scalar(select(User).where(User.id == owner_user_id, User.workspace_id == workspace_id,
                                                  User.role.in_(("admin", "member"))))
        if not owner:
            raise ServiceError("Pick a team member.")
    if task.owner_user_id != owner_user_id:
        task.owner_user_id = owner_user_id
        session.flush()
        activity.record(session, workspace_id, actor, "assign_task", "task", task.id,
                        {"title": task.title, "owner_user_id": owner_user_id})
    return task


def delete_task(session: Session, workspace_id: int, actor: str, task_id: int) -> None:
    """Remove a task a person doesn't want (for example one Claude made).

    Nothing else points at tasks, so deleting is safe. The activity row keeps
    the title so Activity still shows what was removed and by whom.
    """
    task = get_task(session, workspace_id, task_id)
    activity.record(session, workspace_id, actor, "delete_task", "task", task.id,
                    {"title": task.title, "account_id": task.account_id})
    session.delete(task)
    session.flush()


def tasks_by_signal(session: Session, workspace_id: int, signal_ids: list[int]) -> dict[int, Task]:
    """The first task created from each signal, so cards can show 'Task created'."""
    if not signal_ids:
        return {}
    stmt = select(Task).where(Task.workspace_id == workspace_id, Task.signal_id.in_(signal_ids)).order_by(Task.id)
    out: dict[int, Task] = {}
    for task in session.scalars(stmt):
        out.setdefault(task.signal_id, task)
    return out
