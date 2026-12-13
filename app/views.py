"""Template setup and small display helpers shared by the team app and portal."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config
from app.models import Account, Activity, SignalCategory, User, Workspace
from app.services import requests as request_service
from app.services import inbox as inbox_service
from app.services import tasks as task_service
from app.services import workspace as workspace_service

TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=TEMPLATES_DIR)

# Dates are shown in India Standard Time: the demo workspace is in India.
DISPLAY_TZ = timezone(timedelta(hours=5, minutes=30))


# ---- Formatting -------------------------------------------------------------


def local(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(DISPLAY_TZ)


def fmt_date(value: datetime | date | None) -> str:
    """12 Nov 2026"""
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = local(value)
    return f"{value.day} {value:%b %Y}"


def fmt_time(dt: datetime | None) -> str:
    """10:42"""
    return local(dt).strftime("%H:%M") if dt else ""


def time_ago(dt: datetime | None) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    seconds = (datetime.now(timezone.utc) - dt).total_seconds()
    if seconds < 60:
        return "just now"
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {unit}{'' if n == 1 else 's'} ago"
    return "just now"


def money(amount: int | None, currency: str = "INR") -> str:
    """Indian formatting for INR: 4200000 -> ₹42L, 12000000 -> ₹1.2Cr."""
    if amount is None:
        return "—"
    if currency != "INR":
        return f"{currency} {amount:,}"
    for size, suffix in ((1_00_00_000, "Cr"), (1_00_000, "L")):
        if amount >= size:
            value = f"{amount / size:.1f}".removesuffix(".0")
            return f"₹{value}{suffix}"
    return f"₹{amount:,}"


def request_arr(arr: int | None, not_set: int, accounts: int, currency: str = "INR") -> str:
    """A request's ARR from its KNOWN account revenue: "₹51L", "₹18L + 2
    accounts not set", or "Not set" when no account behind it has ARR yet.
    Unknown revenue is never shown as ₹0."""
    if accounts == 0 or not_set >= accounts:
        return "Not set"
    known = money(arr or 0, currency)
    if not_set:
        return f"{known} + {not_set} account{'' if not_set == 1 else 's'} not set"
    return known


def account_arr(arr: int | None, currency: str = "INR") -> str:
    """One account's ARR, or "Not set" when nobody has entered it (NULL)."""
    return "Not set" if arr is None else money(arr, currency)


def initials(name: str) -> str:
    """Zippy Rides -> ZR"""
    words = [w for w in name.split() if w[:1].isalnum()]
    return "".join(w[0] for w in words[:2]).upper() or "?"


# ---- Pills --------------------------------------------------------------------

PILL = "inline-flex items-center rounded-full px-2.5 py-0.5 font-label text-label-sm whitespace-nowrap"
PILL_COLOURS = {
    "high": "bg-priority-high text-on-priority-high",
    "medium": "bg-priority-medium text-on-priority-medium",
    "low": "bg-priority-low text-on-priority-low",
}
# Status colours follow the Stitch design system: Building green, New amber,
# Planned grey; Shipped uses the link blue, Declined grey.
STATUS_COLOURS = {
    "new": PILL_COLOURS["medium"],
    "planned": PILL_COLOURS["low"],
    "building": PILL_COLOURS["high"],
    "shipped": "bg-link/10 text-link",
    "declined": PILL_COLOURS["low"],
}
CLASSIFICATION_LABELS = {"blocker": "Blocker", "scale_blocker": "Scale blocker", "nice_to_have": "Nice to have"}


def priority_class(priority: str) -> str:
    return f"{PILL} {PILL_COLOURS.get(priority, PILL_COLOURS['low'])}"


def status_class(status: str) -> str:
    return f"{PILL} {STATUS_COLOURS.get(status, PILL_COLOURS['low'])}"


templates.env.filters.update(date=fmt_date, time=fmt_time, ago=time_ago, initials=initials, money=money,
                             account_arr=account_arr)
