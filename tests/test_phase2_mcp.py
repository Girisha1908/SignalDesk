"""Phase 2: the MCP server over real HTTP, both auth methods, every tool,
de-duplication, categories, and workspace isolation.

Calls go through the full ASGI app (auth wrapper + MCP transport) with plain
JSON-RPC, exactly what Claude's connector sends.
"""

import json
import uuid

import pytest
from sqlalchemy import select

from app import auth, db
from app.models import Activity, FeatureRequest, SignalCategory, Workspace
from app.services import categories as category_service
from app.services.accounts import upsert_account
from scripts import seed as seed_script

KEY1 = "sd_test_workspace_one_key_0001"
KEY2 = "sd_test_workspace_two_key_0002"
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
           "MCP-Protocol-Version": "2025-06-18"}


# ---- Fixtures and helpers -------------------------------------------------


@pytest.fixture(scope="module")
def workspaces(database):
    """Workspace 1 = the Northwind Spend seed. Workspace 2 = a small second
    customer with the default categories and one account."""
    session = db.new_session()
    try:
        session.query(Workspace).filter(Workspace.slug == "second").delete()
        result = seed_script.seed(session, api_key=KEY1, admin_password="pw", customer_password="pw")
        ws2 = Workspace(name="Second Co", slug="second", api_key_hash=auth.hash_api_key(KEY2),
                        api_key_last4=KEY2[-4:])
        session.add(ws2)
        session.flush()
        category_service.create_defaults(session, ws2.id, actor="seed")
        acc2, _ = upsert_account(session, ws2.id, "seed", "Other Customer Ltd", "othercustomer.demo")
        session.commit()
        yield {"ws1": result.workspace_id, "ws2": ws2.id, "ws2_account": acc2.id}
    finally:
        session.close()


def rpc(client, method, params=None, key=KEY1, via="bearer"):
    """POST one JSON-RPC message to /mcp (bearer) or /mcp/k/<key> (path)."""
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    if via == "bearer":
        return client.post("/mcp", json=body, headers={**HEADERS, "Authorization": f"Bearer {key}"})
    return client.post(f"/mcp/k/{key}", json=body, headers=HEADERS)


def call(client, tool, key=KEY1, via="bearer", **arguments):
    """Call a tool; return (ok, data). data is the tool's JSON or error text."""
    resp = rpc(client, "tools/call", {"name": tool, "arguments": arguments}, key, via)
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    text = result["content"][0]["text"] if result.get("content") else ""
    if result.get("isError"):
        return False, text
    return True, result.get("structuredContent") or json.loads(text)


def ok(client, tool, **arguments):
    good, data = call(client, tool, **arguments)
    assert good, data
    return data


def account_id(client, name, key=KEY1):
    data = ok(client, "list_accounts", key=key, query=name)
    return data["accounts"][0]["id"]


def new_source(client, account, title=None, key=KEY1, body="Notes from the call."):
    title = title or f"Test source {uuid.uuid4().hex[:6]}"
    return ok(client, "log_source", key=key, account_id=account, kind="call", title=title, body=body,
              occurred_at="2026-12-11")["source_id"]


def activity_actions(ws_id, entity=None):
    session = db.new_session()
    try:
        stmt = select(Activity).where(Activity.workspace_id == ws_id)
        if entity:
            stmt = stmt.where(Activity.entity == entity)
        return [(a.actor, a.action) for a in session.scalars(stmt)]
    finally:
        session.close()


# ---- Auth -----------------------------------------------------------------


def test_bearer_key_works(client, workspaces):
    good, data = call(client, "whoami", via="bearer")
    assert good and data["workspace"] == "Northwind Spend"


def test_secret_path_key_works(client, workspaces):
    good, data = call(client, "whoami", via="path")
    assert good and data["workspace"] == "Northwind Spend"


@pytest.mark.parametrize("via", ["bearer", "path"])
def test_unknown_key_is_401(client, workspaces, via):
    resp = rpc(client, "tools/list", key="sd_not_a_real_key", via=via)
    assert resp.status_code == 401


def test_missing_key_is_401(client, workspaces):
    resp = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=HEADERS)
    assert resp.status_code == 401
    resp = client.post("/mcp/k/", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=HEADERS)
    assert resp.status_code == 401


def test_initialize_sends_server_instructions(client, workspaces):
    resp = rpc(client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "test", "version": "1"}})
    instructions = resp.json()["result"]["instructions"]
    assert instructions.startswith("You are logging customer signals into SignalDesk.")
    assert "Use an existing category whenever reasonable" in instructions
    assert "suggested_category only when none fits" in instructions


# ---- Tool list and forbidden arguments ------------------------------------


def tool_schemas(client):
    return {t["name"]: t["inputSchema"] for t in rpc(client, "tools/list").json()["result"]["tools"]}


