"""Phase 1: the migration matches the models, and the seed runs twice cleanly."""

import re
from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import func, select

from app import auth, db
from app.models import (
    Account,
    Base,
    FeatureRequest,
    Person,
    PersonFact,
    RequestEvidence,
    Signal,
    User,
    Workspace,
)
from scripts import seed as seed_script

TEST_KEY = "sd_test_key_for_phase1_abcd"


def count(session, model, *where) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*where))


def test_migration_matches_models():
    """The hand-written migration creates exactly what models.py describes."""
    with db.get_engine().connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_seed_runs_twice(session):
    for _ in range(2):
        result = seed_script.seed(session, api_key=TEST_KEY, admin_password="pw-admin",
                                  customer_password="pw-customer")
        session.commit()

    ws_id = result.workspace_id
    in_ws = lambda model: model.workspace_id == ws_id  # noqa: E731

    ws = session.get(Workspace, ws_id)
    assert ws.name == "Northwind Spend"
    assert count(session, Workspace, Workspace.slug == "northwind") == 1
    assert count(session, Account, in_ws(Account)) == 5
    assert count(session, User, in_ws(User)) == 3
    assert count(session, Signal, in_ws(Signal), Signal.type == "opportunity") == 4
    assert count(session, Signal, in_ws(Signal), Signal.type == "risk") == 2
    assert count(session, FeatureRequest, in_ws(FeatureRequest)) == 2
    assert count(session, Person, in_ws(Person)) == 2
    assert count(session, PersonFact, in_ws(PersonFact)) == 5


def test_seed_content(session):
    result = seed_script.seed(session, api_key=TEST_KEY, admin_password="pw-admin",
                              customer_password="pw-customer")
    session.commit()
    ws = session.get(Workspace, result.workspace_id)

    # Exactly the five demo accounts.
    names = set(session.scalars(select(Account.name).where(Account.workspace_id == ws.id)))
    assert names == {"Zippy Rides", "Kestrel Health", "Lumen Jewels", "Tunebox Audio", "Deskhive Coworking"}

    # Only the hash of the key is stored.
    assert ws.api_key_hash == auth.hash_api_key(TEST_KEY)
    assert ws.api_key_last4 == TEST_KEY[-4:]
    assert result.generated_key is None

    # Logins work with the given passwords; the customer is tied to Zippy Rides.
    admin = session.scalar(select(User).where(User.email == "admin@northwind.demo"))
    member = session.scalar(select(User).where(User.email == "liam@northwind.demo"))
    customer = session.scalar(select(User).where(User.email == "ops@zippyrides.demo"))
    assert admin.role == "admin" and auth.verify_password("pw-admin", admin.password_hash)
    assert member.role == "member"
    assert customer.role == "customer" and auth.verify_password("pw-customer", customer.password_hash)
    assert session.get(Account, customer.account_id).name == "Zippy Rides"

    # GL codes: Zippy + Deskhive, planned, visible. Slack: Tunebox only, new, hidden.
    gl = session.scalar(select(FeatureRequest).where(FeatureRequest.title == "Auto-map GL codes on card spends",
                                                     FeatureRequest.workspace_id == ws.id))
    slack = session.scalar(select(FeatureRequest).where(FeatureRequest.title == "Slack alerts for declined cards",
                                                        FeatureRequest.workspace_id == ws.id))
    assert (gl.status, gl.portal_visible) == ("planned", True)
    assert gl.portal_note == "Planned for January. Your accountant will no longer type GL codes by hand."
    assert (slack.status, slack.portal_visible) == ("new", False)

    def accounts_for(req):
        return set(session.scalars(
            select(Account.name)
            .join(Signal, Signal.account_id == Account.id)
            .join(RequestEvidence, RequestEvidence.signal_id == Signal.id)
            .where(RequestEvidence.request_id == req.id)
        ))

    assert accounts_for(gl) == {"Zippy Rides", "Deskhive Coworking"}
    assert accounts_for(slack) == {"Tunebox Audio"}

    # The Excel export request is NOT seeded; Claude creates it live.
    titles = session.scalars(select(FeatureRequest.title).where(FeatureRequest.workspace_id == ws.id)).all()
    assert not any("excel" in t.lower() for t in titles)

    # Every signal has a quote; facts cover all three tags and sit at Kestrel Health.
    quotes = session.scalars(select(Signal.quote).where(Signal.workspace_id == ws.id)).all()
    assert all(q.strip() for q in quotes)
    tags = set(session.scalars(select(PersonFact.tag).where(PersonFact.workspace_id == ws.id)))
    assert tags == {"V", "A", "C"}
    people = session.scalars(select(Person).where(Person.workspace_id == ws.id)).all()
    assert {p.name for p in people} == {"Dr. Anil Rao", "Meera Iyer"}
    assert {session.get(Account, p.account_id).name for p in people} == {"Kestrel Health"}


