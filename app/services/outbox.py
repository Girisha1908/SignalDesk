"""'Planned' and 'shipped' emails that close the loop with customers.

Flow (people only; no MCP tool can reach this):
1. A person sets a request's status to planned or shipped.
2. Request detail shows a preview: who will be emailed (contacts with
   notify=true on the accounts in the request's evidence), subject and body.
3. An admin confirms: rows are queued in outbox_emails (one per contact and
   kind; the unique key stops repeats).
4. A background task sends them: SMTP if configured (sent / failed), else
   status "logged" so the demo works without an email account.

"update" is a progress note for planned or building requests that customers
have waited on ("Waiting on us"). Unlike planned / shipped it may be sent
again later; the preview only holds back contacts emailed in the last day.

Templates are plain text with placeholders. No AI. For planned / shipped,
a contact may instead have a personal draft Claude wrote through MCP
(services/drafts.py); the preview and the send use it, and anyone without
one gets the template.
"""

import smtplib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config, db
from app.models import AccountContact, Account, OutboxEmail, RequestEvidence, Signal, Workspace
from app.services import ServiceError, activity
from app.services import drafts as draft_service
from app.services.requests import get_request

# Last line of every customer email (template or Claude's draft). Plain text,
# so the landing page link is the bare URL; mail apps make it clickable.
FOOTER = f"Sent with SignalDesk · {config.BASE_URL}/"
TEMPLATES = {
    "planned": ("Update on your request: {portal_title}",
                "Hi {name}, you asked for {portal_title}. It's now planned. {portal_note} — {workspace_name}"),
    "shipped": ("It's live: {portal_title}",
                "Hi {name}, you asked for {portal_title}, and it's now live. {portal_note} — {workspace_name}"),
    "update": ("Update on your request: {portal_title}",
               "Hi {name}, a quick update on {portal_title}: it's {status_words}. {portal_note} — {workspace_name}"),
}
# Statuses an "update" email can be sent for, and how the body says them.
UPDATE_WORDS = {"planned": "planned", "building": "being built now"}


def email_mode() -> str:
    """'smtp' when SMTP is configured, else 'logged' (demo mode)."""
    return "smtp" if config.SMTP_HOST and config.SMTP_FROM else "logged"


@dataclass
class Draft:
    contact: AccountContact
    account_name: str
    subject: str
    body: str
    already_queued: bool
    draft_id: int | None = None      # set when Claude wrote this one (EmailDraft)
    edited_by_name: str | None = None  # the person who last edited Claude's draft
    draft_body: str | None = None      # the draft's body without the footer, for the edit form


def render(kind: str, name: str, portal_title: str, portal_note: str | None, workspace_name: str,
           status: str = "") -> tuple[str, str]:
    """Fill a template. A missing note leaves no gap."""
    subject_t, body_t = TEMPLATES[kind]
    values = {"name": name, "portal_title": portal_title, "portal_note": (portal_note or "").strip(),
              "workspace_name": workspace_name, "status_words": UPDATE_WORDS.get(status, status)}
    body = " ".join(body_t.format(**values).split())  # collapse the gap when the note is empty
    return subject_t.format(**values), f"{body}\n\n{FOOTER}"


def linked_contacts(session: Session, workspace_id: int, request_id: int, with_email: bool):
    """Contacts with notify=true on accounts linked to the request's evidence,
    either those with an email address or those still missing one."""
    account_ids = select(Signal.account_id).join(RequestEvidence, RequestEvidence.signal_id == Signal.id).where(
        RequestEvidence.request_id == request_id, RequestEvidence.workspace_id == workspace_id)
    has_email = AccountContact.email.is_not(None) if with_email else AccountContact.email.is_(None)
    stmt = (select(AccountContact, Account.name)
            .join(Account, Account.id == AccountContact.account_id)
            .where(AccountContact.workspace_id == workspace_id, AccountContact.notify.is_(True),
                   AccountContact.account_id.in_(account_ids), has_email)
            .order_by(Account.name, AccountContact.id))
    return list(session.execute(stmt).all())


def recipients(session: Session, workspace_id: int, request_id: int) -> list[tuple[AccountContact, str]]:
    """Who can be emailed: linked contacts that have an address."""
    return linked_contacts(session, workspace_id, request_id, with_email=True)


def missing_emails(session: Session, workspace_id: int, request_id: int) -> list[tuple[AccountContact, str]]:
    """Linked contacts with no address yet: the preview asks a person to add one.
    They are never emailed, and no address is ever guessed."""
    return linked_contacts(session, workspace_id, request_id, with_email=False)


def email_kind(status: str, wanted: str | None = None) -> str | None:
    """Which email the preview shows: "update" when asked for and the request
    is planned or building, else the status email (planned / shipped), else None."""
    if wanted == "update" and status in UPDATE_WORDS:
        return "update"
    return status if status in ("planned", "shipped") else None


