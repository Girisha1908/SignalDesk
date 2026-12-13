"""Seed the Northwind Spend demo workspace (docs/SPEC.md "Seed data").

Northwind Spend is a fictional spend-management platform (corporate cards,
expense reports, vendor payments) for Indian companies.

Two modes:
- Live demo (`python -m scripts.seed`, Render's start command and
  Settings > Reset demo data): the workspace, the admin and member logins,
  the signal categories, the connector key, the inbound token and the 2
  inbox items (with no account yet). No accounts, signals, requests, people
  or contacts: Claude creates those from the calls, transcripts and emails it
  is given. When it creates one of the five demo customers, its ARR and tier
  are filled in from scripts/demo_accounts.py.
- Sample data (automated tests only, seed(sample_data=True)): five fictional
  accounts with signals, requests, people, contacts and inbox items, all on
  .demo domains.

Safe to run any number of times: it deletes the demo workspace (every row
cascades from workspace_id) and builds it again. The Settings page's
"Reset demo data" button calls seed() too.

Run:  python -m scripts.seed

Secrets:
- DEMO_WORKSPACE_KEY, DEMO_INBOUND_TOKEN and DEMO_ADMIN_PASSWORD are read
  from env. Any that are unset are generated and printed once. (The sample
  data's customer login takes its password from the caller; tests only.)
- Only hashes of the workspace key and inbound token are stored.
"""

import hashlib
import os
import secrets
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import auth, db
from app.services import quotes
from scripts import demo_accounts
from app.models import (
    Account,
    AccountContact,
    Activity,
    FeatureRequest,
    InboxItem,
    Person,
    PersonFact,
    RequestEvidence,
    Signal,
    SignalCategory,
    Source,
    User,
    Workspace,
)

WORKSPACE_NAME = "Northwind Spend"
WORKSPACE_SLUG = "northwind"
ADMIN_EMAIL = "admin@northwind.demo"
MEMBER_EMAIL = "liam@northwind.demo"
CUSTOMER_EMAIL = "ops@zippyrides.demo"
CUSTOMER_ACCOUNT = "Zippy Rides"
DEMO_EMAILS = (ADMIN_EMAIL, MEMBER_EMAIL, CUSTOMER_EMAIL)

# India Standard Time, so seeded times read as a working day in India.
IST = timezone(timedelta(hours=5, minutes=30))
# Days since the GL codes request was planned with no customer email ("Waiting on us").
WAITING_DAYS = 34


@dataclass
class SeedResult:
    """What the caller may need to show. Generated secrets are set only when
    they did not come from env, so they can be printed exactly once."""

    workspace_id: int
    key_last4: str
    generated_key: str | None = None
    generated_inbound_token: str | None = None
    generated_admin_password: str | None = None
    generated_customer_password: str | None = None
    counts: dict = field(default_factory=dict)


def on(day: int, month: int = 12, hour: int = 11) -> datetime:
    """A 2026 date at a morning hour, IST."""
    return datetime(2026, month, day, hour, 0, tzinfo=IST)


# ---- Demo content ---------------------------------------------------------

# name, domain, segment (size tier), ARR in rupees. All fictional. The same
# list fills ARR and tier when Claude creates these accounts in the live demo.
ACCOUNTS = [(d.name, d.domain, d.tier, d.arr) for d in demo_accounts.DEMO_ACCOUNTS]

# Two unprocessed inbox items for "Process my SignalDesk inbox" in the demo.
INBOX = [
    {"account": "Tunebox Audio", "kind": "call", "title": "Tunebox Audio call: month-end reporting",
     "at": on(11, 12, 9),
     "body": """Call note: Tunebox Audio, month-end reporting
Date: 11 Dec 2026
Attendees: Kabir Shah <kabir@tunebox.demo> (Finance, Tunebox Audio), Liam Patel (CSM, Northwind Spend)

Kabir said the card controls are fine but reporting takes too long.
"Every Friday I export the expense report to Excel by hand for our department heads. Could it come out as a weekly Excel file on its own?"
He added that the department heads only read spreadsheets, so a dashboard link will not help.
Next step: Liam to check timing on scheduled exports."""},
    {"account": "Deskhive Coworking", "kind": "email", "title": "Re: Card rollout at the new centres",
     "at": on(11, 12, 10),
     "body": """From: Anjali Desai <finance@deskhive.demo>
Subject: Re: Card rollout at the new centres

Hi Maya,

Quick update on the rollout. Only half of our community managers have started using their cards; the rest still pay out of pocket and claim it back.
Could someone run a short training for the new centres?

Thanks,
Anjali"""},
]


