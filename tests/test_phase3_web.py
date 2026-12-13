"""Phase 3: the team web app. Logins and roles, every page, and the HTMX
edits (edit, dismiss, create task, merge, status and note, portal switch,
push all, categories, customer logins, demo reset)."""

import base64
import json

import pytest
from itsdangerous import TimestampSigner
from sqlalchemy import select
from starlette.testclient import TestClient

from app import config, db
from app.main import app
from app.models import Activity, FeatureRequest, Signal, SignalCategory, Task, User
from app.services import requests as request_service
from app.services import signals as signal_service
from app.services.accounts import add_person_fact, find_person
from scripts import seed as seed_script

KEY = "sd_phase3_test_key_abcd"
ADMIN = ("admin@northwind.demo", "admin-pass-123")
MEMBER = ("liam@northwind.demo", "admin-pass-123")
CUSTOMER_PW = "customer-pass-123"
HX = {"HX-Request": "true"}


# ---- Fixtures and helpers ----------------------------------------------------


@pytest.fixture(scope="module")
def demo(database):
    """A fresh Northwind Spend seed for this module."""
    session = db.new_session()
    try:
        result = seed_script.seed(session, api_key=KEY, admin_password=ADMIN[1], customer_password=CUSTOMER_PW)
        session.commit()
        return result.workspace_id
    finally:
        session.close()


def browser() -> TestClient:
    """A separate cookie jar per user. No lifespan needed for web pages."""
    return TestClient(app, base_url="http://testserver", follow_redirects=False)


def logged_in(creds) -> TestClient:
    c = browser()
    resp = c.post("/app/login", data={"email": creds[0], "password": creds[1]})
    assert resp.status_code == 303, resp.text
    return c


@pytest.fixture
def admin(demo):
    return logged_in(ADMIN)


@pytest.fixture
def member(demo):
    return logged_in(MEMBER)


def session_cookie_for(user_id: int) -> str:
    """Build the same signed cookie SessionMiddleware would set."""
    data = base64.b64encode(json.dumps({"user_id": user_id}).encode())
    return TimestampSigner(config.SECRET_KEY).sign(data).decode()


def query(fn):
    session = db.new_session()
    try:
        return fn(session)
    finally:
        session.close()


def user_id(email):
    return query(lambda s: s.scalar(select(User.id).where(User.email == email)))


def northwind(session):
    """The demo workspace id. Other test modules add other workspaces, and the
    reset test rebuilds this one, so always look it up."""
    from app.models import Workspace
    return session.scalar(select(Workspace.id).where(Workspace.slug == "northwind"))


def request_by_title(title):
    return query(lambda s: s.scalar(select(FeatureRequest).where(
        FeatureRequest.title == title, FeatureRequest.workspace_id == northwind(s))))


def signal_by_title(title):
    return query(lambda s: s.scalar(select(Signal).where(Signal.title == title, Signal.workspace_id == northwind(s))))


def last_activity(ws_id):
    return query(lambda s: s.scalars(select(Activity).where(Activity.workspace_id == ws_id)
                                     .order_by(Activity.id.desc())).first())


# ---- Login and roles -----------------------------------------------------------


def test_app_redirects_to_login(demo):
    resp = browser().get("/app")
    assert resp.status_code == 303 and resp.headers["location"] == "/app/login"


def test_wrong_password(demo):
    resp = browser().post("/app/login", data={"email": ADMIN[0], "password": "nope"})
    assert resp.status_code == 401 and "Wrong email or password" in resp.text


def test_customer_cannot_use_team_login(demo):
    resp = browser().post("/app/login", data={"email": "ops@zippyrides.demo", "password": CUSTOMER_PW})
    assert resp.status_code == 403 and "customer portal" in resp.text


@pytest.mark.parametrize("path", ["/app", "/app/requests", "/app/signals", "/app/accounts", "/app/tasks",
                                  "/app/activity", "/app/settings"])
def test_customer_session_gets_403_on_app(demo, path):
    c = browser()
    c.cookies.set("session", session_cookie_for(user_id("ops@zippyrides.demo")))
    assert c.get(path).status_code == 403


def test_logout(admin):
    assert admin.post("/app/logout").status_code == 303
    assert admin.get("/app").status_code == 303


# ---- Pages -----------------------------------------------------------------------


def test_overview(admin):
    html = admin.get("/app").text
    assert "SIGNALDESK · OVERVIEW" in html and "What your customers told you this week" in html
    assert "Auto-map GL codes on card spends" in html and "Latest from Claude" in html
    for label in ("OPEN REQUESTS", "OPPORTUNITIES", "RISKS", "VERIFIED"):
        assert label in html


