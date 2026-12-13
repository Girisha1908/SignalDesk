"""Feature 12: the live demo, end to end, as Claude drives it through MCP.

After Reset demo data and logging the three samples:
- the Excel export request has 3 accounts and ₹51L (ARR and tier come from
  scripts/demo_accounts.py when Claude creates the demo customers),
- the Inbox holds the 2 seeded items,
- the Shipped email preview lists exactly Rohan Mehta, Dr. Anil Rao, Meera Iyer and Priya
  Nair (Claude saved each from the email address in their sample),
- Activity has one upsert_feature_request row per call.
"""

import json
import re
from pathlib import Path

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import db
from app.main import app
from app.models import Activity, Workspace
from app.services import outbox
from scripts import seed as seed_script

KEY = "sd_feature12_demo_key_mmmm"
ADMIN = ("admin@northwind.demo", "admin-pass-123")
HX = {"HX-Request": "true"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}
SAMPLES = Path(__file__).resolve().parent.parent / "samples"
TITLE = "Scheduled Excel export of expense reports"

# (account, domain Claude reads from the source, kind, file, the customer's exact words, contact name)
SAMPLE_RUN = [
    ("Zippy Rides", "zippyrides.demo", "call", "call_note.txt",
     "Our finance team rebuilds the expense report in Excel every Monday. Can it just land in our inbox?",
     "Rohan Mehta"),
    ("Kestrel Health", "kestrelhealth.demo", "transcript", "transcript.txt",
     "We export card spends to Excel by hand every week before month-end close.", "Meera Iyer"),
    ("Lumen Jewels", "lumenjewels.demo", "email", "email.txt",
     "Is a scheduled Excel export of expense reports on your roadmap?", "Priya Nair"),
]


@pytest.fixture(scope="module")
def ws(database):
    """Exactly what Settings > Reset demo data builds."""
    mp = pytest.MonkeyPatch()
    mp.setenv("DEMO_WORKSPACE_KEY", KEY)
    mp.setenv("DEMO_ADMIN_PASSWORD", ADMIN[1])
    session = db.new_session()
    try:
        result = seed_script.seed_from_env(session)
        session.commit()
        yield result.workspace_id
    finally:
        session.close()
        mp.undo()