def test_exactly_the_expected_tools(client, workspaces):
    from tests.conftest import MCP_TOOLS
    assert set(tool_schemas(client)) == MCP_TOOLS


def test_no_tool_accepts_status_portal_users_or_keys(client, workspaces):
    forbidden = {"status", "portal_visible", "portal_title", "portal_note", "password", "role",
                 "api_key", "email"}
    for name, schema in tool_schemas(client).items():
        params = set(schema.get("properties", {}))
        assert not params & forbidden, (name, params & forbidden)


# ---- Read tools ------------------------------------------------------------


def test_whoami_lists_active_categories(client, workspaces):
    data = ok(client, "whoami")
    cats = {c["name"]: c["applies_to"] for c in data["categories"]}
    assert cats == {"expansion": "opportunity", "upsell": "opportunity", "contract": "opportunity",
                    "integration": "opportunity", "competitor": "risk", "adoption": "risk"}
    assert data["accounts"] == 5 and data["open_risks"] >= 2
    assert data["app_url"].endswith("/app")


def test_list_accounts_filters(client, workspaces):
    names = [a["name"] for a in ok(client, "list_accounts", query="zip")["accounts"]]
    assert names == ["Zippy Rides"]
    assert len(ok(client, "list_accounts")["accounts"]) == 5


def test_get_board(client, workspaces):
    board = ok(client, "get_board")
    assert board["top_requests"][0]["title"] == "Auto-map GL codes on card spends"
    assert board["top_requests"][0]["accounts"] == 2
    assert len(board["risks"]) >= 2
    tunebox = account_id(client, "Tunebox")
    titles = [r["title"] for r in ok(client, "get_board", account_id=tunebox)["top_requests"]]
    assert titles == ["Slack alerts for declined cards"]


# ---- Write tools -----------------------------------------------------------


def test_upsert_account_matches_name_or_domain(client, workspaces):
    zippy = account_id(client, "Zippy")
    assert ok(client, "upsert_account", name="ZIPPY RIDES")["id"] == zippy
    assert ok(client, "upsert_account", name="Zippy Rides Pvt Ltd", domain="https://www.zippyrides.demo/")["id"] == zippy
    created = ok(client, "upsert_account", name="Pebble Pay", domain="pebblepay.demo")
    assert created["created"] is True
    assert ("claude", "upsert_account") in activity_actions(workspaces["ws1"], "account")


def test_log_source_records_activity(client, workspaces):
    data = ok(client, "log_source", account_id=account_id(client, "Zippy"), kind="email",
              title="Unique source title for activity", body="Hello from Zippy.", occurred_at="2026-12-09")
    assert data["source_id"] > 0
    assert ("claude", "log_source") in activity_actions(workspaces["ws1"], "source")


def test_log_signal_with_category(client, workspaces):
    zippy = account_id(client, "Zippy")
    src = new_source(client, zippy)
    data = ok(client, "log_signal", account_id=zippy, source_id=src, type="opportunity",
              title="Needs cards for two new city teams", quote="We'll need cards for two new city teams soon.",
              priority="high", tag="V", category="Expansion")  # any case
    assert data["category"] == "expansion" and data["category_status"] == "active"
    assert "/app/signals" in data["app_url"]


def test_log_signal_refuses_empty_quote(client, workspaces):
    zippy = account_id(client, "Zippy")
    src = new_source(client, zippy)
    for quote in ("", "   "):
        good, err = call(client, "log_signal", account_id=zippy, source_id=src, type="risk",
                         title="No quote", quote=quote, category="competitor")
        assert not good and "quote is required" in err


def test_log_signal_refuses_missing_source(client, workspaces):
    good, err = call(client, "log_signal", account_id=account_id(client, "Zippy"), source_id=999999,
                     type="risk", title="Bad source", quote="Some words.", category="competitor")
    assert not good and "No source 999999" in err


def test_log_signal_rejects_unknown_category_without_suggestion(client, workspaces):
    zippy = account_id(client, "Zippy")
    good, err = call(client, "log_signal", account_id=zippy, source_id=new_source(client, zippy),
                     type="opportunity", title="Unknown category", quote="Words.", category="partnership")
    assert not good and "not an active opportunity category" in err and "expansion" in err


def test_log_signal_rejects_category_for_wrong_type(client, workspaces):
    zippy = account_id(client, "Zippy")
    good, err = call(client, "log_signal", account_id=zippy, source_id=new_source(client, zippy),
                     type="risk", title="Wrong type", quote="Words.", category="expansion")
    assert not good and "not an active risk category" in err


def test_log_signal_requires_category_for_opportunities(client, workspaces):
    zippy = account_id(client, "Zippy")
    good, err = call(client, "log_signal", account_id=zippy, source_id=new_source(client, zippy),
                     type="opportunity", title="No category", quote="Words.")
    assert not good and "needs a category" in err


