"""Accounts and their people (stakeholders and person facts)."""

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import DEAL_ROLES, TAGS, Account, Person, PersonFact, Source, Workspace
from app.services import NotFound, ServiceError, activity


def get_account(session: Session, workspace_id: int, account_id: int) -> Account:
    acc = session.scalar(select(Account).where(Account.id == account_id, Account.workspace_id == workspace_id))
    if not acc:
        raise NotFound(f"No account {account_id} in this workspace. Use list_accounts to find it.")
    return acc


def list_accounts(session: Session, workspace_id: int, query: str | None = None) -> list[Account]:
    stmt = select(Account).where(Account.workspace_id == workspace_id)
    if query and query.strip():
        like = f"%{query.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(Account.name).like(like), func.lower(Account.domain).like(like)))
    return list(session.scalars(stmt.order_by(Account.name)))


def clean_domain(domain: str | None) -> str | None:
    """Normalise a domain: 'https://www.Zippy.demo/x' becomes 'zippy.demo'."""
    if not domain or not domain.strip():
        return None
    d = domain.strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.")
    return d.split("/")[0] or None


def find_match(session: Session, workspace_id: int, name: str, domain: str | None) -> Account | None:
    """An existing account with the same name (any case) or the same domain."""
    conditions = [func.lower(Account.name) == name.strip().lower()]
    if domain:
        conditions.append(func.lower(Account.domain) == domain)
    stmt = select(Account).where(Account.workspace_id == workspace_id, or_(*conditions))
    return session.scalars(stmt.order_by(Account.id)).first()


def upsert_account(session: Session, workspace_id: int, actor: str, name: str,
                   domain: str | None = None, segment: str | None = None,
                   action: str = "upsert_account") -> tuple[Account, bool]:
    """Return (account, created). Matches on name or domain before creating.
    A matched account with no segment gets the one passed in; an existing
    segment is never overwritten."""
    if not name or not name.strip():
        raise ServiceError("Account name is required.")
    domain = clean_domain(domain)
    segment = (segment or "").strip() or None
    existing = find_match(session, workspace_id, name, domain)
    if existing:
        if segment and not existing.segment:
            existing.segment = segment
            session.flush()
            activity.record(session, workspace_id, actor, action, "account", existing.id,
                            {"name": existing.name, "segment": segment})
        return existing, False

    acc = Account(workspace_id=workspace_id, name=name.strip(), domain=domain,
                  segment=segment)
    session.add(acc)
    session.flush()
    activity.record(session, workspace_id, actor, action, "account", acc.id, {"name": acc.name})
    fill_demo_account(session, workspace_id, acc)
    return acc, True


def fill_demo_account(session: Session, workspace_id: int, acc: Account) -> None:
    """Demo workspace only: give a newly created demo customer its ARR and
    tier (scripts/demo_accounts.py). Other workspaces are left alone."""
    from scripts import demo_accounts  # demo data lives with the seed scripts

    ws = session.get(Workspace, workspace_id)
    demo_accounts.apply(session, ws.slug, acc)


HONORIFICS = {"dr", "mr", "mrs", "ms", "miss", "prof", "sir", "shri", "smt"}


def name_key(name: str) -> str:
    """Compare names without case, dots or leading honorifics,
    so 'Dr. Anil Rao' and 'anil rao' are the same person."""
    words = name.replace(".", " ").lower().split()
    while words and words[0] in HONORIFICS:
        words = words[1:]
    return " ".join(words)


def find_person(session: Session, workspace_id: int, account_id: int, name: str) -> Person | None:
    stmt = select(Person).where(Person.workspace_id == workspace_id, Person.account_id == account_id)
    key = name_key(name)
    return next((p for p in session.scalars(stmt.order_by(Person.id)) if name_key(p.name) == key), None)


def find_or_create_person(session: Session, workspace_id: int, account_id: int, name: str,
                          title: str | None, deal_role: str | None) -> Person:
    """Match a person by name within the account; fill in title and role when given."""
    person = find_person(session, workspace_id, account_id, name)
    if person:
        if title and title.strip():
            person.title = title.strip()
        if deal_role and deal_role != "unknown":
            person.deal_role = deal_role
        return person
    person = Person(workspace_id=workspace_id, account_id=account_id, name=name.strip(),
                    title=(title or "").strip() or None, deal_role=deal_role or "unknown")
    session.add(person)
    session.flush()
    return person