def ok(client, tool, **arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    resp = client.post("/mcp", json=body, headers={**MCP_HEADERS, "Authorization": f"Bearer {KEY}"})
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    assert not result.get("isError"), result
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


def customer_people(text: str) -> list[tuple[str, str]]:
    """Every "Name <address@customer.demo>" in a sample, except Northwind Spend's own people."""
    return [(name.strip(), address) for name, address in re.findall(r"([A-Z][\w. ]+?) <([^>@]+@[^>]+\.demo)>", text)
            if not address.endswith("@northwind.demo")]


def email_in(text: str, name: str) -> str:
    """The address the sample gives next to this person's name."""
    match = re.search(re.escape(name) + r"\s*<([^>]+@[^>]+\.demo)>", text)
    assert match, f"{name} has no .demo email in the sample"
    return match.group(1)


def upsert_rows(ws_id):
    session = db.new_session()
    try:
        return list(session.scalars(select(Activity).where(Activity.workspace_id == ws_id,
                                                           Activity.action == "upsert_feature_request")))
    finally:
        session.close()


@pytest.fixture(scope="module")
def excel(ws, client):
    """Log the three samples the way Claude does; returns the request id."""
    signal_ids = []
    for name, domain, kind, filename, quote, person in SAMPLE_RUN:
        body = (SAMPLES / filename).read_text(encoding="utf-8")
        acc = ok(client, "upsert_account", name=name, domain=domain)["id"]
        src = ok(client, "log_source", account_id=acc, kind=kind, title=filename, body=body)["source_id"]
        sig = ok(client, "log_signal", account_id=acc, source_id=src, type="request", title=TITLE, quote=quote)
        assert sig["quote_status"] == "verified"
        signal_ids.append(sig["signal_id"])
        ok(client, "add_contact", account_id=acc, name=person, contact_email=email_in(body, person))
        for other, address in customer_people(body):  # everyone else the sample names with an address
            if other != person:
                ok(client, "add_contact", account_id=acc, name=other, contact_email=address)
    created = ok(client, "upsert_feature_request", title=TITLE, evidence_signal_ids=signal_ids[:1],
                 description="Email the weekly expense report as an Excel file.")
    ok(client, "upsert_feature_request", request_id=created["request_id"], evidence_signal_ids=signal_ids[1:])
    return created["request_id"]


def test_reset_starts_with_the_two_inbox_items(ws, client):
    items = ok(client, "get_inbox")["items"]
    assert sorted(i["title"] for i in items) == ["Re: Card rollout at the new centres",
                                                  "Tunebox Audio call: month-end reporting"]
    assert all(i["account"] is None for i in items)  # Claude creates the account while processing


def test_excel_request_has_three_accounts_and_51_lakh(ws, client, excel):
    match = ok(client, "find_requests", query=TITLE)["requests"][0]
    assert (match["id"], match["accounts"], match["arr"]) == (excel, 3, 51_00_000)
    tiers = {a["name"]: (a["segment"], a["arr"]) for a in ok(client, "list_accounts")["accounts"]}
    assert tiers == {"Zippy Rides": ("mid_market", 18_00_000), "Kestrel Health": ("enterprise", 24_00_000),
                     "Lumen Jewels": ("smb", 9_00_000)}
    page = TestClient(app, follow_redirects=False)
    assert page.post("/app/login", data={"email": ADMIN[0], "password": ADMIN[1]}).status_code == 303
    assert "₹51L" in page.get("/app/requests").text


def test_one_activity_row_per_upsert_call(ws, excel):
    rows = upsert_rows(ws)
    assert len(rows) == 2  # one create (with its first evidence), one add of the other two
    created, added = sorted(rows, key=lambda r: r.id)
    assert created.detail_json["created"] is True and len(created.detail_json["added_signal_ids"]) == 1
    assert "created" not in added.detail_json and len(added.detail_json["added_signal_ids"]) == 2


def test_duplicate_check_writes_no_activity(ws, client, excel):
    before = len(upsert_rows(ws))
    held = ok(client, "upsert_feature_request", title="Weekly Excel export")
    assert held["created"] is False and held["possible_duplicates"][0]["id"] == excel
    assert len(upsert_rows(ws)) == before


def test_shipped_preview_lists_rohan_meera_and_priya(ws, excel):
    admin = TestClient(app, follow_redirects=False)
    assert admin.post("/app/login", data={"email": ADMIN[0], "password": ADMIN[1]}).status_code == 303
    assert admin.post(f"/app/x/requests/{excel}/field", headers=HX, data={"status": "shipped"}).status_code == 204
    session = db.new_session()
    try:
        kind, drafts = outbox.preview(session, ws, excel)
    finally:
        session.close()
    assert kind == "shipped"
    assert sorted((d.contact.name, d.contact.email) for d in drafts) == [
        ("Dr. Anil Rao", "anil.rao@kestrelhealth.demo"),
        ("Meera Iyer", "meera.iyer@kestrelhealth.demo"),
        ("Priya Nair", "priya.nair@lumenjewels.demo"),
        ("Rohan Mehta", "rohan.mehta@zippyrides.demo"),
    ]
    page = admin.get(f"/app/requests/{excel}").text
    assert "Confirm and send 4" in page


def test_autofill_never_touches_other_workspaces(ws):
    from app.services.accounts import upsert_account

    session = db.new_session()
    try:
        other = Workspace(name="Other", slug="autofill-other", api_key_hash="y" * 64, api_key_last4="yyyy")
        session.add(other)
        session.flush()
        acc, created = upsert_account(session, other.id, "claude", "Zippy Rides", "zippyrides.demo")
        assert created and (acc.arr, acc.segment) == (None, None)
        session.rollback()
    finally:
        session.close()
