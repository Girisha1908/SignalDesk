"""Phase 4: the customer portal. The five privacy tests from docs/SPEC.md
("Privacy tests (must pass)") come first; then the portal's own behaviour.

Written before the portal existed, as the spec asks.
"""

import json

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import auth, db
from app.main import app
from app.models import Account, FeatureRequest, Person, PersonFact, Signal, Task, Workspace
from app.services import categories as category_service
from app.services import requests as request_service
from app.services import signals as signal_service
from app.services.accounts import upsert_account
from scripts import seed as seed_script

KEY_1 = "sd_privacy_workspace_one_1111"
KEY_2 = "sd_privacy_workspace_two_2222"
CUSTOMER = ("ops@zippyrides.demo", "zippy-portal-pass")
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}


# ---- Fixtures and helpers ----------------------------------------------------------


@pytest.fixture(scope="module")
def world(database):
    """Northwind Spend (workspace 1) plus extra requests for the privacy cases,
    and a second workspace (workspace 2) with its own key and data."""
    session = db.new_session()
    try:
        session.query(Workspace).filter(Workspace.slug == "privacy-two").delete()
        seed = seed_script.seed(session, api_key=KEY_1, admin_password="admin-pass-123",
                                customer_password=CUSTOMER[1])
        ws1 = seed.workspace_id
        ids = {
            # Visible, but evidence only from Lumen Jewels (not the customer's account).
            "lumen_only": make_request(session, ws1, "Lumen Jewels", "Gold rate alerts on card spends",
                                       "Can you alert us when gold-buying spends cross a limit?",
                                       status="planned", visible=True),
            # The customer's own account raised it, but it is NOT visible.
            "hidden_zippy": make_request(session, ws1, "Zippy Rides", "Fuel card for bike captains",
                                         "Our bike captains need a fuel card that works at every pump.",
                                         status="building", visible=False),
        }
        ws2 = Workspace(name="Other Company", slug="privacy-two", api_key_hash=auth.hash_api_key(KEY_2),
                        api_key_last4=KEY_2[-4:])
        session.add(ws2)
        session.flush()
        category_service.create_defaults(session, ws2.id, actor="seed")
        acc2, _ = upsert_account(session, ws2.id, "seed", "Secret Customer of Workspace Two", "secret-two.demo")
        session.commit()
        yield {"ws1": ws1, "ws2": ws2.id, "acc2": acc2.id, **ids}
    finally:
        session.close()


def make_request(session, ws_id, account_name, title, quote, status, visible):
    acc = session.scalar(select(Account).where(Account.name == account_name, Account.workspace_id == ws_id))
    src = signal_service.log_source(session, ws_id, "claude", acc.id, "email", f"Email: {title}",
                                    body=f"Hello, {quote} Regards.")
    sig = signal_service.log_signal(session, ws_id, "claude", acc.id, src.id, "request", title, quote)
    req = request_service.upsert_feature_request(session, ws_id, "claude", title=title,
                                                 evidence_signal_ids=[sig.id], confirm_new=True)["request"]
    request_service.update_request(session, ws_id, "1", req.id, status=status)
    request_service.set_portal_visible(session, ws_id, "1", req.id, visible)
    session.flush()
    return req.id


def customer_browser() -> TestClient:
    c = TestClient(app, follow_redirects=False)
    resp = c.post("/portal/login", data={"email": CUSTOMER[0], "password": CUSTOMER[1]})
    assert resp.status_code == 303, resp.text
    return c


def portal_html() -> str:
    resp = customer_browser().get("/portal")
    assert resp.status_code == 200
    return resp.text


def query(fn):
    session = db.new_session()
    try:
        return fn(session)
    finally:
        session.close()


