"""Team members and customer portal logins. People only: no MCP tool calls this."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import auth
from app.models import User
from app.services import ServiceError, activity
from app.services.accounts import get_account

MIN_PASSWORD_LENGTH = 8


def default_owner_id(session: Session, workspace_id: int) -> int | None:
    """Owner for a task Claude creates: the workspace's first admin. MCP calls
    carry a workspace key, not a person, so the admin stands in for whoever
    asked; people reassign the task in the Action Centre."""
    return session.scalar(select(User.id).where(User.workspace_id == workspace_id, User.role == "admin")
                          .order_by(User.id).limit(1))


def team_members(session: Session, workspace_id: int) -> list[User]:
    return list(session.scalars(select(User).where(User.workspace_id == workspace_id,
                                                   User.role.in_(("admin", "member"))).order_by(User.id)))


def customer_logins(session: Session, workspace_id: int) -> list[User]:
    return list(session.scalars(select(User).where(User.workspace_id == workspace_id,
                                                   User.role == "customer").order_by(User.id)))


def create_customer_login(session: Session, workspace_id: int, actor: str, account_id: int, email: str,
                          name: str, password: str) -> User:
    """Admin only (checked by the route). The customer sees only this account."""
    acc = get_account(session, workspace_id, account_id)
    email = (email or "").strip().lower()
    if "@" not in email:
        raise ServiceError("Enter a valid email address.")
    if len(password or "") < MIN_PASSWORD_LENGTH:
        raise ServiceError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if session.scalar(select(User).where(func.lower(User.email) == email)):
        raise ServiceError("A login with that email already exists.")
    user = User(workspace_id=workspace_id, email=email, name=(name or "").strip() or acc.name,
                password_hash=auth.hash_password(password), role="customer", account_id=acc.id)
    session.add(user)
    session.flush()
    activity.record(session, workspace_id, actor, "create_customer_login", "user", user.id,
                    {"email": email, "account": acc.name})
    return user


# ---- "Try it in Claude" panel (Overview, admins only) ----------------------------

TRY_PANEL_DISMISSED = "dismiss_try_in_claude"


def try_panel_dismissed(session: Session, workspace_id: int, user_id: int) -> bool:
    """True once this user dismissed the panel. Kept as an activity row, so
    "Reset demo data" (which rebuilds the workspace) shows it again."""
    from app.models import Activity

    stmt = select(Activity.id).where(Activity.workspace_id == workspace_id, Activity.actor == str(user_id),
                                     Activity.action == TRY_PANEL_DISMISSED)
    return session.scalar(stmt.limit(1)) is not None


def dismiss_try_panel(session: Session, workspace_id: int, user_id: int) -> None:
    if not try_panel_dismissed(session, workspace_id, user_id):
        activity.record(session, workspace_id, str(user_id), TRY_PANEL_DISMISSED, "user", user_id,
                        {"title": "Hid the getting-started prompts on Overview"})
