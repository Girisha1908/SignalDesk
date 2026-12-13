"""Small HTMX updates for the team app, under /app/x/...

Every handler calls a service (which records activity with the person's
user id as actor), commits, and returns a partial or an HX-Refresh /
HX-Redirect header. ServiceError becomes a 400 with a readable message
(see main.py), which base.html shows as a toast.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from app import auth, db
from app.auth import admin_user, team_user
from app.models import User, Workspace
from app.routes.team import task_context
from app.services import ServiceError
from app.services import categories as category_service
from app.services import digest as digest_service
from app.services import inbox as inbox_service
from app.services import outbox as outbox_service
from app.services import requests as request_service
from app.services import signals as signal_service
from app.services import tasks as task_service
from app.services import users as user_service
from app.views import signal_cards, templates
from scripts import seed as seed_script

router = APIRouter(prefix="/app/x")


def actor(user: User) -> str:
    return str(user.id)


def partial(request: Request, name: str, **context) -> HTMLResponse:
    return templates.TemplateResponse(request, name, {"request": request, **context})


def refresh() -> Response:
    """Tell HTMX to reload the page (used after list-level changes)."""
    return Response(status_code=204, headers={"HX-Refresh": "true"})


def redirect(url: str) -> Response:
    return Response(status_code=204, headers={"HX-Redirect": url})


# ---- Signals ------------------------------------------------------------------


def signal_partial(request: Request, session: Session, ws_id: int, signal_id: int, as_: str,
                   request_id: int | None) -> HTMLResponse:
    """Re-render a signal as a card (Signals page) or an evidence item (request page)."""
    sig = signal_service.get_signal(session, ws_id, signal_id)
    if as_ == "evidence" and request_id:
        req = request_service.get_request(session, ws_id, request_id)
        evidence = next(e for e in request_service.evidence_for(session, ws_id, req.id) if e.signal.id == sig.id)
        return partial(request, "team/partials/evidence_item.html", e=evidence, r=req)
    return partial(request, "team/partials/signal_card.html", c=signal_cards(session, ws_id, [sig])[0])


def optional_int(value: str | None) -> int | None:
    return int(value) if value not in (None, "") else None


@router.get("/signals/{signal_id}")
def signal_view(request: Request, signal_id: int, user: User = Depends(team_user),
                session: Session = Depends(db.get_session)):
    """Cancel an edit: show the card (?as=card) or evidence item (?as=evidence)."""
    params = request.query_params
    return signal_partial(request, session, user.workspace_id, signal_id, params.get("as", "card"),
                          optional_int(params.get("request_id")))


@router.get("/signals/{signal_id}/edit")
def signal_edit_form(request: Request, signal_id: int, user: User = Depends(team_user),
                     session: Session = Depends(db.get_session)):
    ws_id = user.workspace_id
    sig = signal_service.get_signal(session, ws_id, signal_id)
    cats = [c for c in category_service.list_categories(session, ws_id)
            if c.status != "archived" and category_service.fits(c, sig.type)]
    return partial(request, "team/partials/signal_edit.html", s=sig, categories=cats,
                   as_=request.query_params.get("as", "card"),
                   request_id=optional_int(request.query_params.get("request_id")))


@router.post("/signals/dismiss")
def dismiss(request: Request, signal_ids: list[int] = Form(default=[]), user: User = Depends(team_user),
            session: Session = Depends(db.get_session)):
    if not signal_ids:
        raise ServiceError("Select at least one signal to dismiss.")
    signal_service.dismiss_signals(session, user.workspace_id, actor(user), signal_ids)
    session.commit()
    return refresh()


@router.post("/signals/{signal_id}")
def signal_save(request: Request, signal_id: int, title: str = Form(None), priority: str = Form(None),
                tag: str = Form(None), category_id: str = Form(None), user: User = Depends(team_user),
                session: Session = Depends(db.get_session)):
    ws_id = user.workspace_id
    signal_service.update_signal(session, ws_id, actor(user), signal_id, title=title, priority=priority, tag=tag,
                                 category_id=optional_int(category_id))
    session.commit()
    params = request.query_params
    return signal_partial(request, session, ws_id, signal_id, params.get("as", "card"),
                          optional_int(params.get("request_id")))


@router.post("/signals/{signal_id}/task")
def signal_to_task(request: Request, signal_id: int, user: User = Depends(team_user),
                   session: Session = Depends(db.get_session)):
    """One click: turn an opportunity or risk into an Action Centre task."""
    ws_id = user.workspace_id
    sig = signal_service.get_signal(session, ws_id, signal_id)
    task_service.create_task(session, ws_id, actor(user), sig.account_id, f"Follow up: {sig.title}",
                             signal_id=sig.id, owner_user_id=user.id)
    session.commit()
    return signal_partial(request, session, ws_id, sig.id, "card", None)


# ---- Requests -----------------------------------------------------------------

REQUEST_FIELDS = ("title", "description", "why_needed", "urgency", "classification", "impact_type", "status",
                  "portal_note", "portal_title")


@router.post("/requests/push-all")
def push_all(status: str = Form(""), q: str = Form(""), user: User = Depends(admin_user),
             session: Session = Depends(db.get_session)):
    """Admin: make every non-new request in the filtered list visible."""
    status = status if status in request_service.REQUEST_STATUSES_ORDER else None
    request_service.push_all_to_portal(session, user.workspace_id, actor(user), status, q or None)
    session.commit()
    return refresh()


@router.post("/requests/{request_id}/field")
async def request_field(request: Request, request_id: int, user: User = Depends(team_user),
                        session: Session = Depends(db.get_session)):
    """Save one edited field (HTMX sends just the changed input)."""
    form = await request.form()
    fields = {k: v for k, v in form.items() if k in REQUEST_FIELDS}
    if not fields:
        raise ServiceError("Nothing to save.")
    request_service.update_request(session, user.workspace_id, actor(user), request_id, **fields)
    session.commit()
    if form.get("refresh") or "status" in fields or "urgency" in fields or "classification" in fields:
        return refresh()  # header chips and pills change too
    return HTMLResponse('<span class="saved-flash text-on-priority-high">Saved</span>')


@router.post("/requests/{request_id}/portal")
def request_portal(request: Request, request_id: int, visible: str = Form(...), user: User = Depends(admin_user),
                   session: Session = Depends(db.get_session)):
    """Admin only: switch one request's portal visibility."""
    req = request_service.set_portal_visible(session, user.workspace_id, actor(user), request_id, visible == "true")
    session.commit()
    macro = templates.env.get_template("components/ui.html").module.portal_switch
    return HTMLResponse(str(macro(req, True)))


