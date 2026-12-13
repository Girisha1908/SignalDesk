"""Feature 15: the prompts the demo suggests, as Claude would run them, and
what the app shows afterwards.

- "What should we build next?" -> get_board, same order as Requests by ARR.
- "Which customers are waiting on us for an update?" -> list_waiting, same
  rows as Requests > Waiting on us.
- "What happened this week?" -> get_digest, same numbers as /app/digest.
- "Create a task to follow up with Zippy Rides." -> create_task: owner is
  the admin, due in 3 days, shown in Action Centre as "Created by Claude".
- "Which enterprise accounts mentioned API latency or stalled onboarding in
  the last 30 days? Show the quotes." -> search_signals.
- After the three samples the Excel request and the digest show ₹51L.
"""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import db
from app.main import app
from app.models import FeatureRequest
from app.services import tasks as task_service
from scripts import seed as seed_script

KEY = "sd_feature15_prompts_key_qqqq"
ADMIN = ("admin@northwind.demo", "admin-pass-123")
MEMBER = ("liam@northwind.demo", "admin-pass-123")
HX = {"HX-Request": "true"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}
SAMPLES = Path(__file__).resolve().parent.parent / "samples"
EXCEL = "Scheduled Excel export of expense reports"
SAMPLE_RUN = [
    ("Zippy Rides", "call", "call_note.txt",
     "Our finance team rebuilds the expense report in Excel every Monday. Can it just land in our inbox?"),
    ("Kestrel Health", "transcript", "transcript.txt",
     "We export card spends to Excel by hand every week before month-end close."),
    ("Lumen Jewels", "email", "email.txt", "Is a scheduled Excel export of expense reports on your roadmap?"),
]


@pytest.fixture(scope="module")
def ws(database):
    """Reset demo data: an empty demo workspace."""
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


def browser(creds=ADMIN):
    c = TestClient(app, follow_redirects=False)
    assert c.post("/app/login", data={"email": creds[0], "password": creds[1]}).status_code == 303
    return c


def page_request_ids(html: str) -> list[int]:
    """Request ids in the order the Requests table lists them."""
    table = html[html.index('aria-label="Feature requests"'):]
    ids = []
    for rid in re.findall(r'href="/app/requests/(\d+)"', table):
        if int(rid) not in ids:
            ids.append(int(rid))
    return ids


@pytest.fixture(scope="module")
def demo(ws, client):
    """The three samples logged as Claude does, plus a two-account request
    from companies outside the demo map (ARR not set) and a one-account one."""
    accounts, signals = {}, []
    for name, kind, filename, quote in SAMPLE_RUN:
        body = (SAMPLES / filename).read_text(encoding="utf-8")
        acc = ok(client, "upsert_account", name=name)["id"]
        accounts[name] = acc
        src = ok(client, "log_source", account_id=acc, kind=kind, title=filename, body=body)["source_id"]
        signals.append(ok(client, "log_signal", account_id=acc, source_id=src, type="request", title=EXCEL,
                          quote=quote)["signal_id"])
    excel = ok(client, "upsert_feature_request", title=EXCEL, evidence_signal_ids=signals)["request_id"]

    def request_from(names, title, quote):
        sig_ids = []
        for name in names:
            acc = accounts.get(name) or ok(client, "upsert_account", name=name)["id"]
            accounts[name] = acc
            src = ok(client, "log_source", account_id=acc, kind="call", title=f"{name} call",
                     body=f"Notes. {quote} Thanks.")["source_id"]
            sig_ids.append(ok(client, "log_signal", account_id=acc, source_id=src, type="request", title=title,
                              quote=quote)["signal_id"])
        return ok(client, "upsert_feature_request", title=title, evidence_signal_ids=sig_ids,
                  confirm_new=True)["request_id"]

    unknown_two = request_from(["Orbit Cabs", "Pebble Labs"], "Hindi language receipts",
                               "We need receipts in Hindi for our drivers.")
    lumen_only = request_from(["Lumen Jewels"], "Dark mode for the card app", "Our team wants dark mode.")
    return {"excel": excel, "unknown_two": unknown_two, "lumen_only": lumen_only, "accounts": accounts}


# ---- ARR after the samples -------------------------------------------------------


def test_samples_give_51l_on_requests_and_digest(ws, client, demo):
    admin = browser()
    assert "₹51L" in admin.get(f"/app/requests/{demo['excel']}").text
    digest = admin.get("/app/digest").text
    bars = digest[digest.index('id="top-title"'):digest.index('id="risks-title"')]
    assert "₹51L · 3 accounts" in bars and "₹0" not in bars
    assert "ARR not set · 2 accounts" in bars  # Orbit + Pebble: no demo revenue, never ₹0
    assert "Scheduled Excel export of expense reports (₹51L ARR, new)" in ok(client, "get_digest")["text"]


# ---- What should we build next? ----------------------------------------------------