# One contact per account who gets "planned" / "shipped" emails. .demo only.
CONTACTS = {
    "Zippy Rides": ("Rohan Mehta", "ops@zippyrides.demo"),
    "Kestrel Health": ("Meera Iyer", "finance@kestrelhealth.demo"),
    "Lumen Jewels": ("Priya Nair", "priya.nair@lumenjewels.demo"),
    "Tunebox Audio": ("Kabir Shah", "kabir@tunebox.demo"),
    "Deskhive Coworking": ("Anjali Desai", "finance@deskhive.demo"),
}

# Northwind Spend's own signal categories: (name, applies_to). All active.
CATEGORIES = [
    ("expansion", "opportunity"),
    ("upsell", "opportunity"),
    ("contract", "opportunity"),
    ("integration", "opportunity"),
    ("competitor", "risk"),
    ("adoption", "risk"),
]

# Each source and the signals Claude "logged" from it. Quotes are verbatim.
# Opportunities and risks name their category; request signals have none.
SOURCES = [
    {
        "key": "zippy_gl", "account": "Zippy Rides", "kind": "call",
        "title": "Zippy Rides finance sync", "at": on(14, 11),
        "signals": [
            {"key": "gl_zippy", "type": "request", "title": "Wants GL codes filled in automatically",
             "quote": "Our accountant types a GL code against every card spend. Can the system fill it in?",
             "summary": "The accountant codes every card spend by hand.", "priority": "high", "tag": "V"},
        ],
    },
    {
        "key": "deskhive_gl", "account": "Deskhive Coworking", "kind": "email",
        "title": "Re: Month-end close across three entities", "at": on(21, 11),
        "signals": [
            {"key": "gl_deskhive", "type": "request", "title": "GL mapping across three entities",
             "quote": "Mapping every card spend to the right GL code across three entities takes us two days each month.",
             "summary": "GL mapping across three entities takes two days a month.", "priority": "high", "tag": "V"},
        ],
    },
    {
        "key": "tunebox_slack", "account": "Tunebox Audio", "kind": "chat",
        "title": "Tunebox shared Slack channel", "at": on(25, 11),
        "signals": [
            {"key": "slack_tunebox", "type": "request", "title": "Slack alert when a card is declined",
             "quote": "When a card gets declined, the employee messages me before I even know. A Slack alert would help.",
             "summary": "Admins hear about declined cards from employees first.", "priority": "medium", "tag": "V"},
        ],
    },
    {
        "key": "tunebox_tally", "account": "Tunebox Audio", "kind": "email",
        "title": "Tunebox: accounting sync question", "at": on(2),
        "signals": [
            {"key": "tunebox_tally", "type": "opportunity", "title": "Wants card spends synced to Tally",
             "quote": "Our accountant wants every card spend to show up in Tally automatically.",
             "summary": "Their accountant wants card spends to flow into Tally.", "priority": "medium", "tag": "V",
             "category": "integration"},
        ],
    },
    {
        "key": "deskhive_renewal", "account": "Deskhive Coworking", "kind": "call",
        "title": "Deskhive renewal planning", "at": on(5),
        "signals": [
            {"key": "deskhive_annual", "type": "opportunity", "title": "Moving 3 entities to one annual plan",
             "quote": "We want one annual plan covering all three of our entities.",
             "summary": "They want one annual plan covering all three entities.", "priority": "high", "tag": "V",
             "category": "contract"},
        ],
    },
    {
        "key": "tunebox_adoption", "account": "Tunebox Audio", "kind": "call",
        "title": "Tunebox adoption review", "at": on(6),
        "signals": [
            {"key": "tunebox_adoption", "type": "risk", "title": "Card adoption stuck at 40% of staff",
             "quote": "Only about 40% of our team has activated their cards so far.",
             "summary": "Most staff have not activated their cards yet.", "priority": "medium", "tag": "V",
             "category": "adoption"},
        ],
    },
    {
        "key": "kestrel_call", "account": "Kestrel Health", "kind": "transcript",
        "title": "Kestrel Health quarterly call", "at": on(8),
        "signals": [
            {"key": "kestrel_audit", "type": "opportunity", "title": "Evaluating the audit module",
             "quote": "If the audit trail connects to our compliance tool, we'd take the audit module.",
             "summary": "They would buy the audit module if it connects to their compliance tool. Confirm which tool.",
             "priority": "medium", "tag": "C", "category": "upsell"},
        ],
    },
    {
        "key": "lumen_renewal", "account": "Lumen Jewels", "kind": "email",
        "title": "Lumen Jewels: renewal discussion", "at": on(9),
        "signals": [
            {"key": "lumen_competitor", "type": "risk", "title": "Rival offered a free plan before renewal",
             "quote": "Another provider offered us a free plan. Convince us to stay before renewal.",
             "summary": "A competitor offered a free plan ahead of renewal.", "priority": "high", "tag": "V",
             "category": "competitor"},
        ],
    },
    {
        "key": "zippy_expansion", "account": "Zippy Rides", "kind": "call",
        "title": "Zippy Rides expansion check-in", "at": on(10),
        "signals": [
            {"key": "zippy_cities", "type": "opportunity", "title": "Launching in Pune and Jaipur next quarter",
             "quote": "We're launching in Pune and Jaipur next quarter and will need cards for both city teams.",
             "summary": "Two new city teams will need cards next quarter.", "priority": "high", "tag": "V",
             "category": "expansion"},
        ],
    },
]


