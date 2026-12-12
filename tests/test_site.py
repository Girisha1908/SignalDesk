"""The public website at / and the /samples/<name> demo inputs."""

import os
import re

import pytest
from starlette.testclient import TestClient

from app.main import app

SECRETS = ("DEMO_WORKSPACE_KEY", "DEMO_INBOUND_TOKEN", "DEMO_ADMIN_PASSWORD", "DEMO_CUSTOMER_PASSWORD")


def home() -> str:
    resp = TestClient(app).get("/")
    assert resp.status_code == 200
    return resp.text


def test_home_has_its_sections_in_order(database):
    html = home()
    ids = ["hero-title", "problem-title", "counted-title", "flow-title", "how-title",
           "who-title", "start-title", "faq-title"]
    positions = [html.index(f'id="{i}"') for i in ids]
    assert html.count("<section") == len(ids)
    assert positions == sorted(positions)
    assert "Your customers told you what to build." in html
    # The only numbers are the demo's real ones (Excel export: 3 accounts, ₹51L).
    assert "₹51L" in html and "From the Northwind Spend demo workspace" in html
    assert "SignalDesk itself has no AI." in html
    assert '/static/img/request-detail.jpg' in html and 'id="how"' in html and 'id="faq"' in html


def test_get_started_links_to_logins_only(database):
    html = home()
    assert 'href="/app/login"' in html and "Log in to the team app" in html
    assert 'href="/portal/login"' in html and "Log in to your portal" in html
    assert "Setup steps and demo logins are in the submission." in html


@pytest.mark.parametrize("name", SECRETS)
def test_home_never_shows_demo_secrets(database, monkeypatch, name):
    """Real values from .env when set, plus a planted value, must never appear."""
    planted = f"planted-{name.lower()}-value-9f2"
    real = os.environ.get(name)
    monkeypatch.setenv(name, planted)
    html = home()
    assert planted not in html
    if real:
        assert real not in html


def test_home_has_no_connector_details_or_icon_names(database):
    html = home()
    assert "/mcp/k/" not in html and "claude mcp add" not in html and "Bearer" not in html
    text = re.sub(r"<[^>]+>", " ", html)
    for icon in ("arrow_forward", "north_east", "content_copy", "material-symbols"):
        assert icon not in text and icon not in html


def test_screenshot_is_served(database):
    resp = TestClient(app).get("/static/img/request-detail.jpg")
    assert resp.status_code == 200 and resp.headers["content-type"] == "image/jpeg"


def test_samples_are_served_and_nothing_else(database):
    c = TestClient(app)
    resp = c.get("/samples/call_note.txt")
    assert resp.status_code == 200 and "Can it just land in our inbox?" in resp.text
    assert c.get("/samples/transcript.txt").status_code == 200
    assert c.get("/samples/..%2F.env").status_code == 404
    assert c.get("/samples/seed.py").status_code == 404
