"""Team app pages at /app. Admins and members only; customers get 403.

Pages only read. Changes go through app/routes/htmx.py, which calls services.
"""

import csv
import io
from datetime import datetime, timedelta, timezone
from itertools import groupby

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import auth, config, db
from app.auth import team_user
from app.models import Activity, FeatureRequest, Signal, User, Workspace
from app.services import accounts as account_service
from app.services import activity as activity_service
from app.services import categories as category_service
from app.services import contacts as contact_service
from app.services import digest as digest_service
from app.services import inbox as inbox_service
from app.services import outbox as outbox_service
from app.services import requests as request_service
from app.services import signals as signal_service
from app.services import tasks as task_service
from app.services import users as user_service
from app.services import waiting as waiting_service
from app.services import workspace as workspace_service
from app.views import (account_names, activity_lines, fmt_date, shell, signal_cards, templates)

router = APIRouter(prefix="/app")


def render(name: str, context: dict, status_code: int = 200):
    return templates.TemplateResponse(context["request"], name, context, status_code=status_code)


# ---- Login ------------------------------------------------------------------


@router.get("/login")
def login_page(request: Request, reset: str | None = None):
    notice = "Demo data was reset. Log in again." if reset else None
    return templates.TemplateResponse(request, "team/login.html", {"notice": notice})


@router.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form(""),
          session: Session = Depends(db.get_session)):
    user = auth.authenticate(session, email, password)
    if user is None:
        return templates.TemplateResponse(request, "team/login.html",
                                          {"error": "Wrong email or password.", "email": email}, status_code=401)
    if user.role not in auth.TEAM_ROLES:
        return templates.TemplateResponse(
            request, "team/login.html",
            {"error": "This is the team login. Customers sign in at the customer portal.", "email": email},
            status_code=403)
    auth.log_in(request, user)
    return RedirectResponse("/app", status_code=303)


@router.post("/logout")
def logout(request: Request):
    auth.log_out(request)
    return RedirectResponse("/app/login", status_code=303)


# ---- Overview ---------------------------------------------------------------


def overview_metrics(session: Session, ws_id: int) -> dict:
    """The four metric cards. Computed, never stored."""
    rows = request_service.list_requests(session, ws_id)
    open_rows = [r for r in rows if r.request.status not in workspace_service.CLOSED_REQUEST_STATUSES]
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    signals = session.scalars(select(Signal).where(Signal.workspace_id == ws_id, Signal.status != "dismissed")).all()
    opps = [s for s in signals if s.type == "opportunity"]
    risks = [s for s in signals if s.type == "risk"]
    # Verified % = share of signals whose quote was found word for word in its source.
    verified = round(100 * sum(1 for s in signals if s.quote_status == "verified") / len(signals)) if signals else 0
    waiting = waiting_service.waiting_items(session, ws_id)
    return {
        "open_requests": len(open_rows),
        "new_this_week": sum(1 for r in open_rows if r.request.created_at >= week_ago),
        "opportunities": len(opps), "high_opportunities": sum(1 for s in opps if s.priority == "high"),
        "risks": len(risks), "high_risks": sum(1 for s in risks if s.priority == "high"),
        "verified_pct": verified,
        "open_arr": request_service.open_request_arr(session, ws_id),
        "waiting": len(waiting), "waiting_arr": waiting_service.waiting_arr(waiting),
        "stale_after_days": config.STALE_AFTER_DAYS,
        "arr_at_risk": digest_service.arr_at_risk(session, ws_id),
    }


@router.get("")
def overview(request: Request, user: User = Depends(team_user), session: Session = Depends(db.get_session)):
    ws_id = user.workspace_id
    top = request_service.list_requests(session, ws_id)[:5]
    lines = activity_lines(session, ws_id, activity_service.recent(session, ws_id, limit=5))
    # "Try it in Claude": admins only, until they dismiss it (comes back after Reset demo data).
    show_try = user.role == "admin" and not user_service.try_panel_dismissed(session, ws_id, user.id)
    return render("team/overview.html", shell(request, session, user, "overview", page_title="Overview",
                                              m=overview_metrics(session, ws_id), top_requests=top, lines=lines,
                                              show_try=show_try))


# ---- Requests ---------------------------------------------------------------

STATUS_TABS = [(s, s.capitalize()) for s in request_service.REQUEST_STATUSES_ORDER]
WAITING_TAB = "waiting"  # ?status=waiting lists "Waiting on us" pairs instead of requests


