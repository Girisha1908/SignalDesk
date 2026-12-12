"""Feature 3: server-side de-duplication with pg_trgm. A new request whose
title is close to an open request is held back unless confirm_new is set."""

import json

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import auth, db
from app.main import app
from app.models import FeatureRequest, User, Workspace
from app.services import categories as category_service
from app.services import requests as request_service
from app.services import signals as signal_service
from app.services.accounts import upsert_account

KEY = "sd_feature3_dedup_key_cccc"
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
           "MCP-Protocol-Version": "2025-06-18"}
ADMIN = ("admin@dedup.demo", "dedup-pass-123")


@pytest.fixture(scope="module")
def ws(database):
    """A workspace with exactly two open requests: Excel export and GL codes."""
    session = db.new_session()
    try:
        session.query(Workspace).filter(Workspace.slug == "dedup-test").delete()
        session.query(User).filter(User.email == ADMIN[0]).delete()
        w = Workspace(name="Dedup Co", slug="dedup-test", api_key_hash=auth.hash_api_key(KEY), api_key_last4="cccc")
        session.add(w)
        session.flush()
        category_service.create_defaults(session, w.id, actor="seed")
        acc, _ = upsert_account(session, w.id, "seed", "Acme Demo", "acme.demo")
        acc.arr = 20_00_000
        session.add(User(workspace_id=w.id, email=ADMIN[0], name="Dedup Admin",
                         password_hash=auth.hash_password(ADMIN[1]), role="admin"))
        for title in ("Scheduled Excel export of expense reports", "Auto-map GL codes on card spends"):
            new_request(session, w.id, acc.id, title)
        session.commit()
        yield {"ws": w.id, "account": acc.id}
    finally:
        session.close()


def new_request(session, ws_id, account_id, title, **kwargs):
    src = signal_service.log_source(session, ws_id, "claude", account_id, "email", f"Email: {title}",
                                    body=f"Customer wrote: {title}.")
    sig = signal_service.log_signal(session, ws_id, "claude", account_id, src.id, "request", title, title)
    return request_service.upsert_feature_request(session, ws_id, "claude", title=title,
                                                  evidence_signal_ids=[sig.id], **kwargs)


def attempt(ws, title, **kwargs):
    session = db.new_session()
    try:
        out = new_request(session, ws["ws"], ws["account"], title, **kwargs)
        session.commit()
        return out
    finally:
        session.close()


def call(client, tool, **arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    result = client.post(f"/mcp/k/{KEY}", json=body, headers=HEADERS).json()["result"]
    return json.loads(result["content"][0]["text"])


def titles(ws):
    session = db.new_session()
    try:
        return set(session.scalars(select(FeatureRequest.title).where(FeatureRequest.workspace_id == ws["ws"])))
    finally:
        session.close()


def test_similar_title_is_held_back(ws):
    out = attempt(ws, "Weekly Excel export")
    assert out["created"] is False and out["request"] is None
    dup = out["possible_duplicates"][0]
    assert dup["title"] == "Scheduled Excel export of expense reports"
    assert dup["similarity"] >= request_service.DUPLICATE_SCORE
    assert (dup["accounts"], dup["arr"]) == (1, 20_00_000)
    assert "confirm_new=true" in out["message"]
    assert "Weekly Excel export" not in titles(ws)


def test_different_title_is_created(ws):
    out = attempt(ws, "Slack alerts for declined cards")
    assert out["created"] is True and out["possible_duplicates"] == []
    assert "Slack alerts for declined cards" in titles(ws)


def test_confirm_new_creates_it_anyway(ws):
    out = attempt(ws, "Weekly Excel export", confirm_new=True)
    assert out["created"] is True and out["request"].title == "Weekly Excel export"


def test_shipped_requests_do_not_block(ws):
    session = db.new_session()
    try:
        gl = session.scalar(select(FeatureRequest).where(FeatureRequest.workspace_id == ws["ws"],
                                                         FeatureRequest.title == "Auto-map GL codes on card spends"))
        request_service.update_request(session, ws["ws"], "1", gl.id, status="shipped")
        session.commit()
    finally:
        session.close()
    assert attempt(ws, "Auto-map GL codes for card spends")["created"] is True


def test_mcp_returns_possible_duplicates(client, ws):
    data = call(client, "upsert_feature_request", title="Excel export of expense reports every week")
    assert data["created"] is False
    assert data["message"] == ("Add evidence to one of these with request_id, or call again with "
                               "confirm_new=true if it's truly different.")
    assert {d["title"] for d in data["possible_duplicates"]} >= {"Scheduled Excel export of expense reports"}
    assert all("app_url" in d and "arr" in d for d in data["possible_duplicates"])


def test_find_requests_uses_the_same_similarity(client, ws):
    found = call(client, "find_requests", query="Weekly Excel export")["requests"]
    assert found[0]["title"] == "Weekly Excel export"  # exact title scores 1.0
    assert "Scheduled Excel export of expense reports" in [r["title"] for r in found]
    assert all(found[i]["similarity"] >= found[i + 1]["similarity"] for i in range(len(found) - 1))


def test_request_detail_lists_duplicates_and_merges(ws):
    if "Weekly Excel export" not in titles(ws):
        attempt(ws, "Weekly Excel export", confirm_new=True)
    c = TestClient(app, follow_redirects=False)
    c.post("/app/login", data={"email": ADMIN[0], "password": ADMIN[1]})
    session = db.new_session()
    try:
        ids = dict(session.execute(select(FeatureRequest.title, FeatureRequest.id)
                                   .where(FeatureRequest.workspace_id == ws["ws"])).all())
    finally:
        session.close()
    excel, weekly = ids["Scheduled Excel export of expense reports"], ids["Weekly Excel export"]
    html = c.get(f"/app/requests/{excel}").text
    assert "POSSIBLE DUPLICATES" in html and "Weekly Excel export" in html and "Merge into this request" in html
    resp = c.post(f"/app/x/requests/{weekly}/merge", headers={"HX-Request": "true"}, data={"target_id": str(excel)})
    assert resp.status_code == 204
    session = db.new_session()
    try:
        assert session.get(FeatureRequest, weekly).merged_into_id == excel
    finally:
        session.close()
    assert "Evidence (2)" in c.get(f"/app/requests/{excel}").text
