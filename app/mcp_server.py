"""SignalDesk's MCP server: the 20 tools a team's Claude calls.

Built on the official MCP Python SDK v2, where FastMCP is now called
MCPServer (from mcp.server.mcpserver import MCPServer).

How auth works (see McpAuth below):
- A request reaches /mcp with "Authorization: Bearer <workspace key>", or
  reaches /mcp/k/<workspace key>. Unknown keys get 401 before MCP runs.
- For the secret-path form the middleware moves the key into the
  Authorization header, so every tool reads the key the same way.
- Each tool hashes that key and looks up the workspace again; no tool
  trusts anything else to pick the workspace.

Rules enforced here and in app/services/:
- Tools only call services, never the database directly.
- Every write records activity with actor "claude" and the tool name.
- No tool takes status or portal_visible, and none touches users or keys.
- No tool sends email or approves a draft: save_email_drafts only stores
  drafts that a person reviews and sends in the app.
"""

from collections.abc import Callable
from typing import Literal

from anyio import to_thread
from pydantic import BaseModel, Field
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.orm import Session

from app import config, db
from app.models import Account, Signal, SignalCategory, Source, Task, Workspace
from app.services import ServiceError
from app.services import accounts as account_service
from app.services import categories as category_service
from app.services import contacts as contact_service
from app.services import digest as digest_service
from app.services import drafts as draft_service
from app.services import inbox as inbox_service
from app.services import requests as request_service
from app.services import search as search_service
from app.services import signals as signal_service
from app.services import tasks as task_service
from app.services import users as user_service
from app.services import waiting as waiting_service
from app.services import workspace as workspace_service

ACTOR = "claude"

INSTRUCTIONS = """You are logging customer signals into SignalDesk.
1. Call whoami first. Find or create the account with list_accounts / upsert_account. Name the account after the customer company in the source, with its web domain when the source shows one (e.g. from an email address), and its segment (enterprise, mid_market or smb) when the source makes it clear.
2. Call log_source once for each call note, transcript or email, with its full text in body.
3. For each signal, copy the customer's words exactly into quote. Never invent a quote or a number. SignalDesk checks every quote against the source body; if log_signal says the quote was not found, call update_signal_quote with the exact words from the source.
4. Tag V when the source states it, A when you are inferring, C when it needs confirming with the customer.
5. Give every opportunity and risk a category from the active categories whoami lists. Use an existing category whenever reasonable; pass suggested_category only when none fits. A person approves suggested categories in the app.
6. Before creating a feature request, call find_requests. If one matches, add evidence to it instead of creating a new one. Titles can be worded differently: if there is no close title match, read the open_requests it returns and judge by meaning. If upsert_feature_request returns possible_duplicates, add the evidence to one of them with request_id, or call again with confirm_new=true only if it is truly a different request.
7. You cannot publish anything to customers. Tell the user a person must switch requests to visible in the app.
8. End by summarising what you logged, with the app links.
9. When the user says "process my inbox", call get_inbox, then for each item call log_source with its inbox_item_id (the body comes from the item), log the signals as usual, and ignore_inbox_item anything that holds no customer signal.
10. When the user asks "what happened this week?", call get_digest.
11. When the user asks who is waiting on us for an update, call list_waiting. You cannot email customers; point the user to the app_url, where a person sends the update.
12. When the user asks which accounts mentioned something (for example "Which enterprise accounts mentioned API latency or stalled onboarding in the last 30 days?"), call search_signals with the key words and close synonyms as terms, plus segment and since_days. If it finds little, call it again without terms and judge by meaning. Answer with each account's exact quotes, the date and the timestamp when there is one, and the app links. Never invent a quote.
13. When a source names a person at the customer, call add_contact with their name, and with contact_email only if the source shows their address (an email's From line, a signature, an attendee list). Never guess or invent an address: a contact saved without one waits for a person to add it. Adding a contact sends nothing.
14. Set ARR only with set_account_arr, and only when the source states an amount ("our contract is ₹24 lakh a year"). Never estimate revenue. Leave it unset otherwise; a person adds it in the app.
15. When asked to draft update emails, call get_request_contacts, write one short plain email per contact that refers to what they asked in their own words, then call save_email_drafts. Never claim the email was sent; tell the user to review and send it in SignalDesk."""

mcp = MCPServer("SignalDesk", instructions=INSTRUCTIONS)


# ---- Helpers --------------------------------------------------------------


def app_url(path: str) -> str:
    return f"{config.BASE_URL}{path}"