def test_shell_menu_counts(admin):
    html = admin.get("/app/accounts").text
    assert "Northwind Spend" in html and "Action Centre" in html
    assert 'aria-current="page"' in html


def test_requests_page(admin):
    html = admin.get("/app/requests").text
    assert "Every feature request, with the evidence behind it" in html
    assert "Auto-map GL codes on card spends" in html and "Slack alerts for declined cards" in html
    assert "Push all to portal" in html and "Customer portal: 1 of 2 requests visible" in html
    filtered = admin.get("/app/requests?status=new").text
    assert "Slack alerts for declined cards" in filtered and "Auto-map GL codes" not in filtered


def test_request_detail_shows_every_quote(admin):
    gl = request_by_title("Auto-map GL codes on card spends")
    html = admin.get(f"/app/requests/{gl.id}").text
    assert "Evidence (2)" in html and "Zippy Rides" in html and "Deskhive Coworking" in html
    assert "Our accountant types a GL code against every card spend" in html
    assert "Claude summary" in html and "Visible in customer portal" in html


def test_signals_page_and_category_filter(admin):
    html = admin.get("/app/signals").text
    assert "Every growth signal, in one list" in html and "Opportunities (4)" in html and "Risks (2)" in html
    assert "Launching in Pune and Jaipur next quarter" in html and "→ Create task" in html
    expansion = category("expansion").id
    filtered = admin.get(f"/app/signals?category={expansion}").text
    assert "Launching in Pune and Jaipur" in filtered and "Wants card spends synced to Tally" not in filtered
    risks = admin.get("/app/signals?type=risk").text
    assert "Rival offered a free plan before renewal" in risks


def test_accounts_and_account_detail(admin):
    html = admin.get("/app/accounts").text
    assert "Your accounts" in html and "Kestrel Health" in html
    from app.models import Account
    acc_id = query(lambda s: s.scalar(select(Account.id).where(Account.name == "Kestrel Health",
                                                               Account.workspace_id == northwind(s))))
    detail = admin.get(f"/app/accounts/{acc_id}").text
    assert "Dr. Anil Rao" in detail and "Who holds budget" in detail and "bg-dark" in detail
    assert "Evaluating the audit module" in detail


def test_tasks_activity_settings_pages(admin):
    assert "What to do next" in admin.get("/app/tasks").text
    activity = admin.get("/app/activity").text
    assert "Everything Claude wrote" in activity and "log_signal" in activity
    settings = admin.get("/app/settings").text
    assert "Connect Claude" in settings and "Signal categories" in settings
    assert "Your key is in your setup instructions (SUBMISSION.md)." in settings
    assert "••••••••" + KEY[-4:] in settings
    assert KEY not in settings  # the full key never appears
    assert "Reset demo data" in settings


def test_member_settings_hide_admin_parts(member):
    html = member.get("/app/settings").text
    assert "Ask an admin for the connector URL and key." in html
    assert "Reset demo data" not in html and "Create login" not in html


# ---- Signals: edit, dismiss, create task -------------------------------------------


def test_edit_signal(admin, demo):
    sig = signal_by_title("Wants card spends synced to Tally")
    form = admin.get(f"/app/x/signals/{sig.id}/edit?as=card", headers=HX).text
    assert 'name="title"' in form and 'name="quote"' not in form  # quotes stay verbatim
    resp = admin.post(f"/app/x/signals/{sig.id}?as=card", headers=HX,
                      data={"title": "Wants card spends in Tally", "priority": "high", "tag": "A",
                            "category_id": str(sig.category_id)})
    assert resp.status_code == 200 and "Wants card spends in Tally" in resp.text
    updated = signal_by_title("Wants card spends in Tally")
    assert (updated.priority, updated.tag, updated.quote) == ("high", "A", sig.quote)
    row = last_activity(demo)
    assert (row.actor, row.action) == (str(user_id(ADMIN[0])), "edit_signal")


def test_create_task_from_signal(admin):
    sig = signal_by_title("Rival offered a free plan before renewal")
    resp = admin.post(f"/app/x/signals/{sig.id}/task", headers=HX)
    assert resp.status_code == 200 and "Task created" in resp.text
    task = query(lambda s: s.scalar(select(Task).where(Task.signal_id == sig.id)))
    assert task.title == "Follow up: Rival offered a free plan before renewal"
    assert task.owner_user_id == user_id(ADMIN[0])
    assert "Follow up: Rival offered" in admin.get("/app/tasks").text


def test_task_done_and_owner(admin):
    task = query(lambda s: s.scalars(select(Task).where(Task.workspace_id == northwind(s))).first())
    resp = admin.post(f"/app/x/tasks/{task.id}/done", headers=HX, data={"done": "true"})
    assert resp.status_code == 200 and "line-through" in resp.text
    resp = admin.post(f"/app/x/tasks/{task.id}/owner", headers=HX, data={"owner_user_id": str(user_id(MEMBER[0]))})
    assert resp.status_code == 200
    assert query(lambda s: s.get(Task, task.id)).owner_user_id == user_id(MEMBER[0])


