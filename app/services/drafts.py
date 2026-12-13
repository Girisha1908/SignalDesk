"""Personal "planned" / "shipped" emails written by Claude, sent by a person.

No AI inside: Claude reads the request through MCP (get_request_contacts),
writes the emails in the user's own Claude, and stores them here with
save_email_drafts. They are only drafts:

- Request detail shows each one in the email preview ("Drafted by Claude"),
  where a team member may edit it ("Drafted by Claude · edited by <name>").
- Sending stays the admin's "Confirm and send" (services/outbox.queue), with
  the same one-email-per-contact rule. Anyone without a draft gets the plain
  template, so sending works with or without drafts.
- No MCP tool can send email, change a status or approve a draft.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EmailDraft, OutboxEmail, RequestEvidence, Signal, Source, User
from app.services import NotFound, ServiceError, activity
from app.services.requests import follow_merge, get_request

DRAFT_KINDS = ("planned", "shipped")
SUBJECT_MAX = 120
BODY_MAX = 2000
# Plain text only: anything that looks like an HTML tag is refused.
HTML_TAG = re.compile(r"<\s*/?\s*[a-zA-Z][^>]*>")


@dataclass
class DraftIn:
    contact_id: int
    subject: str
    body: str


# ---- Reads -------------------------------------------------------------------


def linked_contacts(session: Session, workspace_id: int, request_id: int):
    """(contact, account name) for every notify contact on the request's
    evidence accounts, with or without an email (same rule as the preview)."""
    from app.services import outbox

    return (outbox.linked_contacts(session, workspace_id, request_id, with_email=True)
            + outbox.linked_contacts(session, workspace_id, request_id, with_email=False))


def account_quotes(session: Session, workspace_id: int, request_id: int) -> dict[int, list[dict]]:
    """The exact quotes behind the request, grouped by account, oldest first,
    with the source kind and the date it was said."""
    stmt = (select(Signal, Source)
            .join(RequestEvidence, RequestEvidence.signal_id == Signal.id)
            .join(Source, Source.id == Signal.source_id)
            .where(RequestEvidence.request_id == request_id, RequestEvidence.workspace_id == workspace_id)
            .order_by(Source.occurred_at, Signal.id))
    quotes: dict[int, list[dict]] = {}
    for sig, src in session.execute(stmt):
        quotes.setdefault(sig.account_id, []).append(
            {"quote": sig.quote, "source_kind": src.kind, "said_on": src.occurred_at.date().isoformat()})
    return quotes


def request_contacts(session: Session, workspace_id: int, request_id: int) -> dict:
    """What Claude needs to write personal emails: the request and, for each
    linked contact, what their account said in their own words."""
    req = follow_merge(session, workspace_id, get_request(session, workspace_id, request_id))
    quotes = account_quotes(session, workspace_id, req.id)
    contacts = [{"contact_id": c.id, "name": c.name, "contact_email": c.email, "account": account_name,
                 "account_id": c.account_id, "can_draft": c.email is not None,
                 "quotes": quotes.get(c.account_id, [])}
                for c, account_name in linked_contacts(session, workspace_id, req.id)]
    return {"request_id": req.id, "title": req.title, "portal_title": req.portal_title or req.title,
            "status": req.status, "portal_note": req.portal_note, "contacts": contacts}


def drafts_for(session: Session, workspace_id: int, request_id: int, kind: str) -> dict[int, EmailDraft]:
    """Unsent drafts for a request and kind, by contact id."""
    rows = session.scalars(select(EmailDraft).where(EmailDraft.workspace_id == workspace_id,
                                                    EmailDraft.request_id == request_id, EmailDraft.kind == kind))
    return {d.contact_id: d for d in rows}


def get_draft(session: Session, workspace_id: int, draft_id: int) -> EmailDraft:
    draft = session.scalar(select(EmailDraft).where(EmailDraft.id == draft_id,
                                                    EmailDraft.workspace_id == workspace_id))
    if not draft:
        raise NotFound(f"No email draft {draft_id} in this workspace.")
    return draft


def editor_name(session: Session, draft: EmailDraft) -> str | None:
    """The person who last edited a draft, or None if it is Claude's text."""
    if not draft.edited_by or not draft.edited_by.isdigit():
        return None
    user = session.get(User, int(draft.edited_by))
    return (user.name or user.email) if user else None


# ---- Writes ------------------------------------------------------------------