@router.get("/requests")
def requests_page(request: Request, status: str | None = None, q: str | None = None, sort: str = "arr",
                  days: int | None = None, user: User = Depends(team_user),
                  session: Session = Depends(db.get_session)):
    """?days=7 keeps requests created in the last 7 days (the digest's
    "New requests" card links here)."""
    ws_id = user.workspace_id
    visible, total = request_service.portal_counts(session, ws_id)
    if status == WAITING_TAB:
        return render("team/requests.html", shell(
            request, session, user, "requests", page_title="Requests", rows=[], status=WAITING_TAB, q=None,
            sort="arr", status_tabs=STATUS_TABS, visible=visible, total=total, push_count=0,
            waiting=waiting_service.waiting_items(session, ws_id), stale_after_days=config.STALE_AFTER_DAYS))
    status = status if status in request_service.REQUEST_STATUSES_ORDER else None
    sort = sort if sort in request_service.SORTS else "arr"
    rows = request_service.list_requests(session, ws_id, status, q, sort)
    days = days if days and days > 0 else None
    if days:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        rows = [row for row in rows if row.request.created_at >= since]
    return render("team/requests.html", shell(
        request, session, user, "requests", page_title="Requests", rows=rows, status=status, q=q, sort=sort,
        days=days,
        status_tabs=STATUS_TABS, visible=visible, total=total,
        push_count=len(request_service.push_all_candidates(rows)),
        arr_not_set=account_service.arr_not_set_count(session, ws_id)))


def request_accounts(evidence: list) -> list[tuple[int, str]]:
    """Distinct (account id, name) behind a request, in evidence order."""
    seen = {}
    for e in evidence:
        seen.setdefault(e.signal.account_id, e.account_name)
    return list(seen.items())


@router.get("/requests/{request_id}")
def request_detail(request: Request, request_id: int, email: str | None = None, user: User = Depends(team_user),
                   session: Session = Depends(db.get_session)):
    ws_id = user.workspace_id
    req = request_service.get_request(session, ws_id, request_id)
    evidence = request_service.evidence_for(session, ws_id, req.id)
    visible, total = request_service.portal_counts(session, ws_id)
    # ?email=update shows the "update" email preview ("Send update" on Waiting on us).
    email_kind, email_drafts = outbox_service.preview(session, ws_id, req.id, email)
    email_missing = outbox_service.missing_emails(session, ws_id, req.id) if email_kind else []
    targets = [r for r in request_service.live_requests(session, ws_id) if r.id != req.id]
    targets.sort(key=lambda r: r.title.lower())
    return render("team/request_detail.html", shell(
        request, session, user, "requests", page_title=req.title, page_width="max-w-6xl", r=req,
        evidence=evidence, stats=request_service.stats_for(session, ws_id, [req.id])[req.id],
        duplicates=[] if req.merged_into_id else request_service.possible_duplicates(session, ws_id, req.title,
                                                                                    exclude_id=req.id),
        email_kind=email_kind, email_drafts=email_drafts, email_missing=email_missing,
        accounts=request_accounts(evidence), visible=visible, total=total, merge_targets=targets))


@router.get("/requests/{request_id}/evidence.csv")
def evidence_csv(request_id: int, user: User = Depends(team_user), session: Session = Depends(db.get_session)):
    """CSV export of every quote behind a request."""
    ws_id = user.workspace_id
    req = request_service.get_request(session, ws_id, request_id)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["request", "account", "source_kind", "source_title", "source_date", "quote", "tag", "signal_title"])
    for e in request_service.evidence_for(session, ws_id, req.id):
        writer.writerow([req.title, e.account_name, e.source.kind, e.source.title, fmt_date(e.source.occurred_at),
                         e.signal.quote, e.signal.tag, e.signal.title])
    filename = f"signaldesk-request-{req.id}-evidence.csv"
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ---- Signals ----------------------------------------------------------------


@router.get("/signals")
def signals_page(request: Request, type: str = "opportunity", category: int | None = None,
                 user: User = Depends(team_user), session: Session = Depends(db.get_session)):
    ws_id = user.workspace_id
    signal_type = type if type in ("opportunity", "risk") else "opportunity"
    signals = signal_service.list_signals(session, ws_id, signal_type, category)
    cats = [c for c in category_service.list_categories(session, ws_id)
            if c.status != "archived" and category_service.fits(c, signal_type)]
    counts = {t: len(signal_service.list_signals(session, ws_id, t)) for t in ("opportunity", "risk")}
    return render("team/signals.html", shell(
        request, session, user, "signals", page_title="Signals", type=signal_type, category_id=category,
        filter_categories=cats, counts=counts, cards=signal_cards(session, ws_id, signals)))


# ---- Accounts ---------------------------------------------------------------