def test_dismiss_signals(member):
    sig = signal_by_title("Card adoption stuck at 40% of staff")
    resp = member.post("/app/x/signals/dismiss", headers=HX, data={"signal_ids": [str(sig.id)]})
    assert resp.status_code == 204 and resp.headers["HX-Refresh"] == "true"
    assert signal_by_title("Card adoption stuck at 40% of staff").status == "dismissed"
    assert "Card adoption stuck" not in member.get("/app/signals?type=risk").text


def test_dismiss_needs_a_selection(member):
    resp = member.post("/app/x/signals/dismiss", headers=HX, data={})
    assert resp.status_code == 400 and "Select at least one" in resp.text


# ---- Requests: fields, status, portal switch, push all, merge, CSV --------------------


def test_edit_request_fields_and_status(member, demo):
    slack = request_by_title("Slack alerts for declined cards")
    resp = member.post(f"/app/x/requests/{slack.id}/field", headers=HX,
                       data={"portal_note": "We are looking at this for February."})
    assert resp.status_code == 200 and "Saved" in resp.text
    resp = member.post(f"/app/x/requests/{slack.id}/field", headers=HX, data={"status": "planned"})
    assert resp.headers.get("HX-Refresh") == "true"
    updated = request_by_title("Slack alerts for declined cards")
    assert (updated.status, updated.portal_note) == ("planned", "We are looking at this for February.")
    assert updated.portal_visible is False  # status alone never publishes
    assert last_activity(demo).action == "edit_request"


def test_bad_status_is_rejected(member):
    slack = request_by_title("Slack alerts for declined cards")
    resp = member.post(f"/app/x/requests/{slack.id}/field", headers=HX, data={"status": "done"})
    assert resp.status_code == 400


def test_portal_switch_is_admin_only(member, admin, demo):
    slack = request_by_title("Slack alerts for declined cards")
    assert member.post(f"/app/x/requests/{slack.id}/portal", headers=HX, data={"visible": "true"}).status_code == 403
    assert request_by_title("Slack alerts for declined cards").portal_visible is False
    resp = admin.post(f"/app/x/requests/{slack.id}/portal", headers=HX, data={"visible": "true"})
    assert resp.status_code == 200 and 'aria-checked="true"' in resp.text
    assert request_by_title("Slack alerts for declined cards").portal_visible is True
    assert last_activity(demo).action == "show_in_portal"
    admin.post(f"/app/x/requests/{slack.id}/portal", headers=HX, data={"visible": "false"})
    assert request_by_title("Slack alerts for declined cards").portal_visible is False


def make_request(ws_id, account_name, title, quote, status=None):
    """A request with one evidence signal, made through the services."""
    from app.models import Account

    def work(session):
        acc = session.scalar(select(Account).where(Account.name == account_name, Account.workspace_id == ws_id))
        src = signal_service.log_source(session, ws_id, "claude", acc.id, "email", f"Email about {title}",
                                        body=f"Hi team, {quote} Thanks.")
        sig = signal_service.log_signal(session, ws_id, "claude", acc.id, src.id, "request", title, quote)
        out = request_service.upsert_feature_request(session, ws_id, "claude", title=title,
                                                     evidence_signal_ids=[sig.id], confirm_new=True)
        if status:
            request_service.update_request(session, ws_id, "1", out["request"].id, status=status)
        session.commit()
        return out["request"].id
    session = db.new_session()
    try:
        return work(session)
    finally:
        session.close()


def test_push_all_skips_new_requests(admin, member, demo):
    building = make_request(demo, "Lumen Jewels", "Bulk card issuing for store staff",
                            "Can we issue cards to all store staff at once?", status="building")
    new = make_request(demo, "Tunebox Audio", "Per-diem rules by city", "Our per-diem differs by city.")
    assert member.post("/app/x/requests/push-all", headers=HX, data={}).status_code == 403
    resp = admin.post("/app/x/requests/push-all", headers=HX, data={"status": "", "q": ""})
    assert resp.status_code == 204
    assert query(lambda s: s.get(FeatureRequest, building)).portal_visible is True
    assert query(lambda s: s.get(FeatureRequest, new)).portal_visible is False