def add_person_fact(session: Session, workspace_id: int, actor: str, account_id: int, person_name: str,
                    fact: str, person_title: str | None = None, deal_role: str | None = None,
                    detail: str | None = None, tag: str = "V", source_id: int | None = None,
                    action: str = "add_person_fact") -> tuple[Person, PersonFact]:
    """Add one row to a person's fact table, creating the person if needed."""
    get_account(session, workspace_id, account_id)
    if not person_name or not person_name.strip():
        raise ServiceError("person_name is required.")
    if not fact or not fact.strip():
        raise ServiceError("fact is required.")
    if tag not in TAGS:
        raise ServiceError(f"tag must be one of {', '.join(TAGS)}.")
    if deal_role and deal_role not in DEAL_ROLES:
        raise ServiceError(f"deal_role must be one of {', '.join(DEAL_ROLES)}.")

    source_label = None
    if source_id is not None:
        src = session.scalar(select(Source).where(Source.id == source_id, Source.workspace_id == workspace_id))
        if not src:
            raise NotFound(f"No source {source_id} in this workspace.")
        source_label = src.title

    person = find_or_create_person(session, workspace_id, account_id, person_name, person_title, deal_role)
    row = PersonFact(workspace_id=workspace_id, person_id=person.id, fact=fact.strip(),
                     detail=(detail or "").strip() or None, tag=tag, source_label=source_label,
                     source_id=source_id)
    session.add(row)
    session.flush()
    activity.record(session, workspace_id, actor, action, "person_fact", row.id,
                    {"person": person.name, "fact": row.fact, "account_id": account_id})
    return person, row


# ---- Web app reads ------------------------------------------------------------


def account_rows(session: Session, workspace_id: int) -> list[dict]:
    """Accounts table: open requests, opportunities, risks, last signal date."""
    from app.models import FeatureRequest, RequestEvidence, Signal

    rows = []
    for acc in list_accounts(session, workspace_id):
        signals = session.scalars(select(Signal).where(Signal.workspace_id == workspace_id,
                                                       Signal.account_id == acc.id)).all()
        live = [s for s in signals if s.status != "dismissed"]
        open_request_ids = set(session.scalars(
            select(RequestEvidence.request_id)
            .join(Signal, Signal.id == RequestEvidence.signal_id)
            .join(FeatureRequest, FeatureRequest.id == RequestEvidence.request_id)
            .where(Signal.account_id == acc.id, RequestEvidence.workspace_id == workspace_id,
                   FeatureRequest.merged_into_id.is_(None),
                   FeatureRequest.status.not_in(("shipped", "declined")))))
        rows.append({
            "account": acc,
            "open_requests": len(open_request_ids),
            "opportunities": sum(1 for s in live if s.type == "opportunity"),
            "risks": sum(1 for s in live if s.type == "risk"),
            "last_signal_at": max((s.created_at for s in signals), default=None),
        })
    return rows


def people_with_facts(session: Session, workspace_id: int,
                      account_id: int) -> list[tuple[Person, list[PersonFact]]]:
    """Each stakeholder at the account with their fact-table rows."""
    people = session.scalars(select(Person).where(Person.workspace_id == workspace_id,
                                                  Person.account_id == account_id).order_by(Person.id)).all()
    out = []
    for person in people:
        facts = session.scalars(select(PersonFact).where(PersonFact.workspace_id == workspace_id,
                                                         PersonFact.person_id == person.id)
                                .order_by(PersonFact.id)).all()
        out.append((person, list(facts)))
    return out


def sources_for(session: Session, workspace_id: int, account_id: int) -> list[Source]:
    return list(session.scalars(select(Source).where(Source.workspace_id == workspace_id,
                                                     Source.account_id == account_id)
                                .order_by(Source.occurred_at.desc())))


def set_arr(session: Session, workspace_id: int, actor: str, account_id: int, arr: int | None,
            action: str = "set_account_arr") -> Account:
    """Set an account's annual recurring revenue (whole currency units)."""
    acc = get_account(session, workspace_id, account_id)
    if arr is not None and (not isinstance(arr, int) or arr < 0):
        raise ServiceError("arr must be a whole number, 0 or more, in the workspace currency.")
    if acc.arr != arr:
        old = acc.arr
        acc.arr = arr
        session.flush()
        activity.record(session, workspace_id, actor, action, "account", acc.id,
                        {"name": acc.name, "arr": arr, "was": old, "account_id": acc.id})
    return acc


SEGMENT_MAX = 100  # accounts.segment is String(100)


def set_segment(session: Session, workspace_id: int, actor: str, account_id: int, segment: str | None,
                action: str = "edit_account_segment") -> Account:
    """People only (an admin on the Account page): set or clear the account's
    size tier, e.g. Enterprise, Mid-market or SMB. Claude can only fill an
    empty one, through upsert_account."""
    acc = get_account(session, workspace_id, account_id)
    segment = (segment or "").strip() or None
    if segment and len(segment) > SEGMENT_MAX:
        raise ServiceError(f"Segment must be {SEGMENT_MAX} characters or fewer.")
    if acc.segment != segment:
        old = acc.segment
        acc.segment = segment
        session.flush()
        activity.record(session, workspace_id, actor, action, "account", acc.id,
                        {"name": acc.name, "segment": segment, "was": old, "account_id": acc.id})
    return acc


def arr_not_set_count(session: Session, workspace_id: int) -> int:
    """How many accounts have no ARR entered yet (NULL; 0 is a real value)."""
    return session.scalar(select(func.count()).select_from(Account).where(
        Account.workspace_id == workspace_id, Account.arr.is_(None))) or 0