def test_suggested_category_is_created_as_suggested(client, workspaces):
    zippy = account_id(client, "Zippy")
    data = ok(client, "log_signal", account_id=zippy, source_id=new_source(client, zippy), type="risk",
              title="Finance lead is leaving", quote="I'm moving to another company in March.",
              suggested_category="Champion change")
    assert data["category"] == "champion change" and data["category_status"] == "suggested"
    assert ("claude", "suggest_category") in activity_actions(workspaces["ws1"], "signal_category")
    # A suggestion is not active, so whoami does not offer it yet.
    names = [c["name"] for c in ok(client, "whoami")["categories"]]
    assert "champion change" not in names


# ---- Feature requests and de-duplication ----------------------------------


def log_request_signal(client, account_name, quote, title):
    acc = account_id(client, account_name)
    src = new_source(client, acc, f"{account_name} source for {title}", body=f"They said: {quote}")
    data = ok(client, "log_signal", account_id=acc, source_id=src, type="request", title=title, quote=quote)
    return data


def test_find_requests(client, workspaces):
    titles = [r["title"] for r in ok(client, "find_requests", query="GL codes for card spends")["requests"]]
    assert titles[0] == "Auto-map GL codes on card spends"


def test_three_sources_one_request(client, workspaces):
    """Three accounts ask for the same thing in different words: one request,
    three pieces of evidence, three accounts."""
    s1 = log_request_signal(client, "Zippy", "Our finance team rebuilds the expense report in Excel every Monday. "
                            "Can it just land in our inbox?", "Scheduled Excel export of expense reports")
    created = ok(client, "upsert_feature_request", title="Scheduled Excel export of expense reports",
                 description="Email the expense report as an Excel file on a schedule.",
                 why_needed="Finance teams rebuild it by hand every week.", urgency="high",
                 classification="scale_blocker", impact_type="Finance team time",
                 evidence_signal_ids=[s1["signal_id"]], claude_summary="Asked for by Zippy Rides.")
    assert created["created"] is True and created["mentions"] == 1

    # Second account: log_signal already points at the existing request ...
    s2 = log_request_signal(client, "Kestrel", "We export card spends to Excel by hand every week before "
                            "month-end close.", "Weekly Excel export of card spends")
    assert created["request_id"] in [r["id"] for r in s2["similar_requests"]]
    # ... and find_requests finds it, so Claude adds evidence by id.
    match = ok(client, "find_requests", query="Excel export")["requests"][0]
    assert match["id"] == created["request_id"]
    second = ok(client, "upsert_feature_request", request_id=match["id"], evidence_signal_ids=[s2["signal_id"]])
    assert second["created"] is False and second["mentions"] == 2

    # Third account: if Claude tries to create it again, the server holds it
    # back and points at the existing request; Claude then adds evidence by id.
    s3 = log_request_signal(client, "Lumen", "Is a scheduled Excel export of expense reports on your roadmap?",
                            "Scheduled Excel export")
    held = ok(client, "upsert_feature_request", title="Scheduled Excel export",
              evidence_signal_ids=[s3["signal_id"]])
    assert held["created"] is False and held["possible_duplicates"][0]["id"] == created["request_id"]
    third = ok(client, "upsert_feature_request", request_id=held["possible_duplicates"][0]["id"],
               evidence_signal_ids=[s3["signal_id"]])
    assert third["request_id"] == created["request_id"]
    assert (third["mentions"], third["accounts"]) == (3, 3)

    session = db.new_session()
    try:
        excel = session.scalars(select(FeatureRequest).where(
            FeatureRequest.workspace_id == workspaces["ws1"], FeatureRequest.title.ilike("%excel%"))).all()
        assert len(excel) == 1
        # Claude never sets status or portal fields.
        assert (excel[0].status, excel[0].portal_visible, excel[0].portal_note) == ("new", False, None)
        # The request dates from its earliest source.
        assert excel[0].first_mentioned_at.date().isoformat() == "2026-12-11"
    finally:
        session.close()
    assert ("claude", "upsert_feature_request") in activity_actions(workspaces["ws1"], "feature_request")


def test_upsert_request_rejects_bad_choices(client, workspaces):
    good, err = call(client, "upsert_feature_request", title="Anything", urgency="urgent")
    assert not good  # rejected by the input schema or the service


# ---- People and tasks ------------------------------------------------------