@router.post("/requests/{request_id}/notify")
def request_notify(request_id: int, background: BackgroundTasks, kind: str = Form(""),
                   user: User = Depends(admin_user), session: Session = Depends(db.get_session)):
    """Admin confirms the email preview: queue the emails, then send them in a
    background task so the page never waits on SMTP. kind="update" sends the
    progress note instead of the status email."""
    ids = outbox_service.queue(session, user.workspace_id, actor(user), request_id, kind or None)
    session.commit()
    if ids:
        background.add_task(outbox_service.send_queued, ids)
    return refresh()


@router.post("/email-drafts/{draft_id}")
def email_draft_edit(draft_id: int, subject: str = Form(""), body: str = Form(""), user: User = Depends(team_user),
                     session: Session = Depends(db.get_session)):
    """A team member edits Claude's draft before an admin sends it. Their
    text is what goes out; the draft is then labelled "edited by <name>"."""
    from app.services import drafts as draft_service

    draft_service.edit_draft(session, user.workspace_id, actor(user), draft_id, subject, body)
    session.commit()
    return refresh()


@router.post("/digest/send")
def digest_send(background: BackgroundTasks, user: User = Depends(admin_user),
                session: Session = Depends(db.get_session)):
    """Admin: send this week's digest now to every admin and member who has not
    had it (same outbox and same once-a-week rule as the Monday cron)."""
    ids = digest_service.queue(session, user.workspace_id, actor(user))
    session.commit()
    background.add_task(outbox_service.send_queued, ids)
    return refresh()


