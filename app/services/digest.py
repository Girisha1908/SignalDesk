"""Monday digest: a plain-text summary of the last 7 days for the team.

Contents (all SQL and dates, no AI):
- new requests created in the last 7 days, each with its ARR
- new risk signals in the last 7 days, and ARR at risk (the ARR of every
  account with an open risk signal, each account counted once)
- the top 3 open requests by ARR
- the "Waiting on us" list (app/services/waiting.py)

Sending goes through the outbox (kind "digest") to every admin and member:
SMTP when configured, otherwise logged. One digest per person per week: the
week is the Monday (IST) the digest falls in, and a partial unique index on
outbox_emails stops repeats. The portal never sees any of this.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import config
from app.models import Account, FeatureRequest, OutboxEmail, Signal, User, Workspace
from app.services import ServiceError, activity
from app.services import requests as request_service
from app.services import waiting as waiting_service
from app.views import account_arr, money, request_arr

IST = timezone(timedelta(hours=5, minutes=30))
DAYS = 7
CLOSED = ("shipped", "declined")
FOOTER = "Sent with SignalDesk"


@dataclass
class Digest:
    workspace_name: str
    currency: str
    week: date            # Monday (IST) of the digest's week
    since: datetime
    now: datetime
    new_requests: list[dict] = field(default_factory=list)   # {id, title, arr, status}
    new_risks: list[dict] = field(default_factory=list)      # {id, account, title, priority}
    arr_at_risk: int = 0
    top_requests: list[dict] = field(default_factory=list)   # {id, title, arr, status}
    waiting: list[dict] = field(default_factory=list)        # waiting.item_json rows
    text: str = ""


def week_of(now: datetime) -> date:
    """The Monday (in IST) of the week `now` falls in."""
    today = now.astimezone(IST).date()
    return today - timedelta(days=today.weekday())


def arr_at_risk(session: Session, workspace_id: int) -> int:
    """Sum of ARR over DISTINCT accounts with at least one open risk signal."""
    accounts = select(Signal.account_id).where(Signal.workspace_id == workspace_id, Signal.type == "risk",
                                               Signal.status == "open")
    total = session.scalar(select(func.coalesce(func.sum(Account.arr), 0))
                           .where(Account.workspace_id == workspace_id, Account.id.in_(accounts)))
    return int(total or 0)


def request_json(row: request_service.RequestRow) -> dict:
    return {"id": row.request.id, "title": row.request.title, "arr": row.arr, "arr_not_set": row.arr_missing,
            "accounts": row.accounts, "status": row.request.status}


def build(session: Session, workspace_id: int, now: datetime | None = None) -> Digest:
    """Collect the numbers for the 7 days up to `now` and render the text."""
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=DAYS)
    ws = session.get(Workspace, workspace_id)
    rows = request_service.list_requests(session, workspace_id)  # live requests, by ARR
    names = dict(session.execute(select(Account.id, Account.name).where(Account.workspace_id == workspace_id)).all())
    risks = session.scalars(select(Signal).where(Signal.workspace_id == workspace_id, Signal.type == "risk",
                                                 Signal.status != "dismissed", Signal.created_at >= since,
                                                 Signal.created_at <= now)
                            .order_by(Signal.created_at, Signal.id)).all()
    d = Digest(
        workspace_name=ws.name, currency=ws.currency, week=week_of(now), since=since, now=now,
        new_requests=[request_json(r) for r in rows if since <= r.request.created_at <= now],
        new_risks=[{"id": s.id, "account": names.get(s.account_id, ""), "title": s.title, "priority": s.priority}
                   for s in risks],
        arr_at_risk=arr_at_risk(session, workspace_id),
        top_requests=[request_json(r) for r in rows if r.request.status not in CLOSED][:3],
        waiting=[waiting_service.item_json(i) for i in waiting_service.waiting_items(session, workspace_id, now=now)],
    )
    d.text = render_text(d)
    return d


def arr_words(text: str) -> str:
    """"₹33L" -> "₹33L ARR"; "Not set" -> "ARR not set" (never ₹0)."""
    return "ARR not set" if text == "Not set" else f"{text} ARR"


def render_text(d: Digest) -> str:
    """The digest as plain text (the page, the email and get_digest all use it)."""
    m = lambda amount: money(amount, d.currency)  # noqa: E731 - short local helper
    req_arr = lambda r: arr_words(request_arr(r["arr"], r["arr_not_set"], r["accounts"], d.currency))  # noqa: E731
    day = lambda when: when.astimezone(IST).strftime("%d %b %Y")  # noqa: E731
    lines = [f"{d.workspace_name}: your week in SignalDesk", f"{day(d.since)} to {day(d.now)}", ""]

    lines.append(f"New requests ({len(d.new_requests)})")
    lines += [f"- {r['title']} ({req_arr(r)})" for r in d.new_requests] or ["- None this week"]
    lines.append("")

    lines.append(f"New risks ({len(d.new_risks)}). ARR at risk: {m(d.arr_at_risk)}")
    lines += [f"- {r['account']}: {r['title']} ({r['priority']})" for r in d.new_risks] or ["- None this week"]
    lines.append("")

    lines.append("Top requests by ARR")
    lines += [f"{n}. {r['title']} ({req_arr(r)}, {r['status']})"
              for n, r in enumerate(d.top_requests, 1)] or ["- No open requests"]
    lines.append("")

    lines.append(f"Waiting on us ({len(d.waiting)})")
    lines += [f"- {w['account']}: {w['request']} ({w['status']}, {w['days']} days, {arr_words(account_arr(w['arr'], d.currency))})"
              for w in d.waiting] or ["- Nobody is waiting"]
    lines += ["", f"Open SignalDesk: {config.BASE_URL}/app/digest", "", FOOTER]
    return "\n".join(lines)


def recipients(session: Session, workspace_id: int) -> list[User]:
    """Every admin and member of the workspace (never customers)."""
    return list(session.scalars(select(User).where(User.workspace_id == workspace_id,
                                                   User.role.in_(("admin", "member"))).order_by(User.id)))


def sent_this_week(session: Session, workspace_id: int, week: date) -> set[str]:
    stmt = select(OutboxEmail.to_email).where(OutboxEmail.workspace_id == workspace_id,
                                              OutboxEmail.kind == "digest", OutboxEmail.digest_week == week)
    return set(session.scalars(stmt))


def queue(session: Session, workspace_id: int, actor: str, now: datetime | None = None) -> list[int]:
    """Queue this week's digest for every admin and member who has not had it.
    Returns the new outbox ids (deliver them with outbox.send_queued). Raises
    ServiceError when everyone already has this week's digest."""
    d = build(session, workspace_id, now)
    done = sent_this_week(session, workspace_id, d.week)
    subject = f"Your week in SignalDesk: {d.week.strftime('%d %b %Y')}"
    rows = [OutboxEmail(workspace_id=workspace_id, kind="digest", to_email=u.email, subject=subject,
                        body_text=d.text, status="queued", digest_week=d.week)
            for u in recipients(session, workspace_id) if u.email not in done]
    if not rows:
        raise ServiceError("This week's digest has already gone to everyone.")
    session.add_all(rows)
    session.flush()
    activity.record(session, workspace_id, actor, "send_digest", "digest", None,
                    {"title": f"Monday digest, week of {d.week.isoformat()}", "to": [r.to_email for r in rows]})
    return [r.id for r in rows]


def digest_json(d: Digest) -> dict:
    """What get_digest returns to Claude."""
    return {"week": d.week.isoformat(), "since": d.since.isoformat(), "until": d.now.isoformat(),
            "currency": d.currency, "new_requests": d.new_requests, "new_risks": d.new_risks,
            "arr_at_risk": d.arr_at_risk, "top_requests": d.top_requests, "waiting": d.waiting, "text": d.text}