def bearer_key(headers) -> str | None:
    """The key from an 'Authorization: Bearer <key>' header, if any."""
    value = (headers or {}).get("authorization", "")
    scheme, _, key = value.partition(" ")
    return key.strip() if scheme.lower() == "bearer" and key.strip() else None


def run_tool(ctx: Context, work: Callable[[Session, int], dict]) -> dict:
    """Open a session, find the caller's workspace from its key, run `work`,
    commit. Service errors go back to Claude as tool errors it can fix."""
    session = db.new_session()
    try:
        ws = workspace_service.by_api_key(session, bearer_key(ctx.headers))
        if ws is None:
            raise ToolError("Unauthorized: unknown workspace key.")
        result = work(session, ws.id)
        session.commit()
        return result
    except ServiceError as exc:
        session.rollback()
        raise ToolError(str(exc)) from exc
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def signal_json(sig: Signal, session: Session) -> dict:
    cat = session.get(SignalCategory, sig.category_id) if sig.category_id else None
    return {"id": sig.id, "type": sig.type, "title": sig.title, "account_id": sig.account_id,
            "priority": sig.priority, "tag": sig.tag, "category": cat.name if cat else None,
            "quote_status": sig.quote_status,
            "app_url": app_url(f"/app/signals#signal-{sig.id}")}


def task_json(task: Task) -> dict:
    return {"id": task.id, "title": task.title, "account_id": task.account_id,
            "due_date": task.due_date.isoformat() if task.due_date else None,
            "app_url": app_url("/app/tasks")}


def account_json(acc: Account) -> dict:
    return {"id": acc.id, "name": acc.name, "domain": acc.domain, "segment": acc.segment, "arr": acc.arr,
            "app_url": app_url(f"/app/accounts/{acc.id}")}


# ---- Tools ----------------------------------------------------------------


@mcp.tool()
def whoami(ctx: Context) -> dict:
    """Call this first. Returns the workspace, open counts, the active signal
    categories, and the logging rules."""
    def work(session: Session, ws_id: int) -> dict:
        ws = session.get(Workspace, ws_id)
        cats = category_service.list_categories(session, ws_id, "active")
        return {
            "workspace": ws.name,
            "currency": ws.currency,
            "accounts": workspace_service.account_count(session, ws_id),
            **workspace_service.open_counts(session, ws_id),
            "unprocessed_inbox_items": inbox_service.unprocessed_count(session, ws_id),
            "categories": [{"name": c.name, "applies_to": c.applies_to} for c in cats],
            "rules": INSTRUCTIONS,
            "app_url": app_url("/app"),
        }
    return run_tool(ctx, work)


@mcp.tool()
def list_accounts(ctx: Context, query: str | None = None) -> dict:
    """List accounts, optionally filtered by name or domain. Match before creating."""
    def work(session: Session, ws_id: int) -> dict:
        return {"accounts": [account_json(a) for a in account_service.list_accounts(session, ws_id, query)]}
    return run_tool(ctx, work)


@mcp.tool()
def upsert_account(ctx: Context, name: str, domain: str | None = None, segment: str | None = None) -> dict:
    """Return the account id for this company, creating it only if no account
    has the same name or domain."""
    def work(session: Session, ws_id: int) -> dict:
        acc, created = account_service.upsert_account(session, ws_id, ACTOR, name, domain, segment,
                                                      action="upsert_account")
        return {**account_json(acc), "created": created}
    return run_tool(ctx, work)


@mcp.tool()
def set_account_arr(ctx: Context, account_id: int, arr: int) -> dict:
    """Set an account's annual recurring revenue, in the workspace currency
    (see whoami), as a whole number. Only when a source states the amount
    (e.g. "our contract is ₹24 lakh a year"). Never estimate revenue."""
    def work(session: Session, ws_id: int) -> dict:
        acc = account_service.set_arr(session, ws_id, ACTOR, account_id, arr, action="set_account_arr")
        return account_json(acc)
    return run_tool(ctx, work)


@mcp.tool()
def log_source(ctx: Context, account_id: int, kind: Literal["call", "transcript", "email", "chat", "other"],
               title: str, body: str | None = None, occurred_at: str | None = None, url: str | None = None,
               inbox_item_id: int | None = None) -> dict:
    """Record one call note, transcript or email. Call once per source.
    body is the full source text (max 200 KB); quotes are checked against it.
    With inbox_item_id (from get_inbox) the body defaults to the item's text and
    the item is marked processed. occurred_at is an ISO date such as 2026-12-11."""
    def work(session: Session, ws_id: int) -> dict:
        src: Source = signal_service.log_source(session, ws_id, ACTOR, account_id, kind, title, body,
                                                occurred_at, url, inbox_item_id, action="log_source")
        return {"source_id": src.id, "title": src.title, "inbox_item_id": inbox_item_id,
                "app_url": app_url(f"/app/sources/{src.id}")}
    return run_tool(ctx, work)