@router.post("/requests/{request_id}/merge")
def request_merge(request_id: int, target_id: int = Form(...), user: User = Depends(team_user),
                  session: Session = Depends(db.get_session)):
    target = request_service.merge_requests(session, user.workspace_id, actor(user), request_id, target_id)
    session.commit()
    return redirect(f"/app/requests/{target.id}")


# ---- Inbox ----------------------------------------------------------------------

UPLOAD_TYPES = (".txt", ".vtt", ".md")


@router.post("/inbox")
async def inbox_add(kind: str = Form("call"), title: str = Form(""), text: str = Form(""),
                    account_id: str = Form(""), file: UploadFile | None = File(None),
                    user: User = Depends(team_user), session: Session = Depends(db.get_session)):
    """Add to inbox: pasted text, or a .txt / .vtt / .md upload (max 200 KB)."""
    body = text
    if file is not None and file.filename:
        if not file.filename.lower().endswith(UPLOAD_TYPES):
            raise ServiceError("Upload a .txt, .vtt or .md file.")
        raw = await file.read(quotes_limit() + 1)
        if len(raw) > quotes_limit():
            raise ServiceError("The file is over 200 KB.")
        body = raw.decode("utf-8", errors="replace")
        title = title or file.filename
    inbox_service.add_item(session, user.workspace_id, actor(user), kind, title, body, optional_int(account_id))
    session.commit()
    return refresh()


def quotes_limit() -> int:
    from app.services import quotes
    return quotes.MAX_BODY_CHARS


# ---- Accounts -------------------------------------------------------------------


@router.post("/accounts/{account_id}/arr")
def account_arr(account_id: int, arr: str = Form(""), user: User = Depends(team_user),
                session: Session = Depends(db.get_session)):
    """Admins and members: set an account's ARR (whole units of the workspace
    currency). Empty means "not set" (stored NULL, never 0)."""
    from app.services import accounts as account_service

    value = arr.replace(",", "").strip()
    if value and not value.isdigit():
        raise ServiceError("Enter ARR as a whole number, e.g. 1800000.")
    account_service.set_arr(session, user.workspace_id, actor(user), account_id, int(value) if value else None,
                            action="edit_account_arr")
    session.commit()
    return refresh()




@router.post("/accounts/{account_id}/segment")
def account_segment(account_id: int, segment: str = Form(""), user: User = Depends(admin_user),
                    session: Session = Depends(db.get_session)):
    """Admin only: set an account's segment (size tier). Empty clears it."""
    from app.services import accounts as account_service

    account_service.set_segment(session, user.workspace_id, actor(user), account_id, segment)
    session.commit()
    return refresh()

@router.post("/accounts/{account_id}/contacts")
def contact_add(account_id: int, name: str = Form(...), email: str = Form(...), user: User = Depends(admin_user),
                session: Session = Depends(db.get_session)):
    """Admin only: add a contact who can get planned / shipped emails. If a
    contact with this name was saved without an email, the address is added to it."""
    from app.services import contacts as contact_service

    address = contact_service.clean_email(email)
    if not address:
        raise ServiceError("Enter an email address.")
    if contact_service.find_by_email(session, user.workspace_id, account_id, address):
        raise ServiceError("That email is already a contact on this account.")
    contact_service.add_contact(session, user.workspace_id, actor(user), account_id, name, address,
                                action="add_contact")
    session.commit()
    return refresh()


@router.post("/contacts/{contact_id}/email")
def contact_email(contact_id: int, email: str = Form(...), user: User = Depends(admin_user),
                  session: Session = Depends(db.get_session)):
    """Admin only: add the missing email of a contact Claude saved from a
    transcript that named them without an address."""
    from app.services import contacts as contact_service

    contact_service.set_email(session, user.workspace_id, actor(user), contact_id, email)
    session.commit()
    return refresh()


