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
    ids = ["hero-title", "problem-title", "counted-title", "flow-title", "how-title", "ask-title",
           "who-title", "start-title", "faq-title", "pricing-title"]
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


ASK_PROMPTS = {
    "Log": ["Log the signals from this call in SignalDesk.", "Process my SignalDesk inbox."],
    "Decide": ["What should we build next?",
               "Which enterprise accounts mentioned API latency or stalled onboarding in the last 30 days? Show the quotes."],
    "Follow up": ["Which customers are waiting on us for an update?", "Create a task to follow up with Zippy Rides.",
                  "Draft the shipped emails for the Excel export request."],
    "Review": ["What happened this week?"],
}


def test_ask_claude_lists_the_prompts_in_groups(database):
    html = home()
    section = html[html.index('id="ask"'):html.index("<!-- 6. Who it's for -->")]
    assert "Ask Claude about your" in section
    assert "Claude asks SignalDesk. SignalDesk answers from your own records, with the customer&#39;s words." in section \
        or "Claude asks SignalDesk. SignalDesk answers from your own records, with the customer's words." in section
    last = -1
    for group, prompts in ASK_PROMPTS.items():
        at = section.index(f">{group}</dt>")
        assert at > last
        last = at
        for prompt in prompts:
            assert prompt.replace("'", "&#39;") in section or prompt in section


def test_pricing_has_two_cards_and_no_go_to_market_plans(database, monkeypatch):
    monkeypatch.setattr("app.config.SUPPORT_EMAIL", "")
    html = home()
    pricing = html[html.index('id="pricing"'):html.index("</main>")]
    assert pricing.count("<article") == 2
    for text in ("Free and open source", "$10", "per team member / month", "Renewal reports", "CRM integration",
                 "Issue tracker integration", "Branded customer portal", "We set it up with you",
                 "$150 to $200", "one time", "The core is free forever."):
        assert text in pricing, text
    assert "Talk to us" not in pricing and "mailto:" not in html  # hidden without SUPPORT_EMAIL
    for word in ("go-to-market", "revenue target", "ARR target", "GTM"):
        assert word.lower() not in html.lower()
    monkeypatch.setattr("app.config.SUPPORT_EMAIL", "hello@signaldesk.demo")
    assert 'href="mailto:hello@signaldesk.demo"' in home()