# The full text of each seeded source. Every seeded quote appears in its
# source word for word, so quote verification marks them all "verified".
BODIES = {
    "zippy_gl": """Call note: Zippy Rides finance sync, 14 Nov 2026
Attendees: Rohan Mehta (Finance Lead), Liam Patel (CSM)

Rohan walked through month-end. Card controls are working well.
He said: "Our accountant types a GL code against every card spend. Can the system fill it in?"
He estimates two to three hours a week on coding alone.
Next step: Liam to share what is on the roadmap for accounting.""",
    "deskhive_gl": """From: Anjali Desai <finance@deskhive.demo>
Subject: Re: Month-end close across three entities

Hi Maya,

Thanks for the session last week. One thing slowing us down:
Mapping every card spend to the right GL code across three entities takes us two days each month.
If there is any way to automate this, we would use it straight away.

Anjali""",
    "tunebox_slack": """Shared Slack channel, Tunebox Audio, 25 Nov 2026

Kabir (Tunebox Finance): quick one
Kabir (Tunebox Finance): When a card gets declined, the employee messages me before I even know. A Slack alert would help.
Liam (Northwind Spend): Noted, I'll pass that to product.""",
    "tunebox_tally": """From: Kabir Shah <kabir@tunebox.demo>
Subject: Accounting sync question

Hi Liam,

Our accountant wants every card spend to show up in Tally automatically.
Is that something you support, or plan to?

Thanks,
Kabir""",
    "deskhive_renewal": """Call note: Deskhive renewal planning, 5 Dec 2026
Attendees: Anjali Desai (Finance Head), Maya Chen

Anjali confirmed they are happy to renew.
"We want one annual plan covering all three of our entities."
She asked for a single invoice and one admin view across entities.""",
    "tunebox_adoption": """Call note: Tunebox adoption review, 6 Dec 2026
Attendees: Kabir Shah, Liam Patel

Kabir shared usage numbers.
"Only about 40% of our team has activated their cards so far."
Most of the rest are in the content team. Liam to send activation reminders.""",
    "kestrel_call": """Transcript: Kestrel Health quarterly call, 8 Dec 2026
Speakers: Dr. Anil Rao (Head of Operations), Maya Chen (Northwind Spend)

[00:00:10] Maya: Thanks for joining, Dr. Rao.
[00:00:18] Anil: Happy to. I've been Head of Operations here since 2023.
[00:00:40] Anil: If the audit trail connects to our compliance tool, we'd take the audit module.
[00:01:05] Anil: Anything above ten lakh goes to our CFO for sign-off.
[00:01:30] Maya: Understood. I'll follow up with details.""",
    "lumen_renewal": """From: Priya Nair <priya.nair@lumenjewels.demo>
Subject: Renewal discussion

Hi Maya,

Being direct: Another provider offered us a free plan. Convince us to stay before renewal.
We like the product, but finance will ask why we are paying.

Priya""",
    "zippy_expansion": """Call note: Zippy Rides expansion check-in, 10 Dec 2026
Attendees: Rohan Mehta, Liam Patel

Rohan shared growth plans.
"We're launching in Pune and Jaipur next quarter and will need cards for both city teams."
Each city will have its own team lead and budget.""",
}