@router.post("/contacts/{contact_id}/notify")
def contact_notify(contact_id: int, notify: str = Form(...), user: User = Depends(admin_user),
                   session: Session = Depends(db.get_session)):
    """Admin only: switch customer emails on or off for one contact."""
    from app.services import contacts as contact_service

    contact_service.set_notify(session, user.workspace_id, actor(user), contact_id, notify == "true")
    session.commit()
    return refresh()

# ---- Tasks ----------------------------------------------------------------------


def task_partial(request: Request, session: Session, ws_id: int, task) -> HTMLResponse:
    return partial(request, "team/partials/task_row.html", t=task, **task_context(session, ws_id))


@router.post("/tasks/{task_id}/done")
def task_done(request: Request, task_id: int, done: str = Form(...), user: User = Depends(team_user),
              session: Session = Depends(db.get_session)):
    task = task_service.set_done(session, user.workspace_id, actor(user), task_id, done == "true")
    session.commit()
    return task_partial(request, session, user.workspace_id, task)


@router.post("/tasks/{task_id}/delete")
def task_delete(task_id: int, user: User = Depends(team_user), session: Session = Depends(db.get_session)):
    """Delete a task. Reloads the page so the menu count and empty state update."""
    task_service.delete_task(session, user.workspace_id, actor(user), task_id)
    session.commit()
    return refresh()


@router.post("/tasks/{task_id}/owner")
def task_owner(request: Request, task_id: int, owner_user_id: str = Form(""), user: User = Depends(team_user),
               session: Session = Depends(db.get_session)):
    task = task_service.set_owner(session, user.workspace_id, actor(user), task_id, optional_int(owner_user_id))
    session.commit()
    return task_partial(request, session, user.workspace_id, task)


# ---- Settings: categories, logins, demo reset ---------------------------------------


@router.post("/categories")
def category_add(name: str = Form(...), applies_to: str = Form(...), user: User = Depends(team_user),
                 session: Session = Depends(db.get_session)):
    category_service.add_category(session, user.workspace_id, actor(user), name, applies_to)
    session.commit()
    return refresh()


@router.post("/categories/{category_id}/rename")
def category_rename(category_id: int, name: str = Form(...), user: User = Depends(team_user),
                    session: Session = Depends(db.get_session)):
    category_service.rename_category(session, user.workspace_id, actor(user), category_id, name)
    session.commit()
    return refresh()


@router.post("/categories/{category_id}/{verb}")
def category_status(category_id: int, verb: str, user: User = Depends(team_user),
                    session: Session = Depends(db.get_session)):
    actions = {"approve": category_service.approve, "reject": category_service.reject,
               "archive": category_service.archive}
    if verb not in actions:
        raise ServiceError("Unknown category action.")
    actions[verb](session, user.workspace_id, actor(user), category_id)
    session.commit()
    return refresh()


@router.post("/customer-logins")
def customer_login_create(account_id: int = Form(...), email: str = Form(...), name: str = Form(""),
                          password: str = Form(...), user: User = Depends(admin_user),
                          session: Session = Depends(db.get_session)):
    user_service.create_customer_login(session, user.workspace_id, actor(user), account_id, email, name, password)
    session.commit()
    return refresh()


@router.post("/try-claude/dismiss")
def try_claude_dismiss(user: User = Depends(admin_user), session: Session = Depends(db.get_session)):
    """Hide the Overview "Try it in Claude" panel for this admin (an activity row,
    so Reset demo data brings it back). Returns nothing to swap in."""
    user_service.dismiss_try_panel(session, user.workspace_id, user.id)
    session.commit()
    return HTMLResponse("")


@router.post("/reset-demo")
def reset_demo(request: Request, user: User = Depends(admin_user), session: Session = Depends(db.get_session)):
    """Admin only: re-run the seed so evaluators start clean. The seed rebuilds
    users too, so everyone is logged out. Only the demo workspace can be reset."""
    ws = session.get(Workspace, user.workspace_id)
    if ws.slug != seed_script.WORKSPACE_SLUG:
        raise ServiceError("Only the demo workspace can be reset.")
    seed_script.seed_from_env(session)
    session.commit()
    auth.log_out(request)
    return redirect("/app/login?reset=1")
