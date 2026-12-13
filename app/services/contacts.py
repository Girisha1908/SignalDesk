"""Customer contacts: the people at an account who get "planned", "shipped"
and "update" emails (see outbox.py).

Two ways in:
- Claude, through the MCP tool add_contact, when a source names someone at
  the customer: with their email when the source shows it (e.g. an email's
  From line), else with no email. Addresses are never guessed.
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


def clean_email(email: str | None) -> str | None:
    """Lower-cased address, or None when none was given. Refuses a malformed one."""
    email = (email or "").strip().lower()
    if not email:
        return None
    if not EMAIL.match(email):
        raise ServiceError("Enter a valid email address, e.g. priya@customer.com.")
    return email


def find_by_email(session: Session, workspace_id: int, account_id: int, email: str) -> AccountContact | None:
    return session.scalar(select(AccountContact).where(
        AccountContact.workspace_id == workspace_id, AccountContact.account_id == account_id,
        func.lower(AccountContact.email) == email))


def find_by_name(session: Session, workspace_id: int, account_id: int, name: str) -> AccountContact | None:
    return session.scalar(select(AccountContact).where(
        AccountContact.workspace_id == workspace_id, AccountContact.account_id == account_id,
        func.lower(AccountContact.name) == name.lower()).order_by(AccountContact.id))


def add_contact(session: Session, workspace_id: int, actor: str, account_id: int, name: str,
                email: str | None = None, action: str = "add_contact") -> tuple[AccountContact, bool]:
    """Return (contact, created).

    - With an email: the same address on the same account is one contact. If
      a contact with this name was saved earlier without an email, the
      address is filled in on it.
    - Without an email (a transcript named the person but gave no address):
      saved with no email, once per name; it is never emailed until a person
      adds the address. Emails are never guessed.
    """
    acc = get_account(session, workspace_id, account_id)
    name = (name or "").strip()
    if not name:
        raise ServiceError("Contact name is required.")
    email = clean_email(email)

    if email:
        existing = find_by_email(session, workspace_id, acc.id, email)
        if existing:
            return existing, False
        nameless = find_by_name(session, workspace_id, acc.id, name)
        if nameless and nameless.email is None:
            set_email(session, workspace_id, actor, nameless.id, email, action=action)
            return nameless, False
    else:
        existing = find_by_name(session, workspace_id, acc.id, name)
        if existing:
            return existing, False

    contact = AccountContact(workspace_id=workspace_id, account_id=acc.id, name=name[:200], email=email,
                             notify=True)
    session.add(contact)
    session.flush()
    activity.record(session, workspace_id, actor, action, "account", acc.id,
                    {"contact": name, "email": email, "account": acc.name, "account_id": acc.id})
    return contact, True


def set_email(session: Session, workspace_id: int, actor: str, contact_id: int, email: str,
              action: str = "set_contact_email") -> AccountContact:
    """Add (or correct) a contact's email address."""
    contact = get_contact(session, workspace_id, contact_id)
    email = clean_email(email)
    if not email:
        raise ServiceError("Enter an email address.")
    other = find_by_email(session, workspace_id, contact.account_id, email)
    if other and other.id != contact.id:
        raise ServiceError(f"{email} is already saved for {other.name} on this account.")
    if contact.email != email:
        old = contact.email
        contact.email = email
        session.flush()
        activity.record(session, workspace_id, actor, action, "account", contact.account_id,
                        {"contact": contact.name, "email": email, "was": old, "account_id": contact.account_id})
    return contact


def set_notify(session: Session, workspace_id: int, actor: str, contact_id: int, notify: bool) -> AccountContact:
    """People only: switch whether this contact gets customer emails."""
    contact = get_contact(session, workspace_id, contact_id)
    contact.notify = notify
    session.flush()
    activity.record(session, workspace_id, actor, "set_contact_notify", "account", contact.account_id,
                    {"contact": contact.name, "notify": notify})
    return contact