def test_build_next_matches_the_requests_page_order(ws, client, demo):
    board = ok(client, "get_board")["top_requests"]
    assert [r["id"] for r in board] == page_request_ids(browser(MEMBER).get("/app/requests").text)
    # Known ARR first (Excel 51L, Lumen's 9L), then the unknown pair by accounts.
    assert [r["id"] for r in board] == [demo["excel"], demo["lumen_only"], demo["unknown_two"]]
    assert (board[0]["arr"], board[0]["accounts"]) == (51_00_000, 3)
    assert (board[2]["arr"], board[2]["arr_not_set"]) == (0, 2)


# ---- Waiting on us -------------------------------------------------------------------


def test_waiting_matches_the_waiting_tab(ws, client, demo):
    admin = browser()
    assert admin.post(f"/app/x/requests/{demo['excel']}/field", headers=HX,
                      data={"status": "planned"}).status_code == 204
    session = db.new_session()  # planned 40 days ago, with no email since
    try:
        session.get(FeatureRequest, demo["excel"]).status_changed_at = datetime.now(timezone.utc) - timedelta(days=40)
        session.commit()
    finally:
        session.close()
    items = ok(client, "list_waiting")["waiting"]
    assert sorted(i["account"] for i in items) == ["Kestrel Health", "Lumen Jewels", "Zippy Rides"]
    tab = admin.get("/app/requests?status=waiting").text
    for item in items:
        assert item["account"] in tab and f"{item['days']} days" in tab
    assert tab.count("Send update") == len(items)


# ---- What happened this week? ---------------------------------------------------------


def test_digest_tool_matches_the_digest_page(ws, client, demo):
    d = ok(client, "get_digest")
    html = browser().get("/app/digest").text
    cards = re.findall(r'<a href="([^"]+)" class="block h-full[^>]*>.*?metric[^>]*>?.*?</a>', html, re.S)
    assert len(re.findall(r'class="block h-full rounded', html)) == 4  # every card is a link
    for href in ("/app/requests?days=7", "/app/signals?type=risk", "/app/requests?status=waiting"):
        assert f'href="{href}"' in html
    numbers = re.sub(r"<[^>]+>", " ", html)
    assert re.search(rf"NEW REQUESTS\s+{len(d['new_requests'])}\b", numbers)
    assert re.search(rf"CUSTOMERS WAITING\s+{len(d['waiting'])}\b", numbers)
    assert "See the email we&#39;ll send" in html or "See the email we'll send" in html
    assert "<details" in html and "<details open" not in html  # the email starts closed
    assert cards is not None


# ---- Create a task --------------------------------------------------------------------


def test_create_task_shows_in_action_centre_as_claudes(ws, client, demo):
    admin = browser()

    def open_count():
        html = admin.get("/app/tasks").text
        return int(re.search(r"<span>Action Centre</span>\s*<span[^>]*>(\d+)</span>", html).group(1)), html

    before, _ = open_count()
    task = ok(client, "create_task", account_id=demo["accounts"]["Zippy Rides"],
              title="Follow up with Zippy Rides")
    assert task["due_date"] == task_service.default_due()
    after, html = open_count()
    assert after == before + 1
    row = html[html.index(f'id="task-{task["task_id"]}"'):]
    row = row[:row.index("</li>")]
    assert "Follow up with Zippy Rides" in row and "Created by Claude" in row
    assert re.search(r'<option value="\d+" selected>Maya Chen</option>', row)  # owner: the admin
    given = ok(client, "create_task", account_id=demo["accounts"]["Zippy Rides"], title="Send the GL demo",
               due_date="2027-01-15")
    assert given["due_date"] == "2027-01-15"


def test_default_due_is_three_days_out():
    from datetime import date
    assert task_service.default_due(date(2026, 12, 30)) == "2027-01-02"


# ---- Cross-account search ---------------------------------------------------------------


def test_search_answers_the_enterprise_question_with_quotes(ws, client, demo):
    kestrel = demo["accounts"]["Kestrel Health"]  # enterprise (demo auto-fill)
    lumen = demo["accounts"]["Lumen Jewels"]      # smb
    body = "Ops sync\n[00:01:05] Ravi: The API latency is hurting card approvals at the front desk.\n"
    src = ok(client, "log_source", account_id=kestrel, kind="call", title="Kestrel ops sync", body=body)
    ok(client, "log_signal", account_id=kestrel, source_id=src["source_id"], type="risk", category="adoption",
       title="API latency slows card approvals", quote="The API latency is hurting card approvals at the front desk.")
    src = ok(client, "log_source", account_id=lumen, kind="call", title="Lumen sync",
             body="Their onboarding stalled after week one.")
    ok(client, "log_signal", account_id=lumen, source_id=src["source_id"], type="risk", category="adoption",
       title="Onboarding stalled", quote="Their onboarding stalled after week one.")
    out = ok(client, "search_signals", terms=["API latency", "stalled onboarding", "onboarding"],
             segment="enterprise", since_days=30)
    assert [a["name"] for a in out["accounts"]] == ["Kestrel Health"]  # Lumen is smb
    hit = next(s for s in out["signals"] if s["account"]["id"] == kestrel)
    assert hit["quote"] == "The API latency is hurting card approvals at the front desk."
    assert hit["timestamp"] == "00:01:05" and hit["quote_status"] == "verified"