def check_text(subject: str, body: str) -> tuple[str, str]:
    """Trimmed subject and body, or a ServiceError Claude or a person can fix."""
    subject, body = (subject or "").strip(), (body or "").strip()
    if not subject or not body:
        raise ServiceError("Each draft needs a subject and a body.")
    if "\n" in subject or "\r" in subject:
        raise ServiceError("The subject must be one line.")
    if len(subject) > SUBJECT_MAX:
        raise ServiceError(f"The subject is {len(subject)} characters; keep it to {SUBJECT_MAX}.")
    if len(body) > BODY_MAX:
        raise ServiceError(f"The body is {len(body)} characters; keep it to {BODY_MAX}.")
    if HTML_TAG.search(subject) or HTML_TAG.search(body):
        raise ServiceError("Plain text only: remove the HTML tags.")
    return subject, body


def save_drafts(session: Session, workspace_id: int, actor: str, request_id: int, kind: str,
                drafts: list[DraftIn]) -> dict:
    """Store Claude's drafts (all or nothing). Each contact must be linked to
    the request, have an email and not have had this email yet. A new draft
    replaces the unsent one for that contact and kind. Never sends."""
    if kind not in DRAFT_KINDS:
        raise ServiceError("kind must be planned or shipped.")
    if not drafts:
        raise ServiceError("Pass at least one draft.")
    req = follow_merge(session, workspace_id, get_request(session, workspace_id, request_id))
    linked = {c.id: (c, account_name) for c, account_name in linked_contacts(session, workspace_id, req.id)}
    sent = set(session.scalars(select(OutboxEmail.contact_id).where(
        OutboxEmail.request_id == req.id, OutboxEmail.kind == kind)))

    checked, seen = [], set()
    for d in drafts:
        if d.contact_id in seen:
            raise ServiceError(f"Contact {d.contact_id} appears twice. Send one draft per contact.")
        seen.add(d.contact_id)
        if d.contact_id not in linked:
            raise ServiceError(f"Contact {d.contact_id} is not linked to request {req.id}. "
                               "Use the contact_ids from get_request_contacts.")
        contact, _ = linked[d.contact_id]
        if not contact.email:
            raise ServiceError(f"{contact.name} has no email yet, so there is nothing to draft. "
                               "A person adds the address in SignalDesk.")
        if contact.id in sent:
            raise ServiceError(f"{contact.name} has already had the {kind} email for this request.")
        checked.append((contact, *check_text(d.subject, d.body)))

    existing = drafts_for(session, workspace_id, req.id, kind)
    now = datetime.now(timezone.utc)
    for contact, subject, body in checked:
        draft = existing.get(contact.id)
        if draft is None:
            draft = EmailDraft(workspace_id=workspace_id, request_id=req.id, contact_id=contact.id, kind=kind,
                               created_by=actor, created_at=now)
            session.add(draft)
        draft.subject, draft.body, draft.edited_by, draft.updated_at = subject, body, None, now
        draft.created_by = actor
    session.flush()
    activity.record(session, workspace_id, actor, "save_email_drafts", "feature_request", req.id,
                    {"title": req.title, "kind": kind, "to": [c.email for c, _, _ in checked]})
    return {"request": req, "kind": kind, "saved": [{"contact_id": c.id, "name": c.name, "contact_email": c.email}
                                                    for c, _, _ in checked]}


def edit_draft(session: Session, workspace_id: int, actor: str, draft_id: int, subject: str,
               body: str) -> EmailDraft:
    """A person changes a draft's text. Their version is what gets sent."""
    draft = get_draft(session, workspace_id, draft_id)
    subject, body = check_text(subject, body)
    if (subject, body) != (draft.subject, draft.body):
        draft.subject, draft.body = subject, body
        draft.edited_by, draft.updated_at = actor, datetime.now(timezone.utc)
        session.flush()
        activity.record(session, workspace_id, actor, "edit_email_draft", "feature_request", draft.request_id,
                        {"kind": draft.kind, "contact_id": draft.contact_id, "subject": subject})
    return draft


def delete_sent(session: Session, workspace_id: int, request_id: int, kind: str, contact_ids: list[int]) -> None:
    """Drop drafts once their emails are queued (the outbox keeps the text)."""
    for draft in drafts_for(session, workspace_id, request_id, kind).values():
        if draft.contact_id in contact_ids:
            session.delete(draft)
    session.flush()