@router.get("/accounts")
def accounts_page(request: Request, arr: str | None = None, user: User = Depends(team_user),
                  session: Session = Depends(db.get_session)):
    """?arr=missing lists only accounts with no ARR entered yet."""
    rows = account_service.account_rows(session, user.workspace_id)
    missing_only = arr == "missing"
    if missing_only:
        rows = [r for r in rows if r["account"].arr is None]
    return render("team/accounts.html", shell(request, session, user, "accounts", page_title="Accounts", rows=rows,
                                              missing_only=missing_only))


def account_evidence(session: Session, ws_id: int, account_id: int) -> list[dict]:
    """Requests this account backs, each with this account's quotes."""
    from app.models import RequestEvidence, Source

    stmt = (select(FeatureRequest, Signal, Source)
            .join(RequestEvidence, RequestEvidence.request_id == FeatureRequest.id)
            .join(Signal, Signal.id == RequestEvidence.signal_id)
            .join(Source, Source.id == Signal.source_id)
            .where(RequestEvidence.workspace_id == ws_id, Signal.account_id == account_id,
                   FeatureRequest.merged_into_id.is_(None))
            .order_by(FeatureRequest.id, Source.occurred_at))
    items: dict[int, dict] = {}
    for req, sig, src in session.execute(stmt):
        items.setdefault(req.id, {"request": req, "quotes": []})["quotes"].append((sig, src))
    return list(items.values())


@router.get("/accounts/{account_id}")
def account_detail(request: Request, account_id: int, user: User = Depends(team_user),
                   session: Session = Depends(db.get_session)):
    ws_id = user.workspace_id
    acc = account_service.get_account(session, ws_id, account_id)
    row = next(r for r in account_service.account_rows(session, ws_id) if r["account"].id == acc.id)
    signals = session.scalars(select(Signal).where(Signal.workspace_id == ws_id, Signal.account_id == acc.id,
                                                   Signal.type != "request", Signal.status != "dismissed")
                              .order_by(Signal.created_at.desc())).all()
    return render("team/account_detail.html", shell(
        request, session, user, "accounts", page_title=acc.name, account=acc, row=row,
        open_tasks=len(task_service.open_tasks(session, ws_id, acc.id)),
        people=account_service.people_with_facts(session, ws_id, acc.id),
        cards=signal_cards(session, ws_id, list(signals)),
        evidence=account_evidence(session, ws_id, acc.id),
        sources=account_service.sources_for(session, ws_id, acc.id),
        contacts=contact_service.list_contacts(session, ws_id, acc.id)))


# ---- Source (full text, quote highlighted) ------------------------------------------


@router.get("/sources/{source_id}")
def source_page(request: Request, source_id: int, signal: int | None = None, user: User = Depends(team_user),
                session: Session = Depends(db.get_session)):
    """The full source text. With ?signal=<id>, that signal's quote is highlighted
    (the exact span, or the closest match)."""
    from app.services import quotes

    ws_id = user.workspace_id
    src = signal_service.get_source(session, ws_id, source_id)
    sig = signal_service.get_signal(session, ws_id, signal) if signal else None
    if sig and sig.source_id != src.id:
        sig = None
    body = src.body or ""
    parts = (body, "", "")
    verdict = quotes.check(sig.quote, body) if sig else None
    if verdict and verdict.start is not None:
        parts = (body[:verdict.start], body[verdict.start:verdict.end], body[verdict.end:])
    return render("team/source.html", shell(
        request, session, user, "accounts", page_title=src.title, source=src, signal=sig, verdict=verdict,
        parts=parts, account=account_service.get_account(session, ws_id, src.account_id)))


# ---- Action Centre ------------------------------------------------------------


def task_context(session: Session, ws_id: int) -> dict:
    """Lookups a task row needs."""
    titles = dict(session.execute(select(Signal.id, Signal.title).where(Signal.workspace_id == ws_id)).all())
    return {"team": user_service.team_members(session, ws_id), "accounts": account_names(session, ws_id),
            "signal_titles": titles, "claude_tasks": task_service.created_by_claude(session, ws_id)}


@router.get("/tasks")
def tasks_page(request: Request, user: User = Depends(team_user), session: Session = Depends(db.get_session)):
    ws_id = user.workspace_id
    return render("team/tasks.html", shell(request, session, user, "tasks", page_title="Action Centre",
                                           tasks=task_service.list_tasks(session, ws_id),
                                           **task_context(session, ws_id)))


# ---- Inbox ----------------------------------------------------------------------