@mcp.tool()
def get_inbox(ctx: Context, limit: int = 10) -> dict:
    """Unprocessed inbox items (oldest first): id, kind, title, account if known,
    and body. Process each with log_source(inbox_item_id=...), or ignore it."""
    def work(session: Session, ws_id: int) -> dict:
        items = inbox_service.list_items(session, ws_id, ("unprocessed",), limit=max(1, min(limit, 50)))
        names = {a.id: a.name for a in account_service.list_accounts(session, ws_id)}
        return {"items": [{"id": i.id, "kind": i.kind, "title": i.title,
                           "account": {"id": i.account_id, "name": names.get(i.account_id)} if i.account_id else None,
                           "received_at": i.received_at.isoformat(), "body": i.body} for i in items],
                "remaining": inbox_service.unprocessed_count(session, ws_id),
                "app_url": app_url("/app/inbox")}
    return run_tool(ctx, work)


@mcp.tool()
def ignore_inbox_item(ctx: Context, inbox_item_id: int, reason: str) -> dict:
    """Mark an inbox item as ignored (e.g. no customer signal in it), with a short reason."""
    def work(session: Session, ws_id: int) -> dict:
        item = inbox_service.ignore(session, ws_id, ACTOR, inbox_item_id, reason, action="ignore_inbox_item")
        return {"inbox_item_id": item.id, "status": item.status, "app_url": app_url("/app/inbox")}
    return run_tool(ctx, work)


@mcp.tool()
def log_signal(ctx: Context, account_id: int, source_id: int,
               type: Literal["request", "opportunity", "risk"], title: str, quote: str,
               summary: str | None = None, priority: Literal["high", "medium", "low"] = "medium",
               tag: Literal["V", "A", "C"] = "V", category: str | None = None,
               suggested_category: str | None = None) -> dict:
    """Log one signal with the customer's exact words in quote. Refuses an empty
    quote or a missing source. Opportunities and risks need an active category
    from whoami; pass suggested_category only if none fits. For type request,
    the result lists up to 5 similar existing requests."""
    def work(session: Session, ws_id: int) -> dict:
        sig = signal_service.log_signal(session, ws_id, ACTOR, account_id, source_id, type, title, quote,
                                        summary, priority, tag, category, suggested_category,
                                        action="log_signal")
        result = signal_json(sig, session)
        result["signal_id"] = sig.id
        result.update(quote_result(sig))
        if sig.category_id:
            cat = session.get(SignalCategory, sig.category_id)
            result["category_status"] = cat.status
        if type == "request":
            result["similar_requests"] = request_service.find_requests(session, ws_id, title, limit=5)
            if not result["similar_requests"]:
                result["open_requests"] = open_requests_json(session, ws_id)
        return result
    return run_tool(ctx, work)


def open_requests_json(session: Session, ws_id: int) -> list[dict]:
    """Open requests (most accounts first), so Claude can match by meaning
    when no title is close. The app does no semantic matching itself."""
    rows = workspace_service.top_requests(session, ws_id, limit=OPEN_REQUESTS_LIMIT)
    for r in rows:
        r["app_url"] = app_url(f"/app/requests/{r['id']}")
    return rows


OPEN_REQUESTS_LIMIT = 25


QUOTE_NOT_FOUND = ("Quote not found in source. Copy the customer's exact words from the source "
                   "and update the signal.")


def quote_result(sig: Signal) -> dict:
    """quote_status and score, plus what to do when the quote is not in the source."""
    out = {"quote_status": sig.quote_status, "quote_score": sig.quote_score}
    if sig.quote_status == "not_found":
        out["quote_message"] = QUOTE_NOT_FOUND + f" Use update_signal_quote with signal_id {sig.id}."
    return out


@mcp.tool()
def update_signal_quote(ctx: Context, signal_id: int, quote: str) -> dict:
    """Replace a signal's quote with the customer's exact words from the source,
    and check it against the source again."""
    def work(session: Session, ws_id: int) -> dict:
        sig = signal_service.update_signal_quote(session, ws_id, ACTOR, signal_id, quote,
                                                 action="update_signal_quote")
        return {"signal_id": sig.id, **quote_result(sig), "app_url": signal_json(sig, session)["app_url"]}
    return run_tool(ctx, work)


