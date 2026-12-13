"""Feature 2: revenue weighting. A request's ARR is the sum of ARR over the
distinct accounts in its evidence, computed in SQL."""

import json

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import db
from app.main import app
from app.models import Account, Activity, FeatureRequest, Workspace
from app.services import requests as request_service
from app.services import signals as signal_service
from app.views import money
from scripts import seed as seed_script

KEY = "sd_feature2_arr_key_bbbb"
ADMIN = ("admin@northwind.demo", "admin-pass-123")
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
           "MCP-Protocol-Version": "2025-06-18"}


@pytest.fixture(scope="module")
def ws(database):
    session = db.new_session()
    try:
        result = seed_script.seed(session, api_key=KEY, admin_password=ADMIN[1], customer_password="cust-pass-123")
        session.commit()
        return result.workspace_id
    finally:
        session.close()


def call(client, tool, **arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    result = client.post(f"/mcp/k/{KEY}", json=body, headers=HEADERS).json()["result"]
    text = result["content"][0]["text"]
    return (not result.get("isError")), (text if result.get("isError") else json.loads(text))


def browser(creds):
    c = TestClient(app, follow_redirects=False)
    assert c.post("/app/login", data={"email": creds[0], "password": creds[1]}).status_code == 303
    return c


def in_ws(ws_id, fn):
    session = db.new_session()
    try:
        return fn(session)
    finally:
        session.close()


def gl_request(ws_id):
    return in_ws(ws_id, lambda s: s.scalar(select(FeatureRequest).where(
        FeatureRequest.title == "Auto-map GL codes on card spends", FeatureRequest.workspace_id == ws_id)))


# ---- Formatting ------------------------------------------------------------------------


def test_indian_formatting():
    assert money(42_00_000) == "₹42L"
    assert money(1_20_00_000) == "₹1.2Cr"
    assert money(4_50_000) == "₹4.5L"
    assert money(None) == "—"


# ---- Services --------------------------------------------------------------------------


def test_seeded_arr(ws):
    arr = in_ws(ws, lambda s: dict(s.execute(select(Account.name, Account.arr).where(Account.workspace_id == ws)).all()))
    assert arr == {"Zippy Rides": 18_00_000, "Kestrel Health": 24_00_000, "Lumen Jewels": 9_00_000,
                   "Tunebox Audio": 12_00_000, "Deskhive Coworking": 15_00_000}
    assert in_ws(ws, lambda s: s.get(Workspace, ws).currency) == "INR"


def test_request_arr_counts_each_account_once(ws):
    gl = gl_request(ws)
    session = db.new_session()
    try:
        assert request_service.stats_for(session, ws, [gl.id])[gl.id].arr == 33_00_000  # Zippy 18L + Deskhive 15L
        # A second quote from Zippy Rides adds a mention, not more ARR.
        zippy = session.scalar(select(Account).where(Account.name == "Zippy Rides", Account.workspace_id == ws))
        src = signal_service.log_source(session, ws, "claude", zippy.id, "call", "Another call",
                                        body="GL codes again please.")
        sig = signal_service.log_signal(session, ws, "claude", zippy.id, src.id, "request", "GL codes again",
                                        "GL codes again please.")
        request_service.upsert_feature_request(session, ws, "claude", request_id=gl.id, evidence_signal_ids=[sig.id])
        stats = request_service.stats_for(session, ws, [gl.id])[gl.id]
        assert (stats.mentions, stats.accounts, stats.arr) == (3, 2, 33_00_000)
        session.rollback()
    finally:
        session.close()


# ---- MCP -------------------------------------------------------------------------------


def test_mcp_responses_include_arr(client, ws):
    ok, board = call(client, "get_board")
    assert ok and board["top_requests"][0]["title"] == "Auto-map GL codes on card spends"
    assert board["top_requests"][0]["arr"] == 33_00_000
    ok, found = call(client, "find_requests", query="GL codes for card spends")
    assert ok and found["requests"][0]["arr"] == 33_00_000
    ok, me = call(client, "whoami")
    assert me["currency"] == "INR"


def test_set_account_arr_tool(client, ws):
    lumen = call(client, "list_accounts", query="Lumen")[1]["accounts"][0]["id"]
    ok, data = call(client, "set_account_arr", account_id=lumen, arr=11_00_000)
    assert ok and data["arr"] == 11_00_000
    row = in_ws(ws, lambda s: s.scalars(select(Activity).where(Activity.workspace_id == ws)
                                        .order_by(Activity.id.desc())).first())
    assert (row.actor, row.action, row.detail_json["arr"]) == ("claude", "set_account_arr", 11_00_000)
    ok, err = call(client, "set_account_arr", account_id=lumen, arr=-5)
    assert not ok
    call(client, "set_account_arr", account_id=lumen, arr=9_00_000)  # put it back


# ---- App -------------------------------------------------------------------------------


def test_requests_sorted_by_arr_with_accounts_option(ws):
    c = browser(ADMIN)
    html = c.get("/app/requests").text
    assert "ARR ↓" in html and "₹33L" in html and "₹12L" in html
    assert html.index("Auto-map GL codes") < html.index("Slack alerts for declined cards")
    assert "Accounts ↓" in c.get("/app/requests?sort=accounts").text


def test_request_detail_and_overview_show_arr(ws):
    c = browser(ADMIN)
    gl = gl_request(ws)
    assert "₹33L</b> ARR asking" in c.get(f"/app/requests/{gl.id}").text
    overview = c.get("/app").text
    # Open requests: GL (Zippy 18L + Deskhive 15L) and Slack (Tunebox 12L) = 45L, each account once.
    assert "ARR BEHIND OPEN REQUESTS" in overview and "₹45L" in overview


def test_admins_and_members_edit_account_arr(ws):
    tunebox = in_ws(ws, lambda s: s.scalar(select(Account.id).where(Account.name == "Tunebox Audio",
                                                                    Account.workspace_id == ws)))
    member = browser(("liam@northwind.demo", ADMIN[1]))
    assert "Save ARR" in member.get(f"/app/accounts/{tunebox}").text  # members add ARR too
    assert member.post(f"/app/x/accounts/{tunebox}/arr", headers={"HX-Request": "true"},
                       data={"arr": "1"}).status_code == 204
    admin = browser(ADMIN)
    assert "Save ARR" in admin.get(f"/app/accounts/{tunebox}").text
    resp = admin.post(f"/app/x/accounts/{tunebox}/arr", headers={"HX-Request": "true"}, data={"arr": "13,00,000"})
    assert resp.status_code == 204
    assert in_ws(ws, lambda s: s.get(Account, tunebox).arr) == 13_00_000
    admin.post(f"/app/x/accounts/{tunebox}/arr", headers={"HX-Request": "true"}, data={"arr": "1200000"})