def test_add_person_fact_reuses_person(client, workspaces):
    kestrel = account_id(client, "Kestrel")
    first = ok(client, "add_person_fact", account_id=kestrel, person_name="Dr. Anil Rao",
               fact="Budget approver", detail="The CFO signs off anything above ten lakh.", tag="V")
    second = ok(client, "add_person_fact", account_id=kestrel, person_name="Daniel Ortiz",
                person_title="CFO", deal_role="pays", fact="Signs large purchases", tag="A")
    again = ok(client, "add_person_fact", account_id=kestrel, person_name="dr. anil rao",
               fact="Prefers calls", tag="C")
    assert again["person_id"] == first["person_id"] != second["person_id"]
    assert ("claude", "add_person_fact") in activity_actions(workspaces["ws1"], "person_fact")


def test_create_task_lands_in_board(client, workspaces):
    lumen = account_id(client, "Lumen")
    risk = ok(client, "get_board", account_id=lumen)["risks"][0]
    task = ok(client, "create_task", account_id=lumen, title="Call Lumen about the free-plan offer",
              signal_id=risk["id"], due_date="2026-12-18")
    assert task["app_url"].endswith("/app/tasks")
    tasks = ok(client, "get_board", account_id=lumen)["tasks"]
    assert any(t["id"] == task["task_id"] and t["due_date"] == "2026-12-18" for t in tasks)
    assert ("claude", "create_task") in activity_actions(workspaces["ws1"], "task")


# ---- Workspace isolation ---------------------------------------------------


def test_workspace_two_sees_only_its_own_data(client, workspaces):
    data = ok(client, "whoami", key=KEY2)
    assert data["workspace"] == "Second Co" and data["accounts"] == 1
    names = [a["name"] for a in ok(client, "list_accounts", key=KEY2)["accounts"]]
    assert names == ["Other Customer Ltd"]
    assert ok(client, "find_requests", key=KEY2, query="GL codes")["requests"] == []
    assert ok(client, "get_board", key=KEY2)["top_requests"] == []


def test_workspace_two_cannot_write_into_workspace_one(client, workspaces):
    zippy = account_id(client, "Zippy")  # a workspace-1 id
    good, err = call(client, "log_source", key=KEY2, account_id=zippy, kind="call", title="Sneaky", body="x")
    assert not good and "No account" in err
    gl = ok(client, "find_requests", query="GL codes")["requests"][0]["id"]
    good, err = call(client, "upsert_feature_request", key=KEY2, request_id=gl, evidence_signal_ids=[])
    assert not good and "No feature request" in err
    good, err = call(client, "get_board", key=KEY2, account_id=zippy)
    assert not good
    good, err = call(client, "create_task", key=KEY2, account_id=zippy, title="Sneaky task")
    assert not good


def test_categories_are_isolated_per_workspace(client, workspaces):
    # Workspace 2 has the defaults, not Northwind Spend's "contract".
    names = {c["name"] for c in ok(client, "whoami", key=KEY2)["categories"]}
    assert names == {"expansion", "upsell", "renewal", "integration", "competitor", "adoption", "other"}
    acc = workspaces["ws2_account"]
    src = new_source(client, acc, key=KEY2)
    good, err = call(client, "log_signal", key=KEY2, account_id=acc, source_id=src, type="opportunity",
                     title="Annual plan", quote="We want an annual plan.", category="contract")
    assert not good and "not an active opportunity category" in err
    # A suggestion in workspace 2 does not appear in workspace 1.
    ok(client, "log_signal", key=KEY2, account_id=acc, source_id=src, type="opportunity",
       title="Annual plan", quote="We want an annual plan.", suggested_category="contract")
    session = db.new_session()
    try:
        ws1_contract = session.scalar(select(SignalCategory).where(
            SignalCategory.workspace_id == workspaces["ws1"], SignalCategory.name == "contract"))
        ws2_contract = session.scalar(select(SignalCategory).where(
            SignalCategory.workspace_id == workspaces["ws2"], SignalCategory.name == "contract"))
        assert ws1_contract.status == "active" and ws2_contract.status == "suggested"
        assert ws1_contract.id != ws2_contract.id
    finally:
        session.close()


def test_every_claude_write_is_in_activity(client, workspaces):
    actions = {action for actor, action in activity_actions(workspaces["ws1"]) if actor == "claude"}
    for tool in ("upsert_account", "log_source", "log_signal", "upsert_feature_request",
                 "add_person_fact", "create_task"):
        assert tool in actions


def test_find_requests_lists_open_requests_when_no_title_matches(client, workspaces):
    """Differently worded titles share no words; Claude then gets the open
    requests to compare by meaning instead of an empty list."""
    data = ok(client, "find_requests", query="Tally accounting sync")
    assert data["requests"] == []
    titles = [r["title"] for r in data["open_requests"]]
    assert "Auto-map GL codes on card spends" in titles
    assert all("app_url" in r for r in data["open_requests"])
    # A close title match does not add the extra list.
    assert "open_requests" not in ok(client, "find_requests", query="GL codes for card spends")