templates.env.globals.update(request_arr=request_arr)
templates.env.globals.update(
    priority_class=priority_class,
    status_class=status_class,
    classification_label=lambda c: CLASSIFICATION_LABELS.get(c, c or ""),
    base_url=config.BASE_URL,
    REQUEST_STATUSES=request_service.REQUEST_STATUSES_ORDER,
)


# ---- Shell (left menu) ----------------------------------------------------------


def shell(request: Request, session: Session, user: User, active: str, **extra) -> dict:
    """Context every team page needs: workspace, user, menu counts, active item."""
    ws = session.get(Workspace, user.workspace_id)
    counts = workspace_service.open_counts(session, ws.id)
    menu_counts = {
        "requests": counts["open_requests"],
        "signals": counts["open_opportunities"] + counts["open_risks"],
        "accounts": workspace_service.account_count(session, ws.id),
        "tasks": counts["open_tasks"],
        "inbox": inbox_service.unprocessed_count(session, ws.id),
    }
    return {"request": request, "workspace": ws, "user": user, "active": active,
            "menu_counts": menu_counts, **extra}


# ---- Lookups used by several pages ---------------------------------------------


def account_names(session: Session, workspace_id: int) -> dict[int, str]:
    return dict(session.execute(select(Account.id, Account.name).where(Account.workspace_id == workspace_id)).all())


def category_map(session: Session, workspace_id: int) -> dict[int, SignalCategory]:
    rows = session.scalars(select(SignalCategory).where(SignalCategory.workspace_id == workspace_id))
    return {c.id: c for c in rows}


def user_names(session: Session, workspace_id: int) -> dict[int, str]:
    return dict(session.execute(select(User.id, User.name).where(User.workspace_id == workspace_id)).all())


def signal_cards(session: Session, workspace_id: int, signals: list) -> list[dict]:
    """Everything a signal card shows: account, category, and any task made from it."""
    names = account_names(session, workspace_id)
    cats = category_map(session, workspace_id)
    tasks = task_service.tasks_by_signal(session, workspace_id, [s.id for s in signals])
    return [{"signal": s, "account": names.get(s.account_id, ""), "category": cats.get(s.category_id),
             "task": tasks.get(s.id)} for s in signals]


def activity_lines(session: Session, workspace_id: int, rows: list[Activity]) -> list[dict]:
    """Activity rows ready to show: who, what, and a link to the thing written."""
    names = user_names(session, workspace_id)
    lines = []
    for row in rows:
        detail = row.detail_json or {}
        is_claude = row.actor == "claude"
        actor = "Claude" if is_claude else names.get(int(row.actor), "Someone") if row.actor.isdigit() else row.actor
        lines.append({"row": row, "actor": actor, "is_claude": is_claude,
                      "label": activity_label(row, detail), "url": activity_url(row, detail)})
    return lines


def activity_label(row: Activity, detail: dict) -> str:
    for key in ("title", "name", "fact", "email", "merged", "subject"):
        if detail.get(key):
            return str(detail[key])
    return f"{row.entity} {row.entity_id or ''}".strip()


def activity_url(row: Activity, detail: dict) -> str | None:
    if row.entity == "feature_request" and row.entity_id:
        return f"/app/requests/{row.entity_id}"
    if row.entity == "signal" and detail.get("type") in ("opportunity", "risk"):
        return f"/app/signals?type={detail['type']}#signal-{row.entity_id}"
    if row.entity == "task":
        return "/app/tasks"
    if row.entity == "outbox_email" and row.entity_id:
        return f"/app/outbox/{row.entity_id}"
    if row.entity == "inbox_item":
        return "/app/inbox"
    if row.entity == "digest":
        return "/app/digest"
    if row.entity == "signal_category":
        return "/app/settings#categories"
    if row.entity == "account" and row.entity_id:
        return f"/app/accounts/{row.entity_id}"
    if detail.get("account_id"):
        return f"/app/accounts/{detail['account_id']}"
    return None