@mcp.tool()
def find_requests(ctx: Context, query: str) -> dict:
    """Find existing feature requests that look like this one. Call before
    creating a request so evidence goes to the existing one. If no title is
    close, open_requests lists the open requests to compare by meaning."""
    def work(session: Session, ws_id: int) -> dict:
        matches = request_service.find_requests(session, ws_id, query)
        for m in matches:
            m["app_url"] = app_url(f"/app/requests/{m['id']}")
        result = {"requests": matches}
        if not matches:
            result["open_requests"] = open_requests_json(session, ws_id)
        return result
    return run_tool(ctx, work)


@mcp.tool()
def upsert_feature_request(ctx: Context, request_id: int | None = None, title: str | None = None,
                           description: str | None = None, why_needed: str | None = None,
                           urgency: Literal["high", "medium", "low"] | None = None,
                           classification: Literal["blocker", "scale_blocker", "nice_to_have"] | None = None,
                           impact_type: str | None = None, evidence_signal_ids: list[int] | None = None,
                           claude_summary: str | None = None, confirm_new: bool = False) -> dict:
    """Add evidence signals to a request (pass request_id), or create one (pass
    title and details). If an open request has a similar title, nothing is
    created and possible_duplicates are returned: add the evidence to one with
    request_id, or call again with confirm_new=true if it is truly different.
    Never changes status or what customers see."""
    def work(session: Session, ws_id: int) -> dict:
        out = request_service.upsert_feature_request(
            session, ws_id, ACTOR, request_id, title, description, why_needed, urgency, classification,
            impact_type, evidence_signal_ids, claude_summary, confirm_new, action="upsert_feature_request")
        if out["possible_duplicates"]:
            dups = out["possible_duplicates"]
            for d in dups:
                d["app_url"] = app_url(f"/app/requests/{d['id']}")
            return {"created": False, "possible_duplicates": dups, "message": out["message"]}
        req = out["request"]
        return {"request_id": req.id, "title": req.title, "created": out["created"],
                "added_signal_ids": out["added_signal_ids"],
                "mentions": out["mentions"], "accounts": out["accounts"], "arr": out["arr"],
                "arr_not_set": out["arr_not_set"],
                "app_url": app_url(f"/app/requests/{req.id}")}
    return run_tool(ctx, work)


@mcp.tool()
def add_person_fact(ctx: Context, account_id: int, person_name: str, fact: str,
                    person_title: str | None = None,
                    deal_role: Literal["decides", "pays", "uses", "blocks", "unknown"] | None = None,
                    detail: str | None = None, tag: Literal["V", "A", "C"] = "V",
                    source_id: int | None = None) -> dict:
    """Add a fact about a stakeholder (created if new). Tag A for inference,
    C for things to confirm with the customer."""
    def work(session: Session, ws_id: int) -> dict:
        person, row = account_service.add_person_fact(
            session, ws_id, ACTOR, account_id, person_name, fact, person_title, deal_role, detail, tag,
            source_id, action="add_person_fact")
        return {"person_id": person.id, "fact_id": row.id,
                "app_url": app_url(f"/app/accounts/{account_id}#people")}
    return run_tool(ctx, work)


@mcp.tool()
def add_contact(ctx: Context, account_id: int, name: str, contact_email: str | None = None) -> dict:
    """Save a person at a customer account who can get "planned" / "shipped"
    emails. Pass contact_email only when the source shows their address (e.g.
    an email's From line); never guess one. Without it the contact is saved
    with no email, and a person adds it in the app. Returns the existing
    contact for the same address (or the same name with no email yet).
    Sends nothing: a person confirms every customer email in the app."""
    def work(session: Session, ws_id: int) -> dict:
        contact, created = contact_service.add_contact(session, ws_id, ACTOR, account_id, name, contact_email,
                                                       action="add_contact")
        return {"contact_id": contact.id, "name": contact.name, "contact_email": contact.email,
                "notify": contact.notify, "created": created,
                "app_url": app_url(f"/app/accounts/{account_id}#contacts")}
    return run_tool(ctx, work)

