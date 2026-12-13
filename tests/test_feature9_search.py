"""Feature 9: search_signals. "Which enterprise accounts mentioned API latency
or stalled onboarding in the last 30 days?" answered with exact quotes, dates
and in-call timestamps. Plain SQL, no AI."""

import json
from datetime import datetime, timezone

import pytest

from app import auth, db
from app.models import Signal, Workspace
from app.services import categories as category_service
from app.services import quotes, search
from app.services import signals as signal_service
from app.services.accounts import upsert_account
from scripts import seed as seed_script

KEY = "sd_feature9_search_key_hhhh"
OTHER_KEY = "sd_feature9_other_ws_key_iiii"
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}
# Saturday 12 Dec 2026: the seed's sources run from 14 Nov to 10 Dec.
NOW = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)

LATENCY_TRANSCRIPT = """Transcript: Kestrel Health API review
[00:00:05] Maya: Thanks for the time.
[00:02:31] Anil: The card API latency is hurting us, our hospital system sync times out at month-end.
[00:03:10] Maya: Noted."""


@pytest.fixture(scope="module")
def ws(database):
    """The demo seed plus a second workspace that also talks about latency."""
    session = db.new_session()
    try:
        session.query(Workspace).filter(Workspace.slug == "search-other").delete()
        result = seed_script.seed(session, api_key=KEY, admin_password="pw", customer_password="pw")
        other = Workspace(name="Other Co", slug="search-other", api_key_hash=auth.hash_api_key(OTHER_KEY),
                          api_key_last4=OTHER_KEY[-4:])
        session.add(other)
        session.flush()
        category_service.create_defaults(session, other.id, actor="seed")
        acc, _ = upsert_account(session, other.id, "seed", "Other Customer", "othercust.demo", "Enterprise")
        src = signal_service.log_source(session, other.id, "claude", acc.id, "email", "Email",
                                        body="API latency is terrible.")
        signal_service.log_signal(session, other.id, "claude", acc.id, src.id, "risk", "Latency",
                                  "API latency is terrible.", category="adoption")
        session.commit()
        return result.workspace_id
    finally:
        session.close()


