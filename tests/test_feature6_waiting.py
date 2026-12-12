"""Feature 6: "Waiting on us": planned / building requests whose customers
have had no email or status change for STALE_AFTER_DAYS (default 30)."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import auth, config, db
from app.main import app
from app.models import Account, FeatureRequest, OutboxEmail, Workspace
from app.services import categories as category_service
from app.services import requests as request_service
from app.services import signals as signal_service
from app.services import waiting
from app.services.accounts import upsert_account
from scripts import seed as seed_script

KEY = "sd_feature6_waiting_key_ffff"
OTHER_KEY = "sd_feature6_other_ws_key_gggg"
ADMIN = ("admin@northwind.demo", "admin-pass-123")
CUSTOMER = ("ops@zippyrides.demo", "cust-pass-123")
HX = {"HX-Request": "true"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}
GL = "Auto-map GL codes on card spends"


@pytest.fixture(autouse=True)
def demo_mode(monkeypatch):
    monkeypatch.setattr(config, "SMTP_HOST", "")
    monkeypatch.setattr(config, "SMTP_FROM", "")
    monkeypatch.setattr(config, "STALE_AFTER_DAYS", 30)


@pytest.fixture(scope="module")
def ws(database):
    """The demo seed, plus a second workspace with its own long-waiting request."""
    session = db.new_session()
    try:
        session.query(Workspace).filter(Workspace.slug == "waiting-other").delete()
        result = seed_script.seed(session, api_key=KEY, admin_password=ADMIN[1], customer_password=CUSTOMER[1])
        other = Workspace(name="Other Co", slug="waiting-other", api_key_hash=auth.hash_api_key(OTHER_KEY),
                          api_key_last4=OTHER_KEY[-4:])
        session.add(other)
        session.flush()
        category_service.create_defaults(session, other.id, actor="seed")
        acc, _ = upsert_account(session, other.id, "seed", "Other Co Customer", "otherco.demo")
        src = signal_service.log_source(session, other.id, "claude", acc.id, "email", "Email", body="Need SSO please.")
        sig = signal_service.log_signal(session, other.id, "claude", acc.id, src.id, "request", "SSO", "Need SSO please.")
        req = request_service.upsert_feature_request(session, other.id, "claude", title="Single sign-on",
                                                     evidence_signal_ids=[sig.id], confirm_new=True)["request"]
        request_service.update_request(session, other.id, "1", req.id, status="building")
        session.flush()
        req.status_changed_at = datetime.now(timezone.utc) - timedelta(days=90)
        session.commit()
        return {"ws": result.workspace_id, "other": other.id}
    finally:
        session.close()


def query(fn):
    session = db.new_session()
    try:
        return fn(session)
    finally:
        session.close()


def browser(path, creds):
    c = TestClient(app, follow_redirects=False)
    assert c.post(f"{path}/login", data={"email": creds[0], "password": creds[1]}).status_code == 303
    return c


def gl_id(ws_id):
    return query(lambda s: s.scalar(select(FeatureRequest.id).where(FeatureRequest.workspace_id == ws_id,
                                                                    FeatureRequest.title == GL)))


def items(ws_id, min_days=None):
    return query(lambda s: waiting.waiting_items(s, ws_id, min_days))


def mcp(client, tool, **arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    resp = client.post(f"/mcp/k/{KEY}", json=body, headers=MCP_HEADERS)
    result = resp.json()["result"]
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def test_seed_shows_34_days_for_zippy_rides(ws):
    found = {i.account_name: i for i in items(ws["ws"])}
    assert found["Zippy Rides"].days == 34 and found["Zippy Rides"].title == GL
    assert found["Zippy Rides"].status == "planned"
    zippy_arr = query(lambda s: s.scalar(select(Account.arr).where(Account.workspace_id == ws["ws"],
                                                                   Account.name == "Zippy Rides")))
    assert found["Zippy Rides"].arr == zippy_arr
    # The Slack request is "new", so nobody waits on it.
    assert {i.title for i in items(ws["ws"])} == {GL}


def test_days_computed_from_status_change_and_limit(ws):
    gl = gl_id(ws["ws"])
    now = datetime.now(timezone.utc)
    within = query(lambda s: waiting.all_items(s, ws["ws"], now=now + timedelta(days=6)))
    assert {i.days for i in within if i.request_id == gl} == {40}
    assert items(ws["ws"], min_days=35) == []          # 34 days is under a 35-day limit
    assert len(items(ws["ws"], min_days=34)) == 2      # Zippy Rides and Deskhive


def test_overview_card_and_waiting_tab(ws):
    admin = browser("/app", ADMIN)
    html = admin.get("/app").text
    assert "CUSTOMERS WAITING" in html and "no update in 30+ days" in html
    tab = admin.get("/app/requests?status=waiting").text
    assert "Waiting on us" in tab and "Zippy Rides" in tab and "34 days" in tab
    assert f"/app/requests/{gl_id(ws['ws'])}?email=update#email" in tab  # "Send update"
    detail = admin.get(f"/app/requests/{gl_id(ws['ws'])}?email=update").text
    assert "EMAIL CUSTOMERS · UPDATE" in detail and "a quick update on Auto-map GL codes on card spends" in detail


def test_mcp_list_waiting_and_board(client, ws):
    out = mcp(client, "list_waiting", min_days=30)
    zippy = next(w for w in out["waiting"] if w["account"] == "Zippy Rides")
    assert zippy["days"] == 34 and zippy["request"] == GL and zippy["app_url"].endswith("?email=update")
    assert out["count"] == 2 and "Other Co Customer" not in json.dumps(out)   # workspace isolation
    assert mcp(client, "list_waiting", min_days=100)["waiting"] == []
    board = mcp(client, "get_board")
    assert {w["account"] for w in board["waiting"]} == {"Zippy Rides", "Deskhive Coworking"}


def test_workspace_isolation(ws):
    assert [i.title for i in items(ws["other"])] == ["Single sign-on"]
    assert all(i.title != "Single sign-on" for i in items(ws["ws"]))


def test_portal_never_shows_waiting(ws):
    html = browser("/portal", CUSTOMER).get("/portal").text
    assert GL in html  # the request itself is visible to Zippy Rides
    for private in ("34 days", "Waiting on us", "waiting", "days waiting", "Send update"):
        assert private not in html


def test_update_email_resets_the_clock(ws):
    gl = gl_id(ws["ws"])
    admin = browser("/app", ADMIN)
    assert admin.post(f"/app/x/requests/{gl}/notify", headers=HX, data={"kind": "update"}).status_code == 204
    rows = query(lambda s: s.scalars(select(OutboxEmail).where(OutboxEmail.request_id == gl)).all())
    assert {r.kind for r in rows} == {"update"} and {r.status for r in rows} == {"logged"}
    assert "it's planned." in rows[0].body_text
    assert items(ws["ws"]) == []
    assert {i.days for i in query(lambda s: waiting.all_items(s, ws["ws"])) if i.request_id == gl} == {0}
    # Clicking again the same day sends nothing new.
    admin.post(f"/app/x/requests/{gl}/notify", headers=HX, data={"kind": "update"})
    assert query(lambda s: len(s.scalars(select(OutboxEmail).where(OutboxEmail.request_id == gl)).all())) == 2
    # The one-off "planned" email is still available after an update.
    assert "EMAIL CUSTOMERS · PLANNED" in admin.get(f"/app/requests/{gl}").text


def test_status_change_resets_the_clock(ws):
    other_req = query(lambda s: s.scalar(select(FeatureRequest.id).where(FeatureRequest.workspace_id == ws["other"])))
    session = db.new_session()
    try:
        request_service.update_request(session, ws["other"], "1", other_req, status="planned")
        session.commit()
    finally:
        session.close()
    assert items(ws["other"]) == []