def preview(session: Session, workspace_id: int, request_id: int,
            wanted: str | None = None) -> tuple[str | None, list[Draft]]:
    """(kind, drafts) for the request's current status. kind is None unless
    the status is planned or shipped, or an update was asked for (see email_kind)."""
    req = get_request(session, workspace_id, request_id)
    kind = email_kind(req.status, wanted)
    if kind is None:
        return None, []
    ws = session.get(Workspace, workspace_id)
    done = select(OutboxEmail.contact_id).where(OutboxEmail.request_id == req.id, OutboxEmail.kind == kind)
    if kind == "update":  # updates repeat; only hold back today's
        done = done.where(OutboxEmail.created_at >= datetime.now(timezone.utc) - timedelta(days=1))
    queued = set(session.scalars(done))
    written = draft_service.drafts_for(session, workspace_id, req.id, kind) if kind in draft_service.DRAFT_KINDS else {}
    drafts = []
    for contact, account_name in recipients(session, workspace_id, req.id):
        own = written.get(contact.id)
        if own:  # Claude's personal draft (maybe edited by a person)
            drafts.append(Draft(contact, account_name, own.subject, f"{own.body}\n\n{FOOTER}",
                                contact.id in queued, own.id, draft_service.editor_name(session, own), own.body))
            continue
        subject, body = render(kind, contact.name, req.portal_title or req.title, req.portal_note, ws.name,
                               req.status)
        drafts.append(Draft(contact, account_name, subject, body, contact.id in queued))
    return kind, drafts


def queue(session: Session, workspace_id: int, actor: str, request_id: int, wanted: str | None = None) -> list[int]:
    """Admin confirmed: queue one email per contact not yet emailed for this
    request and status (or for today's update). Returns the new outbox ids
    (send them afterwards)."""
    kind, drafts = preview(session, workspace_id, request_id, wanted)
    if kind is None:
        raise ServiceError("Emails go out only when a request is planned or shipped.")
    new = [d for d in drafts if not d.already_queued]
    rows = [OutboxEmail(workspace_id=workspace_id, request_id=request_id, contact_id=d.contact.id, kind=kind,
                        to_email=d.contact.email, subject=d.subject, body_text=d.body, status="queued")
            for d in new]
    session.add_all(rows)
    session.flush()
    if rows:
        activity.record(session, workspace_id, actor, "queue_emails", "feature_request", request_id,
                        {"kind": kind, "to": [r.to_email for r in rows], "title": get_request(
                            session, workspace_id, request_id).title,
                         "claude_drafts": sum(1 for d in new if d.draft_id)})
        if kind in draft_service.DRAFT_KINDS:
            draft_service.delete_sent(session, workspace_id, request_id, kind, [d.contact.id for d in new])
    return [r.id for r in rows]


def deliver(row: OutboxEmail) -> None:
    """Send one email with smtplib, or just mark it logged in demo mode."""
    now = datetime.now(timezone.utc)
    if email_mode() == "logged":
        row.status, row.sent_at = "logged", now
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = config.SMTP_FROM, row.to_email, row.subject
    msg.set_content(row.body_text)
    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=20) as smtp:
            smtp.starttls()
            if config.SMTP_USER:
                smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
            smtp.send_message(msg)
        row.status, row.sent_at, row.error = "sent", now, None
    except Exception as exc:  # noqa: BLE001 - any SMTP problem is recorded on the row
        row.status, row.error = "failed", f"{type(exc).__name__}: {exc}"[:1000]


def send_queued(outbox_ids: list[int]) -> None:
    """Background task: deliver queued emails in a fresh session."""
    session = db.new_session()
    try:
        for row in session.scalars(select(OutboxEmail).where(OutboxEmail.id.in_(outbox_ids),
                                                             OutboxEmail.status == "queued")):
            deliver(row)
            activity.record(session, row.workspace_id, "system", f"email_{row.status}", "outbox_email", row.id,
                            {"to": row.to_email, "subject": row.subject})
            session.commit()
    finally:
        session.close()


def list_outbox(session: Session, workspace_id: int, limit: int = 200) -> list[OutboxEmail]:
    return list(session.scalars(select(OutboxEmail).where(OutboxEmail.workspace_id == workspace_id)
                                .order_by(OutboxEmail.created_at.desc(), OutboxEmail.id.desc()).limit(limit)))


def get_email(session: Session, workspace_id: int, email_id: int) -> OutboxEmail:
    row = session.scalar(select(OutboxEmail).where(OutboxEmail.id == email_id,
                                                   OutboxEmail.workspace_id == workspace_id))
    if not row:
        from app.services import NotFound
        raise NotFound(f"No email {email_id} in this workspace.")
    return row