# ---- Steps ----------------------------------------------------------------


def clear_demo(session: Session) -> None:
    """Delete the demo workspace and any stray demo users. Cascades do the rest."""
    session.execute(delete(Workspace).where(Workspace.slug == WORKSPACE_SLUG))
    session.execute(delete(User).where(User.email.in_(DEMO_EMAILS)))
    session.flush()


def create_workspace(session: Session, api_key: str, inbound_token: str) -> Workspace:
    ws = Workspace(
        name=WORKSPACE_NAME,
        slug=WORKSPACE_SLUG,
        api_key_hash=auth.hash_api_key(api_key),
        api_key_last4=api_key[-4:],
        inbound_token_hash=auth.hash_api_key(inbound_token),
        currency="INR",
        created_at=on(1, 9),
    )
    session.add(ws)
    session.flush()
    return ws


def create_accounts(session: Session, ws_id: int) -> dict[str, Account]:
    accounts = {}
    for name, domain, segment, arr in ACCOUNTS:
        acc = Account(workspace_id=ws_id, name=name, domain=domain, segment=segment, arr=arr, created_at=on(1, 9))
        session.add(acc)
        accounts[name] = acc
    session.flush()
    return accounts


def create_team(session: Session, ws_id: int, admin_pw: str) -> dict[str, User]:
    """The admin and member logins (both modes)."""
    team_hash = auth.hash_password(admin_pw)
    users = {
        "admin": User(workspace_id=ws_id, email=ADMIN_EMAIL, name="Maya Chen",
                      password_hash=team_hash, role="admin"),
        # The member shares the team password so one secret covers the team logins.
        "member": User(workspace_id=ws_id, email=MEMBER_EMAIL, name="Liam Patel",
                       password_hash=team_hash, role="member"),
    }
    session.add_all(users.values())
    session.flush()
    return users


def create_users(
    session: Session, ws_id: int, accounts: dict[str, Account], admin_pw: str, customer_pw: str
) -> dict[str, User]:
    """Sample data: the team logins plus a customer login on Zippy Rides."""
    users = create_team(session, ws_id, admin_pw)
    users["customer"] = User(workspace_id=ws_id, email=CUSTOMER_EMAIL, name="Zippy Rides Finance",
                             password_hash=auth.hash_password(customer_pw), role="customer",
                             account_id=accounts[CUSTOMER_ACCOUNT].id)
    session.add(users["customer"])
    session.flush()

    # Give each account a team owner.
    for name, acc in accounts.items():
        owner = "admin" if name in ("Kestrel Health", "Deskhive Coworking") else "member"
        acc.owner_user_id = users[owner].id
    return users