def test_merge_requests(member, demo):
    a = make_request(demo, "Zippy Rides", "WhatsApp receipt capture", "Let riders send receipts on WhatsApp.")
    b = make_request(demo, "Kestrel Health", "Receipts by WhatsApp message", "Doctors want to WhatsApp receipts in.")
    resp = member.post(f"/app/x/requests/{b}/merge", headers=HX, data={"target_id": str(a)})
    assert resp.status_code == 204 and resp.headers["HX-Redirect"] == f"/app/requests/{a}"
    merged = query(lambda s: s.get(FeatureRequest, b))
    assert merged.merged_into_id == a and merged.portal_visible is False
    html = member.get(f"/app/requests/{a}").text
    assert "Evidence (2)" in html and "Doctors want to WhatsApp receipts in." in html
    assert "Receipts by WhatsApp message" not in member.get("/app/requests").text
    assert last_activity(demo).action == "merge_requests"


def test_evidence_csv(member):
    gl = request_by_title("Auto-map GL codes on card spends")
    resp = member.get(f"/app/requests/{gl.id}/evidence.csv")
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    assert "Zippy Rides" in resp.text and "Our accountant types a GL code" in resp.text


# ---- Settings: categories, customer logins, reset ------------------------------------


def category(name):
    return query(lambda s: s.scalar(select(SignalCategory).where(
        SignalCategory.name == name, SignalCategory.workspace_id == northwind(s))))


def test_category_add_rename_archive(member):
    assert member.post("/app/x/categories", headers=HX, data={"name": "Partnership", "applies_to": "opportunity"}).status_code == 204
    cat = category("partnership")
    assert cat.status == "active" and cat.created_by == str(user_id(MEMBER[0]))
    member.post(f"/app/x/categories/{cat.id}/rename", headers=HX, data={"name": "Partner deal"})
    assert category("partner deal").id == cat.id
    member.post(f"/app/x/categories/{cat.id}/archive", headers=HX)
    assert category("partner deal").status == "archived"
    dup = member.post("/app/x/categories", headers=HX, data={"name": "EXPANSION", "applies_to": "both"})
    assert dup.status_code == 400


def test_approve_and_reject_suggested(member, demo):
    session = db.new_session()
    try:
        from app.services import categories as category_service
        for name in ("renewal", "champion change"):
            category_service.suggest(session, demo, "claude", "risk", name)
        session.commit()
    finally:
        session.close()
    assert "suggested by Claude" in member.get("/app/settings").text
    member.post(f"/app/x/categories/{category('renewal').id}/approve", headers=HX)
    member.post(f"/app/x/categories/{category('champion change').id}/reject", headers=HX)
    assert category("renewal").status == "active" and category("champion change").status == "archived"


def test_create_customer_login_is_admin_only(member, admin):
    from app.models import Account
    lumen = query(lambda s: s.scalar(select(Account.id).where(Account.name == "Lumen Jewels",
                                                              Account.workspace_id == northwind(s))))
    data = {"account_id": str(lumen), "email": "finance@lumenjewels.demo", "name": "Lumen Finance",
            "password": "lumen-pass-123"}
    assert member.post("/app/x/customer-logins", headers=HX, data=data).status_code == 403
    assert admin.post("/app/x/customer-logins", headers=HX, data=data).status_code == 204
    user = query(lambda s: s.scalar(select(User).where(User.email == "finance@lumenjewels.demo")))
    assert (user.role, user.account_id) == ("customer", lumen)
    assert admin.post("/app/x/customer-logins", headers=HX, data=data).status_code == 400  # duplicate


def test_reset_demo(member, admin, demo):
    assert member.post("/app/x/reset-demo", headers=HX).status_code == 403
    resp = admin.post("/app/x/reset-demo", headers=HX)
    assert resp.status_code == 204 and resp.headers["HX-Redirect"] == "/app/login?reset=1"
    # Back to an empty start: Claude fills it again; the old session is gone.
    titles = query(lambda s: sorted(s.scalars(select(FeatureRequest.title).where(
        FeatureRequest.workspace_id == northwind(s)))))
    assert titles == []
    assert admin.get("/app").status_code == 303


# ---- People: names match without honorifics ---------------------------------------------


def test_person_name_matching_ignores_honorifics(demo):
    from app.models import Account
    session = db.new_session()
    try:
        # The reset test above left an empty workspace, so seed the sample data
        # again inside this session (rolled back at the end).
        demo = seed_script.seed(session, api_key=KEY, admin_password=ADMIN[1],
                                customer_password=CUSTOMER_PW).workspace_id
        kestrel = session.scalar(select(Account.id).where(Account.name == "Kestrel Health",
                                                          Account.workspace_id == demo))
        seeded = find_person(session, demo, kestrel, "Dr. Anil Rao")
        person, _ = add_person_fact(session, demo, "claude", kestrel, "anil rao", "Prefers calls")
        assert person.id == seeded.id
        assert find_person(session, demo, kestrel, "Ms Meera Iyer").name == "Meera Iyer"
        session.rollback()
    finally:
        session.close()