@mcp.tool()
def get_request_contacts(ctx: Context, request_id: int) -> dict:
    """Read-only. Everything needed to write personal "planned" / "shipped"
    emails for a request: its title, status and customer note, and each
    linked contact (name, contact_email, account) with the exact quotes
    their account gave, the source kind and the date. Contacts with
    can_draft=false have no email yet; skip them."""
    def work(session: Session, ws_id: int) -> dict:
        out = draft_service.request_contacts(session, ws_id, request_id)
        out["app_url"] = app_url(f"/app/requests/{out['request_id']}#email")
        return out
    return run_tool(ctx, work)


class EmailDraftIn(BaseModel):
    """One personal email for one contact."""
    contact_id: int = Field(description="A contact_id from get_request_contacts.")
    subject: str = Field(description="One line, at most 120 characters.")
    body: str = Field(description="Plain text, at most 2,000 characters. No HTML. Do not add a signature footer.")


@mcp.tool()
def save_email_drafts(ctx: Context, request_id: int, kind: Literal["planned", "shipped"],
                      drafts: list[EmailDraftIn]) -> dict:
    """Store personal email drafts for a request's contacts (one per
    contact). Each contact must be linked to the request and have an email.
    Replaces that contact's unsent draft of the same kind. This NEVER sends:
    a person reviews, may edit, and sends them in SignalDesk (app_url)."""
    def work(session: Session, ws_id: int) -> dict:
        items = [draft_service.DraftIn(d.contact_id, d.subject, d.body) for d in drafts]
        out = draft_service.save_drafts(session, ws_id, ACTOR, request_id, kind, items)
        req = out["request"]
        note = ("Saved as drafts only. Nothing was sent: a person reviews and sends them in SignalDesk.")
        if req.status != kind:
            note += f" The request is {req.status}; the drafts show once a person sets it to {kind}."
        return {"request_id": req.id, "kind": kind, "saved": out["saved"], "sent": False, "note": note,
                "app_url": app_url(f"/app/requests/{req.id}#email")}
    return run_tool(ctx, work)


@mcp.tool()
def create_task(ctx: Context, account_id: int, title: str, signal_id: int | None = None,
                due_date: str | None = None) -> dict:
    """Create a task in the Action Centre, optionally from a signal (e.g.
    "Create a task to follow up with Zippy Rides"). due_date is an ISO date
    such as 2026-12-18; without one it is due in 3 days. The owner is the
    workspace admin; people can reassign it in the app."""
    def work(session: Session, ws_id: int) -> dict:
        task = task_service.create_task(session, ws_id, ACTOR, account_id, title, signal_id,
                                        due_date or task_service.default_due(),
                                        owner_user_id=user_service.default_owner_id(session, ws_id),
                                        action="create_task")
        return {"task_id": task.id, **task_json(task)}
    return run_tool(ctx, work)


@mcp.tool()
def get_board(ctx: Context, account_id: int | None = None) -> dict:
    """Answers "What should we build next?": open requests ranked by known ARR
    (arr; arr_not_set counts accounts with no revenue yet), then by accounts,
    the same order as the Requests page. Also open opportunities and risks,
    open tasks, and customers waiting on us, for the workspace or one account."""
    def work(session: Session, ws_id: int) -> dict:
        if account_id is not None:
            account_service.get_account(session, ws_id, account_id)
        b = workspace_service.board(session, ws_id, account_id)
        for r in b["top_requests"]:
            r["app_url"] = app_url(f"/app/requests/{r['id']}")
        return {
            "top_requests": b["top_requests"],
            "opportunities": [signal_json(s, session) for s in b["opportunities"]],
            "risks": [signal_json(s, session) for s in b["risks"]],
            "tasks": [task_json(t) for t in b["tasks"]],
            "waiting": [waiting_json(i) for i in waiting_service.waiting_items(session, ws_id)
                        if account_id is None or i.account_id == account_id],
        }
    return run_tool(ctx, work)