def test_seed_generates_secrets_when_env_missing(session):
    result = seed_script.seed(session)
    session.commit()
    assert result.generated_key and result.generated_key.startswith("sd_")
    assert result.generated_admin_password and result.generated_customer_password
    ws = session.get(Workspace, result.workspace_id)
    assert ws.api_key_hash == auth.hash_api_key(result.generated_key)


def test_sample_files_exist():
    samples = Path(__file__).resolve().parent.parent / "samples"
    call = (samples / "call_note.txt").read_text(encoding="utf-8")
    transcript = (samples / "transcript.txt").read_text(encoding="utf-8")
    email = (samples / "email.txt").read_text(encoding="utf-8")

    assert "Zippy Rides" in call and "11 Dec 2026" in call
    assert "Our finance team rebuilds the expense report in Excel every Monday. Can it just land in our inbox?" in call
    assert "two new city teams" in call

    assert "Dr. Anil Rao" in transcript and "Meera Iyer" in transcript and "10 Dec 2026" in transcript
    assert "We export card spends to Excel by hand every week before month-end close." in transcript
    assert "The CFO signs off anything above ten lakh." in transcript

    assert "Lumen Jewels" in email and "9 Dec 2026" in email
    assert "Is a scheduled Excel export of expense reports on your roadmap?" in email

    # Only .demo email addresses in the samples.
    for text in (call, transcript, email):
        for address in re.findall(r"[\w.+-]+@[\w.-]+", text):
            assert address.endswith(".demo"), address


def test_seed_categories_are_real_rows(session):
    """Categories live in signal_categories, not in summary text."""
    from app.models import SignalCategory

    result = seed_script.seed(session, api_key=TEST_KEY, admin_password="pw-admin",
                              customer_password="pw-customer")
    session.commit()
    ws_id = result.workspace_id
    cats = {c.name: c for c in session.scalars(select(SignalCategory).where(SignalCategory.workspace_id == ws_id))}
    assert {n: (c.applies_to, c.status) for n, c in cats.items()} == {
        "expansion": ("opportunity", "active"), "upsell": ("opportunity", "active"),
        "contract": ("opportunity", "active"), "integration": ("opportunity", "active"),
        "competitor": ("risk", "active"), "adoption": ("risk", "active"),
    }
    by_title = {s.title: s for s in session.scalars(select(Signal).where(Signal.workspace_id == ws_id))}
    expected = {
        "Launching in Pune and Jaipur next quarter": "expansion",
        "Evaluating the audit module": "upsell",
        "Moving 3 entities to one annual plan": "contract",
        "Wants card spends synced to Tally": "integration",
        "Rival offered a free plan before renewal": "competitor",
        "Card adoption stuck at 40% of staff": "adoption",
    }
    for title, cat_name in expected.items():
        assert by_title[title].category_id == cats[cat_name].id
    # Request-type signals have no category, and no summary starts with "Category:".
    for sig in by_title.values():
        if sig.type == "request":
            assert sig.category_id is None
        assert ":" not in sig.summary.split(" ")[0]


def test_new_workspace_gets_default_categories(session):
    from app.models import SignalCategory
    from app.services import categories as category_service

    ws = Workspace(name="Fresh Co", slug="fresh-co", api_key_hash=auth.hash_api_key("sd_fresh_key_9999"),
                   api_key_last4="9999")
    session.add(ws)
    session.flush()
    category_service.create_defaults(session, ws.id, actor="1")
    rows = session.scalars(select(SignalCategory).where(SignalCategory.workspace_id == ws.id)).all()
    assert sorted(r.name for r in rows) == sorted(
        ["expansion", "upsell", "renewal", "integration", "competitor", "adoption", "other"])
    assert all(r.status == "active" for r in rows)
    session.rollback()  # leave no extra workspace behind
