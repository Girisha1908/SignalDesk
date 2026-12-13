"""Customer contacts: the people at an account who get "planned", "shipped"
and "update" emails (see outbox.py).

Two ways in:
- Claude, through the MCP tool add_contact, when a source names someone at
  the customer with an email address (e.g. an email's From line).
- People, on the Account page (admins add, and switch notify on or off).

There is no delete: outbox_emails.contact_id cascades, so deleting a contact
would erase their email history (and the "Waiting on us" clock). Switching
notify off stops future emails instead.

Adding a contact never sends anything: emails still need an admin's
"Confirm and send" on the request.
"""

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AccountContact
from app.services import NotFound, ServiceError, activity
from app.services.accounts import get_account

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def list_contacts(session: Session, workspace_id: int, account_id: int) -> list[AccountContact]:
    return list(session.scalars(
        select(AccountContact)
        .where(AccountContact.workspace_id == workspace_id, AccountContact.account_id == account_id)
        .order_by(AccountContact.name, AccountContact.id)))


def get_contact(session: Session, workspace_id: int, contact_id: int) -> AccountContact:
    contact = session.scalar(select(AccountContact).where(AccountContact.id == contact_id,
                                                          AccountContact.workspace_id == workspace_id))
    if not contact:
        raise NotFound(f"No contact {contact_id} in this workspace.")
    return contact


def add_contact(session: Session, workspace_id: int, actor: str, account_id: int, name: str, email: str,
                action: str = "add_contact") -> tuple[AccountContact, bool]:
    """Return (contact, created). The same email on the same account is one
    contact: a second call returns the existing one unchanged."""
    acc = get_account(session, workspace_id, account_id)
    email = (email or "").strip().lower()
    name = (name or "").strip()
    if not EMAIL.match(email):
        raise ServiceError("Enter a valid email address, e.g. priya@customer.com.")
    if not name:
        raise ServiceError("Contact name is required.")
    existing = session.scalar(select(AccountContact).where(
        AccountContact.workspace_id == workspace_id, AccountContact.account_id == acc.id,
        func.lower(AccountContact.email) == email))
    if existing:
        return existing, False
    contact = AccountContact(workspace_id=workspace_id, account_id=acc.id, name=name[:200], email=email,
                             notify=True)
    session.add(contact)
    session.flush()
    activity.record(session, workspace_id, actor, action, "account", acc.id,
                    {"contact": name, "email": email, "account": acc.name})
    return contact, True


def set_notify(session: Session, workspace_id: int, actor: str, contact_id: int, notify: bool) -> AccountContact:
    """People only: switch whether this contact gets customer emails."""
    contact = get_contact(session, workspace_id, contact_id)
    contact.notify = notify
    session.flush()
    activity.record(session, workspace_id, actor, "set_contact_notify", "account", contact.account_id,
                    {"contact": contact.name, "notify": notify})
    return contact

