"""Feature 8: the "Try it in Claude" panel on Overview and the sample download."""

import io
import os
import zipfile

import pytest
from starlette.testclient import TestClient

from app import db
from app.main import app
from scripts import seed as seed_script

ADMIN = ("admin@northwind.demo", "admin-pass-123")
MEMBER = ("liam@northwind.demo", "admin-pass-123")
HX = {"HX-Request": "true"}
PANEL = 'id="try-claude"'
PROMPTS = (
    "Paste samples/call_note.txt and say: Log the signals from this in SignalDesk.",
    "Process my SignalDesk inbox.",
    "Which enterprise accounts mentioned API latency or stalled onboarding in the last 30 days? Show the quotes.",
    "Which customers are waiting on us for an update?",
)


@pytest.fixture(scope="module")
def ws(database):
    session = db.new_session()
    try:
        result = seed_script.seed(session, api_key="sd_feature8_try_key_jjjj", admin_password=ADMIN[1],
                                  customer_password="cust-pass-123")
        session.commit()
        return result.workspace_id
    finally:
        session.close()


def browser(creds):
    c = TestClient(app, follow_redirects=False)
    assert c.post("/app/login", data={"email": creds[0], "password": creds[1]}).status_code == 303
    return c


def test_admin_sees_four_prompts_with_copy_buttons(ws):
    html = browser(ADMIN).get("/app").text
    assert "Try it in Claude" in html and "Download sample files" in html and 'href="/samples.zip"' in html
    for n, prompt in enumerate(PROMPTS, 1):
        assert prompt in html and f"try-prompt-{n}" in html
    assert html.count("content_copy") >= 4


def test_member_does_not_see_the_panel(ws):
    assert PANEL not in browser(MEMBER).get("/app").text
    assert browser(MEMBER).post("/app/x/try-claude/dismiss", headers=HX).status_code == 403


def test_samples_zip_holds_the_three_files(ws):
    resp = TestClient(app).get("/samples.zip")
    assert resp.status_code == 200 and resp.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(resp.content)).namelist()
    assert sorted(names) == ["call_note.txt", "email.txt", "transcript.txt"]


def test_dismiss_hides_it_until_reset(ws):
    admin = browser(ADMIN)
    resp = admin.post("/app/x/try-claude/dismiss", headers=HX)
    assert resp.status_code == 200 and PANEL not in resp.text
    assert PANEL not in admin.get("/app").text
    assert PANEL not in browser(ADMIN).get("/app").text  # stays hidden on a new login
    # Reset demo data rebuilds the workspace from DEMO_* env, so the panel comes back.
    if not os.environ.get("DEMO_ADMIN_PASSWORD"):
        pytest.skip("DEMO_ADMIN_PASSWORD is not set, so the reset picks a random password.")
    assert admin.post("/app/x/reset-demo", headers=HX).status_code == 204
    assert PANEL in browser((ADMIN[0], os.environ["DEMO_ADMIN_PASSWORD"])).get("/app").text
