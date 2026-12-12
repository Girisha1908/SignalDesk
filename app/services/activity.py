"""The activity log: one row per write, by Claude or a person."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Activity


def record(session: Session, workspace_id: int, actor: str, action: str, entity: str,
           entity_id: int | None, detail: dict | None = None) -> Activity:
    """Add one activity row. actor is "claude" or a user id; action is the
    MCP tool name for Claude, or a short verb for people."""
    row = Activity(workspace_id=workspace_id, actor=actor, action=action, entity=entity,
                   entity_id=entity_id, detail_json=detail or {})
    session.add(row)
    session.flush()
    return row


def recent(session: Session, workspace_id: int, limit: int = 50) -> list[Activity]:
    stmt = (select(Activity).where(Activity.workspace_id == workspace_id)
            .order_by(Activity.created_at.desc(), Activity.id.desc()).limit(limit))
    return list(session.scalars(stmt))