def create_inbox(session: Session, ws_id: int, accounts: dict[str, Account]) -> int:
    """The 2 inbox items. With no accounts yet (the live demo) they have no
    account: Claude creates it while processing the inbox."""
    for item in INBOX:
        acc = accounts.get(item["account"])
        session.add(InboxItem(workspace_id=ws_id, account_id=acc.id if acc else None, kind=item["kind"],
                              title=item["title"], body=item["body"], received_at=item["at"],
                              status="unprocessed", created_by="seed"))
    session.flush()
    return len(INBOX)


def create_contacts(session: Session, ws_id: int, accounts: dict[str, Account]) -> int:
    for account_name, (name, email) in CONTACTS.items():
        session.add(AccountContact(workspace_id=ws_id, account_id=accounts[account_name].id, name=name,
                                   email=email, notify=True))
    session.flush()
    return len(CONTACTS)


def create_categories(session: Session, ws_id: int) -> dict[str, SignalCategory]:
    cats = {}
    for name, applies_to in CATEGORIES:
        cat = SignalCategory(workspace_id=ws_id, name=name, applies_to=applies_to, status="active",
                             created_by="seed", created_at=on(1, 9))
        session.add(cat)
        cats[name] = cat
    session.flush()
    return cats


def log_activity(session: Session, ws_id: int, action: str, entity: str, entity_id: int,
                 when: datetime, detail: dict) -> None:
    """Seeded rows read as earlier Claude writes, so Activity is not empty."""
    session.add(Activity(workspace_id=ws_id, actor="claude", action=action, entity=entity,
                         entity_id=entity_id, detail_json=detail, created_at=when))


def create_sources_and_signals(
    session: Session, ws_id: int, accounts: dict[str, Account], cats: dict[str, SignalCategory]
) -> tuple[dict[str, Source], dict[str, Signal]]:
    sources, signals = {}, {}
    for spec in SOURCES:
        when = spec["at"]
        acc = accounts[spec["account"]]
        body = BODIES[spec["key"]]
        src = Source(workspace_id=ws_id, account_id=acc.id, kind=spec["kind"], title=spec["title"],
                     occurred_at=when, created_at=when, body=body,
                     body_hash=hashlib.sha256(body.encode("utf-8")).hexdigest())
        session.add(src)
        session.flush()
        sources[spec["key"]] = src
        log_activity(session, ws_id, "log_source", "source", src.id, when, {"title": src.title})

        for i, s in enumerate(spec["signals"], start=1):
            logged_at = when + timedelta(minutes=i)
            category = cats[s["category"]] if s.get("category") else None
            verdict = quotes.check(s["quote"], body)
            sig = Signal(workspace_id=ws_id, account_id=acc.id, source_id=src.id,
                         category_id=category.id if category else None, type=s["type"], title=s["title"],
                         summary=s["summary"], quote=s["quote"], priority=s["priority"], tag=s["tag"],
                         status="open", created_by="claude", created_at=logged_at,
                         quote_status=verdict.status, quote_score=verdict.score,
                         quote_timestamp=quotes.quote_timestamp(spec["kind"], body, verdict))
            session.add(sig)
            session.flush()
            signals[s["key"]] = sig
            log_activity(session, ws_id, "log_signal", "signal", sig.id, logged_at,
                         {"title": sig.title, "type": sig.type})
    return sources, signals