def mcp_call(client, key, tool, **arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    resp = client.post(f"/mcp/k/{key}", json=body, headers=MCP_HEADERS)
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    text = result["content"][0]["text"]
    return (not result.get("isError")), (text if result.get("isError") else json.loads(text))


# ---- The five privacy tests (docs/SPEC.md) -----------------------------------------


def test_privacy_1_other_accounts_visible_request_is_hidden(world):
    """Customer of account A cannot see a visible request whose evidence is only from account B."""
    html = portal_html()
    assert "Gold rate alerts on card spends" not in html
    # Sanity: the shared, visible GL request (Zippy + Deskhive evidence) does show.
    assert "Auto-map GL codes on card spends" in html


def test_privacy_2_hidden_request_not_reachable_by_url(world):
    """Customer cannot see a request that is not visible, even by guessing its URL."""
    c = customer_browser()
    hidden = world["hidden_zippy"]
    assert "Fuel card for bike captains" not in c.get("/portal").text
    for path in (f"/portal/requests/{hidden}", f"/app/requests/{hidden}", f"/app/requests/{hidden}/evidence.csv"):
        resp = c.get(path)
        assert resp.status_code in (403, 404), path
        assert "Fuel card for bike captains" not in resp.text, path
    # Also no request page for the other account's visible request.
    resp = c.get(f"/portal/requests/{world['lumen_only']}")
    assert resp.status_code in (403, 404) and "Gold rate alerts" not in resp.text


def test_privacy_3_portal_has_no_quotes_or_private_text(world):
    """The portal HTML contains no quote text from the seed data (and nothing else private)."""
    html = portal_html()
    ws1 = world["ws1"]
    quotes = query(lambda s: s.scalars(select(Signal.quote).where(Signal.workspace_id == ws1)).all())
    assert quotes and not [q for q in quotes if q in html]
    private = query(lambda s: [
        *s.scalars(select(Signal.summary).where(Signal.workspace_id == ws1, Signal.summary.is_not(None))),
        *s.scalars(select(Signal.title).where(Signal.workspace_id == ws1)),
        *s.scalars(select(FeatureRequest.claude_summary).where(FeatureRequest.workspace_id == ws1,
                                                               FeatureRequest.claude_summary.is_not(None))),
        *s.scalars(select(FeatureRequest.description).where(FeatureRequest.workspace_id == ws1,
                                                            FeatureRequest.description.is_not(None))),
        *s.scalars(select(Person.name).where(Person.workspace_id == ws1)),
        *s.scalars(select(PersonFact.detail).where(PersonFact.workspace_id == ws1, PersonFact.detail.is_not(None))),
        *s.scalars(select(Task.title).where(Task.workspace_id == ws1)),
    ])
    assert not [text for text in private if text and text in html]
    # No other account names (the shared GL request also has Deskhive evidence).
    for name in ("Kestrel Health", "Lumen Jewels", "Tunebox Audio", "Deskhive Coworking"):
        assert name not in html


def test_privacy_4_mcp_key_cannot_cross_workspaces(client, world):
    """An MCP call with workspace 1's key cannot read or write workspace 2's data."""
    # Read: workspace 1's key only ever sees workspace 1.
    ok, data = mcp_call(client, KEY_1, "list_accounts")
    assert ok and "Secret Customer of Workspace Two" not in [a["name"] for a in data["accounts"]]
    ok, data = mcp_call(client, KEY_1, "get_board", account_id=world["acc2"])
    assert not ok
    # Write: workspace 1's key cannot log into workspace 2's account.
    ok, err = mcp_call(client, KEY_1, "log_source", account_id=world["acc2"], kind="call", title="Sneaky",
                       body="Sneaky text")
    assert not ok and "No account" in err
    ok, err = mcp_call(client, KEY_1, "add_person_fact", account_id=world["acc2"], person_name="X", fact="Y")
    assert not ok
    # Nothing was written to workspace 2.
    from app.models import Source
    assert query(lambda s: s.scalars(select(Source).where(Source.workspace_id == world["ws2"])).all()) == []


def test_privacy_5_no_tool_accepts_portal_visible_or_status(client, world):
    """No MCP tool accepts a portal_visible or status argument."""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    tools = client.post(f"/mcp/k/{KEY_1}", json=body, headers=MCP_HEADERS).json()["result"]["tools"]
    from tests.conftest import MCP_TOOLS
    assert {t["name"] for t in tools} == MCP_TOOLS
    for tool in tools:
        params = set(tool["inputSchema"].get("properties", {}))
        assert "portal_visible" not in params and "status" not in params, tool["name"]


def test_privacy_portal_shows_no_arr(world):
    """Added with revenue weighting: the portal never shows ARR."""
    html = portal_html()
    assert "₹" not in html and "ARR" not in html
    arr_values = query(lambda s: s.scalars(select(Account.arr).where(Account.workspace_id == world["ws1"],
                                                                      Account.arr.is_not(None))).all())
    from app.views import money
    for value in arr_values:
        assert money(value) not in html and f"{value:,}" not in html and str(value) not in html


def test_privacy_portal_shows_no_quote_status(world):
    """Added with quote verification: no quote status or score in the portal."""
    html = portal_html()
    for text in ("Quote verified", "Close match", "Not in source", "verified", "not_found", "close_match"):
        assert text not in html


def test_privacy_inbound_cannot_write_to_another_workspace(world):
    """Added with the inbox: an inbound token only writes to its own workspace,
    and only matches accounts there, even when the sender is another
    workspace's customer."""
    session = db.new_session()
    try:
        ws2 = session.get(Workspace, world["ws2"])
        ws2.inbound_token_hash = auth.hash_api_key("in_privacy_two_token")
        session.commit()
    finally:
        session.close()
    resp = TestClient(app).post("/inbound/in_privacy_two_token", json={
        "from": "ops@zippyrides.demo", "subject": "Hello from Zippy", "text": "Please add GL codes."})
    assert resp.status_code == 201
    from app.models import InboxItem
    item = query(lambda s: s.scalar(select(InboxItem).where(InboxItem.title == "Hello from Zippy")))
    assert item.workspace_id == world["ws2"] and item.account_id is None  # no Zippy account in workspace 2
    ws1_items = query(lambda s: s.scalars(select(InboxItem.title).where(InboxItem.workspace_id == world["ws1"])).all())
    assert "Hello from Zippy" not in ws1_items
    assert TestClient(app).post("/inbound/wrong-token", json={"text": "x"}).status_code == 401


# ---- Portal behaviour -----------------------------------------------------------------


def test_portal_requires_login(world):
    resp = TestClient(app, follow_redirects=False).get("/portal")
    assert resp.status_code == 303 and resp.headers["location"] == "/portal/login"


def test_portal_login_page(world):
    html = TestClient(app).get("/portal/login").text
    assert "See what happened to your requests" in html and "CUSTOMER PORTAL" in html


def test_portal_wrong_password(world):
    resp = TestClient(app).post("/portal/login", data={"email": CUSTOMER[0], "password": "nope"})
    assert resp.status_code == 401 and "Wrong email or password" in resp.text


def test_team_user_cannot_use_portal_login(world):
    resp = TestClient(app).post("/portal/login", data={"email": "admin@northwind.demo", "password": "admin-pass-123"})
    assert resp.status_code == 403 and "team" in resp.text.lower()


def test_portal_shows_title_status_note_and_date(world):
    html = portal_html()
    assert "What you asked for, and where it stands" in html
    assert "CUSTOMER PORTAL · ZIPPY RIDES" in html and "ops@zippyrides.demo" in html
    assert "Planned for January. Your accountant will no longer type GL codes by hand." in html
    assert "Planned" in html and "You raised this on 14 Nov 2026" in html


def test_portal_uses_portal_title_when_set(world):
    gl = query(lambda s: s.scalar(select(FeatureRequest).where(FeatureRequest.title == "Auto-map GL codes on card spends",
                                                               FeatureRequest.workspace_id == world["ws1"])))
    session = db.new_session()
    try:
        request_service.update_request(session, world["ws1"], "1", gl.id, portal_title="GL codes filled in for you")
        session.commit()
        html = portal_html()
        assert "GL codes filled in for you" in html and "Auto-map GL codes on card spends" not in html
        request_service.update_request(session, world["ws1"], "1", gl.id, portal_title="")
        session.commit()
    finally:
        session.close()


def test_making_a_request_visible_shows_it_to_its_account(world):
    session = db.new_session()
    try:
        request_service.set_portal_visible(session, world["ws1"], "1", world["hidden_zippy"], True)
        session.commit()
        assert "Fuel card for bike captains" in portal_html()
        request_service.set_portal_visible(session, world["ws1"], "1", world["hidden_zippy"], False)
        session.commit()
        assert "Fuel card for bike captains" not in portal_html()
    finally:
        session.close()


def test_portal_logout(world):
    c = customer_browser()
    assert c.post("/portal/logout").status_code == 303
    assert c.get("/portal").status_code == 303


def test_team_session_on_portal_gets_403(world):
    c = TestClient(app, follow_redirects=False)
    c.post("/app/login", data={"email": "admin@northwind.demo", "password": "admin-pass-123"})
    assert c.get("/portal").status_code == 403