def ok(client, tool, key=KEY, **arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    resp = client.post("/mcp", json=body, headers={**MCP_HEADERS, "Authorization": f"Bearer {key}"})
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    assert not result.get("isError"), result
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


def run(ws_id, **kwargs):
    session = db.new_session()
    try:
        hits, more = search.search_signals(session, ws_id, now=NOW, **kwargs)
        return [(h.account.name, h.signal.title) for h in hits], more
    finally:
        session.close()


# ---- Timestamps -------------------------------------------------------------


def test_timestamp_is_the_line_time_before_the_quote():
    q = "our hospital system sync times out at month-end"
    assert quotes.quote_timestamp("transcript", LATENCY_TRANSCRIPT,
                                  quotes.check(q, LATENCY_TRANSCRIPT)) == "00:02:31"
    vtt = "WEBVTT\n\n00:01:05.000 --> 00:01:09.000\nWe need faster exports."
    assert quotes.quote_timestamp("transcript", vtt, quotes.check("We need faster exports.", vtt)) == "00:01:05"


def test_no_timestamp_for_emails_or_quotes_not_found():
    assert quotes.quote_timestamp("email", LATENCY_TRANSCRIPT,
                                  quotes.check("Thanks for the time.", LATENCY_TRANSCRIPT)) is None
    assert quotes.quote_timestamp("transcript", LATENCY_TRANSCRIPT,
                                  quotes.check("Something nobody said at all here", LATENCY_TRANSCRIPT)) is None


def test_seeded_transcript_quote_has_its_timestamp(ws):
    session = db.new_session()
    try:
        sig = session.query(Signal).filter(Signal.workspace_id == ws,
                                           Signal.title == "Evaluating the audit module").one()
        assert sig.quote_timestamp == "00:00:40"
    finally:
        session.close()


# ---- Service ----------------------------------------------------------------


def test_terms_match_word_starts_in_any_field(ws):
    hits, _ = run(ws, terms=["activat"])  # "activated" in the Tunebox quote
    assert hits == [("Tunebox Audio", "Card adoption stuck at 40% of staff")]
    hits, _ = run(ws, terms=["competitor"])  # the category name
    assert hits == [("Lumen Jewels", "Rival offered a free plan before renewal")]
    assert run(ws, terms=["ctivated"])[0] == []  # not at a word start


def test_segment_window_types_and_categories(ws):
    # The Tunebox adoption risk is mid_market, so an enterprise question leaves it out.
    assert run(ws, terms=["activated"], segment="enterprise")[0] == []
    # 6 Dec is inside 7 days of 12 Dec; 14 Nov (Zippy GL request) is not inside 20.
    assert ("Tunebox Audio", "Card adoption stuck at 40% of staff") in run(ws, since_days=7)[0]
    assert ("Zippy Rides", "Wants GL codes filled in automatically") not in run(ws, since_days=20)[0]
    assert ("Zippy Rides", "Wants GL codes filled in automatically") in run(ws, since_days=30)[0]
    risks = {t for _, t in run(ws, types=["risk"])[0]}
    assert risks == {"Card adoption stuck at 40% of staff", "Rival offered a free plan before renewal"}
    assert {a for a, _ in run(ws, category_names=["Expansion"])[0]} == {"Zippy Rides"}


def test_limit_reports_more_and_bad_inputs_are_refused(ws):
    hits, more = run(ws, limit=2)
    assert len(hits) == 2 and more
    session = db.new_session()
    try:
        with pytest.raises(signal_service.ServiceError):
            search.search_signals(session, ws, category_names=["no-such-category"])
        with pytest.raises(signal_service.ServiceError):
            search.search_signals(session, ws, types=["praise"])
    finally:
        session.close()


def test_other_workspaces_never_show(ws):
    hits, _ = run(ws, terms=["latency"])
    assert all(a != "Other Customer" for a, _ in hits)


# ---- MCP --------------------------------------------------------------------


def test_mcp_answers_the_enterprise_question_with_quotes_and_timestamps(client, ws):
    kestrel = ok(client, "list_accounts", query="Kestrel")["accounts"][0]
    assert kestrel["segment"] == "enterprise"
    src = ok(client, "log_source", account_id=kestrel["id"], kind="transcript",
             title="Kestrel Health API review", body=LATENCY_TRANSCRIPT)["source_id"]
    quote = "The card API latency is hurting us, our hospital system sync times out at month-end."
    logged = ok(client, "log_signal", account_id=kestrel["id"], source_id=src, type="risk",
                title="Card API latency at month-end", quote=quote, category="adoption")
    assert logged["quote_status"] == "verified"

    out = ok(client, "search_signals", terms=["latency", "onboarding"], segment="Enterprise", since_days=30)
    assert [a["name"] for a in out["accounts"]] == ["Kestrel Health"]
    assert out["accounts"][0]["arr"] == 24_00_000
    hit = out["signals"][0]
    assert hit["quote"] == quote and hit["quote_status"] == "verified"
    assert hit["timestamp"] == "00:02:31" and hit["said_on"] and hit["source"]["title"] == "Kestrel Health API review"
    assert hit["app_url"].endswith(f"/app/sources/{src}?signal={hit['id']}")


def test_upsert_account_fills_a_missing_segment_only(client, ws):
    created = ok(client, "upsert_account", name="Segmentless Ltd", domain="segless.demo")
    assert created["segment"] is None
    filled = ok(client, "upsert_account", name="Segmentless Ltd", segment="Enterprise")
    assert filled["segment"] == "Enterprise" and not filled["created"]
    kept = ok(client, "upsert_account", name="Segmentless Ltd", segment="SMB")
    assert kept["segment"] == "Enterprise"