def create_requests(session: Session, ws_id: int, signals: dict[str, Signal]) -> list[FeatureRequest]:
    gl = FeatureRequest(
        workspace_id=ws_id,
        title="Auto-map GL codes on card spends",
        description="Fill in the GL code for each card spend from the merchant and past choices, so nobody types it by hand.",
        why_needed="Accountants code every card spend by hand, which slows month-end close, especially across several entities.",
        urgency="high", classification="scale_blocker", impact_type="Month-end close time",
        status="planned",
        claude_summary="Two accounts code card spends by hand: Zippy Rides for every spend, Deskhive Coworking across three entities (two days a month).",
        portal_visible=True,
        portal_title="Auto-map GL codes on card spends",
        portal_note="Planned for January. Your accountant will no longer type GL codes by hand.",
        first_mentioned_at=signals["gl_zippy"].created_at,
        created_at=signals["gl_zippy"].created_at,
        # Planned 34 days ago with no email since, so Zippy Rides (and Deskhive)
        # show under "Waiting on us". Relative to now so the demo always shows it.
        status_changed_at=datetime.now(timezone.utc) - timedelta(days=WAITING_DAYS),
    )
    slack = FeatureRequest(
        workspace_id=ws_id,
        title="Slack alerts for declined cards",
        description="Post a Slack message to the card admin when a card payment is declined.",
        why_needed="Admins hear about declined cards from employees before they see it themselves.",
        urgency="medium", classification="nice_to_have", impact_type="Employee experience",
        status="new",
        claude_summary="Tunebox Audio's admin learns about declines from employees; an alert would reach them first.",
        portal_visible=False,
        first_mentioned_at=signals["slack_tunebox"].created_at,
        created_at=signals["slack_tunebox"].created_at,
        status_changed_at=signals["slack_tunebox"].created_at,
    )
    session.add_all([gl, slack])
    session.flush()

    links = [(gl, "gl_zippy"), (gl, "gl_deskhive"), (slack, "slack_tunebox")]
    for req, sig_key in links:
        session.add(RequestEvidence(request_id=req.id, signal_id=signals[sig_key].id, workspace_id=ws_id))
        log_activity(session, ws_id, "upsert_feature_request", "feature_request", req.id,
                     signals[sig_key].created_at + timedelta(minutes=5),
                     {"title": req.title, "evidence_signal_id": signals[sig_key].id})
    return [gl, slack]


def create_people(session: Session, ws_id: int, accounts: dict[str, Account],
                  sources: dict[str, Source]) -> list[PersonFact]:
    """Kestrel Health stakeholders for the dark fact table."""
    kestrel = accounts["Kestrel Health"].id
    call = sources["kestrel_call"]
    anil = Person(workspace_id=ws_id, account_id=kestrel, name="Dr. Anil Rao",
                  title="Head of Operations", deal_role="decides")
    meera = Person(workspace_id=ws_id, account_id=kestrel, name="Meera Iyer",
                   title="Finance Controller", deal_role="uses")
    session.add_all([anil, meera])
    session.flush()

    # (person, fact, detail, tag, source label, linked source)
    rows = [
        (anil, "Role", "Head of Operations since 2023", "V", "call transcript", call),
        (anil, "Who holds budget", "The CFO signs anything above ₹10 lakh", "V", "call transcript", call),
        (anil, "How he engages", "Prefers calls, slow to reply to email", "V", "email history", None),
        (anil, "Vested interest", "Wants month-end close done in 3 days, not 7", "A", "our inference", None),
        (meera, "Her boss", "Likely reports to the CFO; confirm on next call", "C", "ask the customer", None),
    ]
    facts = []
    for person, fact, detail, tag, label, src in rows:
        f = PersonFact(workspace_id=ws_id, person_id=person.id, fact=fact, detail=detail, tag=tag,
                       source_label=label, source_id=src.id if src else None)
        session.add(f)
        facts.append(f)
    session.flush()
    for f in facts:
        log_activity(session, ws_id, "add_person_fact", "person_fact", f.id,
                     call.occurred_at + timedelta(minutes=10), {"fact": f.fact})
    return facts


# ---- Entry points ---------------------------------------------------------


