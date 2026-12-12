"""Feature 5: the inbox queue (app form, POST /inbound/<token>, seeded items)
and the MCP tools get_inbox, log_source(inbox_item_id) and ignore_inbox_item.
Ends with the demo flow from docs/SPEC.md, run through MCP."""

import io
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import db
from app.main import app
from app.models import InboxItem, Source
from scripts import seed as seed_script

KEY = "sd_feature5_inbox_key_eeee"
TOKEN = "in_feature5_inbound_token_ffff"
ADMIN = ("admin@northwind.demo", "admin-pass-123")
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}
SAMPLES = Path(__file__).resolve().parent.parent / "samples"


@pytest.fixture(scope="module")
def ws(database):
    session = db.new_session()
    try:
        result = seed_script.seed(session, api_key=KEY, admin_password=ADMIN[1], customer_password="cust-pass-123",
                                  inbound_token=TOKEN)
        session.commit()
        return result.workspace_id
    finally:
        session.close()


def call(client, tool, **arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    result = client.post(f"/mcp/k/{KEY}", json=body, headers=MCP_HEADERS).json()["result"]
    text = result["content"][0]["text"]
    return (not result.get("isError")), (text if result.get("isError") else json.loads(text))


def ok(client, tool, **arguments):
    good, data = call(client, tool, **arguments)
    assert good, data
    return data


def items(ws, status=None):
    session = db.new_session()
    try:
        stmt = select(InboxItem).where(InboxItem.workspace_id == ws)
        if status:
            stmt = stmt.where(InboxItem.status == status)
        return session.scalars(stmt.order_by(InboxItem.id)).all()
    finally:
        session.close()


# ---- POST /inbound/<token> --------------------------------------------------------------


def test_inbound_rejects_bad_token(ws):
    resp = TestClient(app).post("/inbound/not-a-token", json={"from": "a@b.demo", "subject": "Hi", "text": "x"})
    assert resp.status_code == 401


def test_inbound_adds_email_and_matches_account_by_domain(ws):
    resp = TestClient(app).post(f"/inbound/{TOKEN}", json={
        "from": "Priya Nair <priya.nair@lumenjewels.demo>", "subject": "Card limits for festive season",
        "text": "Can we raise card limits for store managers in October?", "received_at": "2026-12-11T09:30:00Z"})
    assert resp.status_code == 201
    item = next(i for i in items(ws) if i.title == "Card limits for festive season")
    assert item.kind == "email" and item.status == "unprocessed" and item.created_by == "inbound"
    assert item.body.startswith("From: Priya Nair <priya.nair@lumenjewels.demo>")
    session = db.new_session()
    try:
        from app.models import Account
        assert session.get(Account, item.account_id).name == "Lumen Jewels"
    finally:
        session.close()


def test_inbound_caps_body_at_200kb(ws):
    resp = TestClient(app).post(f"/inbound/{TOKEN}", json={"from": "x@y.demo", "subject": "Big", "text": "a" * 200_001})
    assert resp.status_code == 413


# ---- MCP: get_inbox, process, ignore ----------------------------------------------------------


def test_seeded_inbox_items(client, ws):
    data = ok(client, "get_inbox")
    titles = [i["title"] for i in data["items"]]
    assert "Tunebox Audio call: month-end reporting" in titles and "Re: Card rollout at the new centres" in titles
    tunebox = next(i for i in data["items"] if i["title"].startswith("Tunebox"))
    assert tunebox["kind"] == "call" and tunebox["account"]["name"] == "Tunebox Audio"
    assert "weekly Excel file" in tunebox["body"]
    assert ok(client, "whoami")["unprocessed_inbox_items"] >= 2


def test_processing_links_source_and_is_not_returned_again(client, ws):
    item = next(i for i in ok(client, "get_inbox")["items"] if i["title"].startswith("Re: Card rollout"))
    src = ok(client, "log_source", account_id=item["account"]["id"], kind="email", title=item["title"],
             inbox_item_id=item["id"])  # body comes from the item
    session = db.new_session()
    try:
        row = session.get(InboxItem, item["id"])
        assert (row.status, row.processed_source_id) == ("processed", src["source_id"])
        assert session.get(Source, src["source_id"]).body == row.body
    finally:
        session.close()
    assert item["id"] not in [i["id"] for i in ok(client, "get_inbox")["items"]]
    good, err = call(client, "log_source", account_id=item["account"]["id"], kind="email", title="again",
                     inbox_item_id=item["id"])
    assert not good and "already processed" in err


def test_ignore_inbox_item(client, ws):
    item = next(i for i in ok(client, "get_inbox")["items"] if i["title"] == "Card limits for festive season")
    assert ok(client, "ignore_inbox_item", inbox_item_id=item["id"], reason="Not a product signal")["status"] == "ignored"
    assert item["id"] not in [i["id"] for i in ok(client, "get_inbox")["items"]]


# ---- App ------------------------------------------------------------------------------------


def admin():
    c = TestClient(app, follow_redirects=False)
    c.post("/app/login", data={"email": ADMIN[0], "password": ADMIN[1]})
    return c


def test_inbox_page_tabs_and_menu_count(ws):
    c = admin()
    html = c.get("/app/inbox").text
    assert "Drop it in once" in html and "Tunebox Audio call: month-end reporting" in html
    assert "Inbox" in html and "Unprocessed (" in html
    processed = c.get("/app/inbox?tab=processed").text
    assert "Re: Card rollout at the new centres" in processed and "Processed → source" in processed
    assert "Ignored" in processed


def test_add_to_inbox_by_paste_and_upload(ws):
    c = admin()
    resp = c.post("/app/x/inbox", headers={"HX-Request": "true"},
                  data={"kind": "call", "title": "Pasted note", "text": "They want receipts by WhatsApp.", "account_id": ""})
    assert resp.status_code == 204
    files = {"file": ("standup.vtt", io.BytesIO(b"WEBVTT\n\n00:01 --> 00:05\nWe need Tally sync."), "text/vtt")}
    resp = c.post("/app/x/inbox", headers={"HX-Request": "true"}, data={"kind": "transcript", "title": ""}, files=files)
    assert resp.status_code == 204
    titles = [i.title for i in items(ws, "unprocessed")]
    assert "Pasted note" in titles and "standup.vtt" in titles
    bad = c.post("/app/x/inbox", headers={"HX-Request": "true"}, data={"kind": "call"},
                 files={"file": ("notes.pdf", io.BytesIO(b"%PDF"), "application/pdf")})
    assert bad.status_code == 400


# ---- The demo flow, through MCP ------------------------------------------------------------------


def log_sample(client, account, kind, filename, quote):
    acc = ok(client, "list_accounts", query=account)["accounts"][0]["id"]
    body = (SAMPLES / filename).read_text(encoding="utf-8")
    src = ok(client, "log_source", account_id=acc, kind=kind, title=filename, body=body)["source_id"]
    sig = ok(client, "log_signal", account_id=acc, source_id=src, type="request",
             title="Scheduled Excel export of expense reports", quote=quote)
    assert sig["quote_status"] == "verified", sig
    return sig["signal_id"]


def test_demo_flow(client, ws):
    # 1. Three samples, three accounts, every quote verified.
    s1 = log_sample(client, "Zippy", "call", "call_note.txt",
                    "Our finance team rebuilds the expense report in Excel every Monday. Can it just land in our inbox?")
    s2 = log_sample(client, "Kestrel", "transcript", "transcript.txt",
                    "We export card spends to Excel by hand every week before month-end close.")
    s3 = log_sample(client, "Lumen", "email", "email.txt",
                    "Is a scheduled Excel export of expense reports on your roadmap?")
    created = ok(client, "upsert_feature_request", title="Scheduled Excel export of expense reports",
                 evidence_signal_ids=[s1, s2, s3], urgency="high", classification="scale_blocker")
    assert (created["accounts"], created["mentions"], created["arr"]) == (3, 3, 51_00_000)  # ₹51L

    # 2. The server catches a duplicate title.
    held = ok(client, "upsert_feature_request", title="Weekly Excel export")
    assert held["created"] is False and held["possible_duplicates"][0]["id"] == created["request_id"]

    # 3. "Process my SignalDesk inbox": the Tunebox call adds a 4th account.
    item = next(i for i in ok(client, "get_inbox")["items"] if i["title"].startswith("Tunebox"))
    src = ok(client, "log_source", account_id=item["account"]["id"], kind="call", title=item["title"],
             inbox_item_id=item["id"])["source_id"]
    sig = ok(client, "log_signal", account_id=item["account"]["id"], source_id=src, type="request",
             title="Weekly Excel export", quote="Could it come out as a weekly Excel file on its own?")
    assert sig["quote_status"] == "verified"
    match = ok(client, "find_requests", query="Weekly Excel export")["requests"][0]
    assert match["id"] == created["request_id"]
    final = ok(client, "upsert_feature_request", request_id=match["id"], evidence_signal_ids=[sig["signal_id"]])
    assert (final["accounts"], final["mentions"], final["arr"]) == (4, 4, 63_00_000)