@router.get("/inbox")
def inbox_page(request: Request, tab: str = "unprocessed", user: User = Depends(team_user),
               session: Session = Depends(db.get_session)):
    """Calls, transcripts and emails waiting for Claude ("Process my SignalDesk inbox")."""
    ws_id = user.workspace_id
    tab = tab if tab in ("unprocessed", "processed") else "unprocessed"
    statuses = ("unprocessed",) if tab == "unprocessed" else ("processed", "ignored")
    items = inbox_service.list_items(session, ws_id, statuses, limit=200)
    if tab == "processed":
        items.reverse()  # newest first
    accounts = account_service.list_accounts(session, ws_id)
    counts = {t: len(inbox_service.list_items(session, ws_id, s, limit=1000))
              for t, s in (("unprocessed", ("unprocessed",)), ("processed", ("processed", "ignored")))}
    return render("team/inbox.html", shell(request, session, user, "inbox", page_title="Inbox", tab=tab,
                                           items=items, accounts=accounts, counts=counts,
                                           account_names={a.id: a.name for a in accounts}))


# ---- Outbox ---------------------------------------------------------------------


@router.get("/outbox")
def outbox_page(request: Request, user: User = Depends(team_user), session: Session = Depends(db.get_session)):
    ws_id = user.workspace_id
    titles = dict(session.execute(select(FeatureRequest.id, FeatureRequest.title)
                                  .where(FeatureRequest.workspace_id == ws_id)).all())
    return render("team/outbox.html", shell(request, session, user, "outbox", page_title="Outbox",
                                            emails=outbox_service.list_outbox(session, ws_id), titles=titles,
                                            mode=outbox_service.email_mode()))


@router.get("/outbox/{email_id}")
def outbox_email(request: Request, email_id: int, user: User = Depends(team_user),
                 session: Session = Depends(db.get_session)):
    ws_id = user.workspace_id
    email = outbox_service.get_email(session, ws_id, email_id)
    req = request_service.get_request(session, ws_id, email.request_id) if email.request_id else None
    return render("team/outbox_email.html", shell(request, session, user, "outbox", page_title=email.subject,
                                                  email=email, req=req))


# ---- Monday digest ---------------------------------------------------------------


@router.get("/digest")
def digest_page(request: Request, user: User = Depends(team_user), session: Session = Depends(db.get_session)):
    """This week's digest as it would be emailed. Admins can send it now."""
    ws_id = user.workspace_id
    d = digest_service.build(session, ws_id)
    sent = digest_service.sent_this_week(session, ws_id, d.week)
    people = digest_service.recipients(session, ws_id)
    return render("team/digest.html", shell(request, session, user, "digest", page_title="Monday digest", d=d,
                                            people=people, sent=sent, mode=outbox_service.email_mode(),
                                            stale_after_days=config.STALE_AFTER_DAYS))


# ---- Activity -----------------------------------------------------------------


@router.get("/activity")
def activity_page(request: Request, user: User = Depends(team_user), session: Session = Depends(db.get_session)):
    ws_id = user.workspace_id
    lines = activity_lines(session, ws_id, activity_service.recent(session, ws_id, limit=300))
    days = [(day, list(group)) for day, group in groupby(lines, key=lambda l: fmt_date(l["row"].created_at))]
    return render("team/activity.html", shell(request, session, user, "activity", page_title="Activity", days=days))


# ---- Settings -------------------------------------------------------------------


def last_claude_write(session: Session, ws_id: int) -> datetime | None:
    stmt = select(Activity.created_at).where(Activity.workspace_id == ws_id, Activity.actor == "claude")
    return session.scalar(stmt.order_by(Activity.created_at.desc()).limit(1))


@router.get("/settings")
def settings_page(request: Request, user: User = Depends(team_user), session: Session = Depends(db.get_session)):
    ws_id = user.workspace_id
    ws = session.get(Workspace, ws_id)
    masked = "••••••••" + ws.api_key_last4  # only the last 4 characters are ever stored in clear
    accounts = account_service.list_accounts(session, ws_id)
    return render("team/settings.html", shell(
        request, session, user, "settings", page_title="Settings",
        mcp_url=f"{config.BASE_URL}/mcp", masked_path_url=f"{config.BASE_URL}/mcp/k/{masked}", masked_key=masked,
        last_claude_write=last_claude_write(session, ws_id), email_mode=outbox_service.email_mode(),
        categories=sorted(category_service.list_categories(session, ws_id),
                          key=lambda c: ({"suggested": 0, "active": 1, "archived": 2}[c.status], c.name)),
        accounts=accounts, account_names={a.id: a.name for a in accounts},
        customers=user_service.customer_logins(session, ws_id), team=user_service.team_members(session, ws_id)))