def seed(session: Session, api_key: str | None = None, admin_password: str | None = None,
         customer_password: str | None = None, inbound_token: str | None = None,
         sample_data: bool = True) -> SeedResult:
    """Rebuild the demo workspace inside the given session. Caller commits.
    sample_data=False builds the empty workspace the live demo starts from."""
    generated_key = None if api_key else auth.new_api_key()
    generated_inbound = None if inbound_token else auth.new_api_key().replace("sd_", "in_")
    inbound_token = inbound_token or generated_inbound
    generated_admin = None if admin_password else secrets.token_urlsafe(9)
    generated_customer = None if customer_password else secrets.token_urlsafe(9)
    api_key = api_key or generated_key
    admin_password = admin_password or generated_admin
    customer_password = customer_password or generated_customer

    clear_demo(session)
    ws = create_workspace(session, api_key, inbound_token)
    if not sample_data:
        create_team(session, ws.id, admin_password)
        cats = create_categories(session, ws.id)
        inbox = create_inbox(session, ws.id, {})
        session.flush()
        return SeedResult(workspace_id=ws.id, key_last4=ws.api_key_last4, generated_key=generated_key,
                          generated_inbound_token=generated_inbound, generated_admin_password=generated_admin,
                          counts={"accounts": 0, "categories": len(cats), "signals": 0, "requests": 0,
                                  "inbox_items": inbox})
    accounts = create_accounts(session, ws.id)
    create_users(session, ws.id, accounts, admin_password, customer_password)
    contacts = create_contacts(session, ws.id, accounts)
    inbox = create_inbox(session, ws.id, accounts)
    cats = create_categories(session, ws.id)
    sources, signals = create_sources_and_signals(session, ws.id, accounts, cats)
    requests = create_requests(session, ws.id, signals)
    facts = create_people(session, ws.id, accounts, sources)
    session.flush()

    by_type = {t: sum(1 for s in signals.values() if s.type == t) for t in ("request", "opportunity", "risk")}
    return SeedResult(
        workspace_id=ws.id,
        key_last4=ws.api_key_last4,
        generated_key=generated_key,
        generated_inbound_token=generated_inbound,
        generated_admin_password=generated_admin,
        generated_customer_password=generated_customer,
        counts={"accounts": len(accounts), "contacts": contacts, "categories": len(cats), "sources": len(sources), "signals": len(signals),
                "signals_by_type": by_type, "requests": len(requests), "people": 2, "inbox_items": inbox,
                "person_facts": len(facts)},
    )


def seed_from_env(session: Session) -> SeedResult:
    """The live demo: an EMPTY workspace, using DEMO_* env vars where set.
    Claude fills it from the calls and emails it is given; an admin adds
    customer logins in Settings once Claude has created the account."""
    return seed(
        session,
        api_key=os.environ.get("DEMO_WORKSPACE_KEY") or None,
        inbound_token=os.environ.get("DEMO_INBOUND_TOKEN") or None,
        admin_password=os.environ.get("DEMO_ADMIN_PASSWORD") or None,
        sample_data=False,
    )


def print_result(result: SeedResult) -> None:
    """Print the logins. Secrets from env are never printed; generated ones are, once."""
    print(f"Seeded {WORKSPACE_NAME}: {result.counts}")
    if result.generated_key:
        print(f"Workspace API key (shown once, store it now): {result.generated_key}")
    else:
        print(f"Workspace API key: from DEMO_WORKSPACE_KEY (ends in {result.key_last4})")
    if result.generated_inbound_token:
        print(f"Inbound token (shown once, store it now): {result.generated_inbound_token}")
    else:
        print("Inbound token: from DEMO_INBOUND_TOKEN")

    admin_pw = result.generated_admin_password or "from DEMO_ADMIN_PASSWORD"
    print(f"Team admin login:  {ADMIN_EMAIL} / {admin_pw}")
    print(f"Team member login: {MEMBER_EMAIL} / same password as admin")
    print("Customer logins:   none yet. An admin adds them in Settings once Claude has created the account.")


def demo_exists(session: Session) -> bool:
    return session.scalar(select(Workspace.id).where(Workspace.slug == WORKSPACE_SLUG)) is not None


def main() -> None:
    """python -m scripts.seed            rebuild the demo workspace
    python -m scripts.seed --if-empty    only seed when it does not exist yet
                                         (used by the Render start command, so a
                                         restart never wipes evaluators' work)"""
    session = db.new_session()
    try:
        if "--if-empty" in sys.argv and demo_exists(session):
            print(f"{WORKSPACE_NAME} already exists; not seeding. Use Settings > Reset demo data to start clean.")
            return
        result = seed_from_env(session)
        session.commit()
    finally:
        session.close()
    print_result(result)


if __name__ == "__main__":
    main()
