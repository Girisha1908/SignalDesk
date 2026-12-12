"""Feature 1: quote verification against the source body."""

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import db
from app.main import app
from app.models import Signal
from app.services import quotes
from scripts import seed as seed_script

KEY = "sd_feature1_quotes_key_aaaa"
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
           "MCP-Protocol-Version": "2025-06-18"}
BODY = ("Call note: Zippy Rides finance check-in\n\n"
        "Rohan said: “Our finance team rebuilds the expense report in Excel every Monday. "
        "Can it just land in our inbox?”\nHe also asked about card limits.")


# ---- The matching itself -----------------------------------------------------------


def test_exact_quote_is_verified():
    r = quotes.check("Our finance team rebuilds the expense report in Excel every Monday.", BODY)
    assert (r.status, r.score) == ("verified", 1.0)
    assert BODY[r.start:r.end].startswith("Our finance team")


def test_curly_quotes_case_and_spaces_still_verified():
    """Normalising (straight quotes, lowercase, collapsed spaces, edge punctuation)
    makes these exact."""
    r = quotes.check("“our FINANCE team   rebuilds the expense report\n in Excel every Monday.”", BODY)
    assert r.status == "verified"


def test_small_wording_change_is_close_match():
    r = quotes.check("Our finance team rebuilds the expense reports in Excel each Monday.", BODY)
    assert r.status == "close_match" and 0.90 <= r.score < 1.0
    assert "finance team" in BODY[r.start:r.end]


def test_invented_quote_is_not_found():
    r = quotes.check("We need Okta single sign-on before March.", BODY)
    assert r.status == "not_found" and r.score < 0.90 and r.start is None


def test_empty_body_is_not_found():
    assert quotes.check("Anything", None).status == "not_found"


def test_big_body_stays_fast():
    import time
    big = BODY * 1500  # ~250 KB of text
    start = time.time()
    assert quotes.check("A sentence nobody ever said in any of these calls.", big).status == "not_found"
    assert time.time() - start < 5


# ---- Through MCP -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def seeded(database):
    session = db.new_session()
    try:
        seed_script.seed(session, api_key=KEY, admin_password="admin-pass-123", customer_password="cust-pass-123")
        session.commit()
    finally:
        session.close()


def call(client, tool, **arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    result = client.post(f"/mcp/k/{KEY}", json=body, headers=HEADERS).json()["result"]
    import json
    text = result["content"][0]["text"]
    return (not result.get("isError")), (text if result.get("isError") else json.loads(text))


def zippy(client):
    return call(client, "list_accounts", query="Zippy")[1]["accounts"][0]["id"]


def test_log_source_requires_body(client, seeded):
    ok, err = call(client, "log_source", account_id=zippy(client), kind="call", title="No body", body="  ")
    assert not ok and "body is required" in err


def test_log_source_rejects_body_over_200kb(client, seeded):
    ok, err = call(client, "log_source", account_id=zippy(client), kind="call", title="Huge", body="x" * 200_001)
    assert not ok and "200 KB" in err


def test_seeded_quotes_are_all_verified(seeded):
    session = db.new_session()
    try:
        from app.models import Workspace
        ws = session.scalar(select(Workspace.id).where(Workspace.slug == "northwind"))
        statuses = set(session.scalars(select(Signal.quote_status).where(Signal.workspace_id == ws)))
        assert statuses == {"verified"}
    finally:
        session.close()


def test_not_found_quote_is_saved_flagged_and_fixable(client, seeded):
    acc = zippy(client)
    src = call(client, "log_source", account_id=acc, kind="call", title="Check-in", body=BODY)[1]["source_id"]

    ok, data = call(client, "log_signal", account_id=acc, source_id=src, type="request",
                    title="Excel export", quote="They want their Excel reports emailed automatically.")
    assert ok and data["quote_status"] == "not_found"
    assert data["quote_message"].startswith("Quote not found in source. Copy the customer's exact words")

    ok, fixed = call(client, "update_signal_quote", signal_id=data["signal_id"],
                     quote="Can it just land in our inbox?")
    assert ok and fixed["quote_status"] == "verified" and "quote_message" not in fixed

    ok, close = call(client, "update_signal_quote", signal_id=data["signal_id"],
                     quote="Our finance team rebuilds the expense reports in Excel each Monday.")
    assert ok and close["quote_status"] == "close_match"


def test_verified_quote_through_mcp(client, seeded):
    acc = zippy(client)
    src = call(client, "log_source", account_id=acc, kind="email", title="Email", body=BODY)[1]["source_id"]
    ok, data = call(client, "log_signal", account_id=acc, source_id=src, type="request", title="Inbox delivery",
                    quote="Can it just land in our inbox?")
    assert ok and data["quote_status"] == "verified" and data["quote_score"] == 1.0


# ---- In the app ------------------------------------------------------------------------


def test_view_source_highlights_quote(seeded):
    c = TestClient(app, follow_redirects=False)
    c.post("/app/login", data={"email": "admin@northwind.demo", "password": "admin-pass-123"})
    session = db.new_session()
    try:
        from app.models import Workspace
        ws = session.scalar(select(Workspace.id).where(Workspace.slug == "northwind"))
        sig = session.scalar(select(Signal).where(Signal.title == "Launching in Pune and Jaipur next quarter",
                                                  Signal.workspace_id == ws))
    finally:
        session.close()
    html = c.get(f"/app/sources/{sig.source_id}?signal={sig.id}").text
    assert '<mark id="quote"' in html and "Quote verified" in html
    assert "launching in Pune and Jaipur next quarter" in html.split('<mark id="quote"')[1].split("</mark>")[0]
    cards = c.get("/app/signals").text
    assert "✓ Quote verified" in cards and "View source" in cards
    assert "VERIFIED" in c.get("/app").text
