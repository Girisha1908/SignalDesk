"""Per-workspace signal categories (expansion, competitor, ...).

Claude can use active categories and suggest new ones. Only people approve,
rename or archive them (those functions come with the Settings page).
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import SignalCategory
from app.services import ServiceError, activity

# Defaults for a brand-new workspace: (name, applies_to).
DEFAULT_CATEGORIES = [
    ("expansion", "opportunity"),
    ("upsell", "opportunity"),
    ("renewal", "both"),
    ("integration", "opportunity"),
    ("competitor", "risk"),
    ("adoption", "risk"),
    ("other", "both"),
]


def clean_name(name: str) -> str:
    """Categories are stored lower-case and trimmed, e.g. " Expansion " -> "expansion"."""
    return " ".join(name.split()).lower()


def create_defaults(session: Session, workspace_id: int, actor: str) -> list[SignalCategory]:
    """Give a new workspace the default active categories."""
    rows = [SignalCategory(workspace_id=workspace_id, name=name, applies_to=applies_to,
                           status="active", created_by=actor)
            for name, applies_to in DEFAULT_CATEGORIES]
    session.add_all(rows)
    session.flush()
    activity.record(session, workspace_id, actor, "create_default_categories", "signal_category", None,
                    {"names": [r.name for r in rows]})
    return rows


def list_categories(session: Session, workspace_id: int, status: str | None = None) -> list[SignalCategory]:
    stmt = select(SignalCategory).where(SignalCategory.workspace_id == workspace_id)
    if status:
        stmt = stmt.where(SignalCategory.status == status)
    return list(session.scalars(stmt.order_by(SignalCategory.name)))


def find_by_name(session: Session, workspace_id: int, name: str) -> SignalCategory | None:
    """Case-insensitive lookup inside one workspace."""
    stmt = select(SignalCategory).where(SignalCategory.workspace_id == workspace_id,
                                        func.lower(SignalCategory.name) == clean_name(name))
    return session.scalar(stmt)


def fits(category: SignalCategory, signal_type: str) -> bool:
    return category.applies_to in (signal_type, "both")


def resolve_for_signal(session: Session, workspace_id: int, actor: str, signal_type: str,
                       category: str | None, suggested_category: str | None) -> SignalCategory | None:
    """Pick the category for a new signal.

    - Request-type signals need no category (one given is still honoured).
    - `category` must be an active category that applies to this type.
    - Otherwise `suggested_category` is used: an existing category of that
      name is reused, or a new one is created with status "suggested".
    """
    if category:
        found = find_by_name(session, workspace_id, category)
        if found and found.status == "active" and fits(found, signal_type):
            return found
        if not suggested_category:
            raise ServiceError(unknown_category_message(session, workspace_id, signal_type, category))

    if suggested_category:
        return suggest(session, workspace_id, actor, signal_type, suggested_category)

    if signal_type == "request":
        return None
    raise ServiceError(
        f"A {signal_type} needs a category. " + valid_list(session, workspace_id, signal_type)
        + " If none fits, pass suggested_category instead."
    )


def suggest(session: Session, workspace_id: int, actor: str, signal_type: str, name: str) -> SignalCategory:
    """Reuse a category with this name, or create it as "suggested"."""
    name = clean_name(name)
    if not name:
        raise ServiceError("suggested_category is empty.")
    existing = find_by_name(session, workspace_id, name)
    if existing:
        if existing.status == "archived":
            raise ServiceError(f'Category "{name}" was archived by the team. '
                               + valid_list(session, workspace_id, signal_type))
        return existing  # active, or already suggested and waiting for approval

    row = SignalCategory(workspace_id=workspace_id, name=name, applies_to=signal_type,
                         status="suggested", created_by=actor)
    session.add(row)
    session.flush()
    activity.record(session, workspace_id, actor, "suggest_category", "signal_category", row.id,
                    {"name": name, "applies_to": signal_type})
    return row


def valid_list(session: Session, workspace_id: int, signal_type: str) -> str:
    names = [c.name for c in list_categories(session, workspace_id, "active") if fits(c, signal_type)]
    return f"Active {signal_type} categories: {', '.join(names) or 'none'}."


def unknown_category_message(session: Session, workspace_id: int, signal_type: str, name: str) -> str:
    return (f'"{clean_name(name)}" is not an active {signal_type} category in this workspace. '
            + valid_list(session, workspace_id, signal_type)
            + " Use one of these, or pass suggested_category if none fits.")


# ---- Managed by people in Settings (never by MCP tools) ---------------------


def get_category(session: Session, workspace_id: int, category_id: int) -> SignalCategory:
    cat = session.scalar(select(SignalCategory).where(SignalCategory.id == category_id,
                                                      SignalCategory.workspace_id == workspace_id))
    if not cat:
        raise ServiceError(f"No category {category_id} in this workspace.")
    return cat


def check_applies_to(applies_to: str) -> None:
    if applies_to not in ("opportunity", "risk", "both"):
        raise ServiceError("applies_to must be opportunity, risk or both.")


def add_category(session: Session, workspace_id: int, actor: str, name: str, applies_to: str) -> SignalCategory:
    name = clean_name(name)
    if not name:
        raise ServiceError("Category name is required.")
    check_applies_to(applies_to)
    if find_by_name(session, workspace_id, name):
        raise ServiceError(f'A category called "{name}" already exists.')
    row = SignalCategory(workspace_id=workspace_id, name=name, applies_to=applies_to, status="active",
                         created_by=actor)
    session.add(row)
    session.flush()
    activity.record(session, workspace_id, actor, "add_category", "signal_category", row.id, {"name": name})
    return row


def rename_category(session: Session, workspace_id: int, actor: str, category_id: int, name: str) -> SignalCategory:
    cat = get_category(session, workspace_id, category_id)
    name = clean_name(name)
    if not name:
        raise ServiceError("Category name is required.")
    clash = find_by_name(session, workspace_id, name)
    if clash and clash.id != cat.id:
        raise ServiceError(f'A category called "{name}" already exists.')
    old = cat.name
    cat.name = name
    session.flush()
    activity.record(session, workspace_id, actor, "rename_category", "signal_category", cat.id,
                    {"from": old, "to": name})
    return cat


def set_status(session: Session, workspace_id: int, actor: str, category_id: int, status: str,
               action: str) -> SignalCategory:
    """Approve (active), archive or reject (archived) a category. Signals keep
    their category; an archived one is just no longer offered to Claude."""
    cat = get_category(session, workspace_id, category_id)
    cat.status = status
    session.flush()
    activity.record(session, workspace_id, actor, action, "signal_category", cat.id, {"name": cat.name})
    return cat


def approve(session: Session, workspace_id: int, actor: str, category_id: int) -> SignalCategory:
    return set_status(session, workspace_id, actor, category_id, "active", "approve_category")


def reject(session: Session, workspace_id: int, actor: str, category_id: int) -> SignalCategory:
    return set_status(session, workspace_id, actor, category_id, "archived", "reject_category")


def archive(session: Session, workspace_id: int, actor: str, category_id: int) -> SignalCategory:
    return set_status(session, workspace_id, actor, category_id, "archived", "archive_category")