@mcp.tool()
def search_signals(ctx: Context, terms: list[str] | None = None,
                   types: list[Literal["request", "opportunity", "risk"]] | None = None,
                   categories: list[str] | None = None, segment: str | None = None,
                   account_id: int | None = None, since_days: int = 30, limit: int = 50) -> dict:
    """Find what customers said across accounts, with the exact quotes. For
    "Which enterprise accounts mentioned API latency or stalled onboarding in
    the last 30 days?". terms: words that must start a word in the signal
    title, summary, quote or category (any term matches; pass synonyms too,
    e.g. ["latency", "slow", "timeout", "onboarding", "activated"]). No terms
    = every signal in the window. segment: e.g. "enterprise" or "mid_market"
    (see list_accounts; case, dashes and spaces are ignored). since_days counts back from today by the date the customer
    said it. Read only."""
    def work(session: Session, ws_id: int) -> dict:
        hits, more = search_service.search_signals(session, ws_id, terms, types, categories, segment,
                                                   account_id, since_days, limit)
        return {
            "accounts": [{**a, "app_url": app_url(f"/app/accounts/{a['id']}")}
                         for a in search_service.by_account(hits)],
            "signals": [{
                "id": h.signal.id, "type": h.signal.type, "title": h.signal.title,
                "category": h.category, "status": h.signal.status,
                "account": {"id": h.account.id, "name": h.account.name, "segment": h.account.segment},
                "quote": h.signal.quote, "quote_status": h.signal.quote_status,
                "said_on": h.source.occurred_at.date().isoformat(),
                "timestamp": h.signal.quote_timestamp,
                "source": {"id": h.source.id, "kind": h.source.kind, "title": h.source.title},
                "app_url": app_url(f"/app/sources/{h.source.id}?signal={h.signal.id}"),
            } for h in hits],
            "count": len(hits),
            "more": more,
            "since_days": max(1, min(since_days, search_service.MAX_DAYS)),
        }
    return run_tool(ctx, work)

def waiting_json(item) -> dict:
    return {**waiting_service.item_json(item), "app_url": app_url(f"/app/requests/{item.request_id}?email=update")}


@mcp.tool()
def list_waiting(ctx: Context, min_days: int = 30) -> dict:
    """Customers waiting on us: accounts on planned or building requests with no
    customer email or status change for at least min_days. Each item has the
    account, request, days, the account's ARR and app_url (where a person can
    send an update). Read only."""
    def work(session: Session, ws_id: int) -> dict:
        if min_days < 0:
            raise ServiceError("min_days must be 0 or more.")
        items = waiting_service.waiting_items(session, ws_id, min_days)
        return {"min_days": min_days, "count": len(items), "arr": waiting_service.waiting_arr(items),
                "waiting": [waiting_json(i) for i in items]}
    return run_tool(ctx, work)


@mcp.tool()
def get_digest(ctx: Context) -> dict:
    """This week's digest (the last 7 days): new requests with ARR, new risks and
    ARR at risk, the top 3 open requests by ARR, and customers waiting on us.
    Includes the same plain text the team gets by email. Read only."""
    def work(session: Session, ws_id: int) -> dict:
        return digest_service.digest_json(digest_service.build(session, ws_id))
    return run_tool(ctx, work)


# ---- HTTP app and auth ----------------------------------------------------

# Stateless + JSON responses: no sticky sessions needed on Render or behind a
# tunnel. DNS-rebinding protection is a localhost safeguard; this server is
# public and every request must carry a workspace key, so it is turned off
# (the SDK would otherwise reject the tunnel / Render Host header).
mcp_http_app = mcp.streamable_http_app(
    streamable_http_path="/",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def key_is_valid(key: str) -> bool:
    session = db.new_session()
    try:
        return workspace_service.by_api_key(session, key) is not None
    finally:
        session.close()


async def send_401(send) -> None:
    body = b'{"error":"unauthorized","detail":"Unknown or missing SignalDesk workspace key."}'
    await send({"type": "http.response.start", "status": 401,
                "headers": [(b"content-type", b"application/json"),
                            (b"www-authenticate", b'Bearer realm="signaldesk"'),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


def key_from_scope(scope) -> tuple[str | None, bool]:
    """(key, from_path) for /mcp (bearer header) or /mcp/k/<key> (secret path)."""
    path = scope["path"].rstrip("/")
    if path.startswith("/mcp/k/"):
        key = path[len("/mcp/k/"):]
        return (key if key and "/" not in key else None), True
    headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
    return bearer_key(headers), False


class McpAuth:
    """ASGI wrapper for every /mcp request: check the key, then hand the
    request to the MCP app at its root path with the key as a bearer header."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        key, _ = key_from_scope(scope)
        if not key or not await to_thread.run_sync(key_is_valid, key):
            await send_401(send)
            return
        headers = [(k, v) for k, v in scope.get("headers", []) if k.lower() != b"authorization"]
        headers.append((b"authorization", f"Bearer {key}".encode("latin-1")))
        inner = dict(scope, path="/", raw_path=b"/", headers=headers)
        await self.app(inner, receive, send)


mcp_asgi = McpAuth(mcp_http_app)
