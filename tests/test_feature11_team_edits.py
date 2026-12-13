"""Feature 11: what a person can change in the team app, and that Activity
shows each change with that person's name.

- Request: title, description and urgency, edited inline.
- Signal: create a task (shown in Action Centre), dismiss one with a single
  click, edit priority, tag and category.
- Account: an admin types the segment (next to ARR, which admins already type).
"""

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import db
from app.main import app
from app.models import Account, Activity, FeatureRequest, Signal, SignalCategory, Task, User
from scripts import seed as seed_script

ADMIN = ("admin@northwind.demo", "admin-pass-123")    # Maya Chen
MEMBER = ("liam@northwind.demo", "admin-pass-123")    # Liam Patel
HX = {"HX-Request": "true"}


@pytest.fixture(scope="module")
def ws(database):
    session = db.new_session()
    try:
        result = seed_script.seed(session, api_key="sd_feature11_edits_key_llll", admin_password=ADMIN[1],
                                  customer_password="cust-pass-123")
        session.commit()
        return result.workspace_id
    finally:
        session.close()


def browser(creds):
    c = TestClient(app, follow_redirects=False)
    assert c.post("/app/login", data={"email": creds[0], "password": creds[1]}).status_code == 303
    return c


def query(fn):
    session = db.new_session()
    try:
        return fn(session)
    finally:
        session.close()


def one(model, ws_id, **where):
    return query(lambda s: s.scalar(select(model).where(model.workspace_id == ws_id,
                                                        *[getattr(model, k) == v for k, v in where.items()])))


def last_activity(ws_id):
    return query(lambda s: s.scalars(select(Activity).where(Activity.workspace_id == ws_id)
                                     .order_by(Activity.id.desc())).first())


def user_id(ws_id, email):
    return query(lambda s: s.scalar(select(User.id).where(User.email == email, User.workspace_id == ws_id)))


# ---- Requests ---------------------------------------------------------------


def test_request_title_description_and_urgency_edit_inline(ws):
    member = browser(MEMBER)
    req = one(FeatureRequest, ws, title="Slack alerts for declined cards")
    page = member.get(f"/app/requests/{req.id}").text
    for field in ('name="title"', 'name="description"', 'name="urgency"'):
        assert field in page

    assert member.post(f"/app/x/requests/{req.id}/field", headers=HX,
                       data={"title": "Slack alert when a card is declined", "refresh": "1"}).status_code == 204
    resp = member.post(f"/app/x/requests/{req.id}/field", headers=HX,
                       data={"description": "Admins want to hear first, not from the employee."})
    assert resp.status_code == 200 and "Saved" in resp.text
    assert member.post(f"/app/x/requests/{req.id}/field", headers=HX, data={"urgency": "high"}).status_code == 204

    req = query(lambda s: s.get(FeatureRequest, req.id))
    assert (req.title, req.description, req.urgency) == (
        "Slack alert when a card is declined", "Admins want to hear first, not from the employee.", "high")
    row = last_activity(ws)
    assert (row.actor, row.action, row.detail_json["urgency"]) == (str(user_id(ws, MEMBER[0])), "edit_request", "high")


def test_empty_title_and_bad_urgency_are_refused(ws):
    member = browser(MEMBER)
    req = one(FeatureRequest, ws, title="Auto-map GL codes on card spends")
    assert member.post(f"/app/x/requests/{req.id}/field", headers=HX, data={"title": "  "}).status_code == 400
    assert member.post(f"/app/x/requests/{req.id}/field", headers=HX, data={"urgency": "urgent"}).status_code == 400


# ---- Signals ----------------------------------------------------------------


def test_signal_priority_tag_and_category_edit(ws):
    admin = browser(ADMIN)
    sig = one(Signal, ws, title="Launching in Pune and Jaipur next quarter")
    upsell = one(SignalCategory, ws, name="upsell")
    resp = admin.post(f"/app/x/signals/{sig.id}?as=card", headers=HX,
                      data={"priority": "low", "tag": "C", "category_id": str(upsell.id)})
    assert resp.status_code == 200
    sig = query(lambda s: s.get(Signal, sig.id))
    assert (sig.priority, sig.tag, sig.category_id) == ("low", "C", upsell.id)
    row = last_activity(ws)
    assert (row.actor, row.action, row.detail_json["category"]) == (str(user_id(ws, ADMIN[0])), "edit_signal", "upsell")


def test_create_task_from_signal_shows_in_action_centre(ws):
    admin = browser(ADMIN)
    sig = one(Signal, ws, title="Evaluating the audit module")
    resp = admin.post(f"/app/x/signals/{sig.id}/task", headers=HX)
    assert resp.status_code == 200 and "Task created" in resp.text
    assert one(Task, ws, signal_id=sig.id).title == "Follow up: Evaluating the audit module"
    assert "Follow up: Evaluating the audit module" in admin.get("/app/tasks").text
    assert query(lambda s: s.get(Signal, sig.id)).status == "open"  # the signal stays open


def test_one_click_dismiss_on_signal_cards(ws):
    member = browser(MEMBER)
    sig = one(Signal, ws, title="Rival offered a free plan before renewal")
    acc = one(Account, ws, name="Lumen Jewels")
    page = member.get(f"/app/accounts/{acc.id}").text  # cards on the Account page dismiss too
    assert f'hx-vals=\'{{"signal_ids": "{sig.id}"}}\'' in page and ">Dismiss</button>" in page
    resp = member.post("/app/x/signals/dismiss", headers=HX, data={"signal_ids": str(sig.id)})
    assert resp.status_code == 204
    assert query(lambda s: s.get(Signal, sig.id)).status == "dismissed"
    assert "Rival offered a free plan" not in member.get("/app/signals?type=risk").text
    row = last_activity(ws)
    assert (row.actor, row.action) == (str(user_id(ws, MEMBER[0])), "dismiss_signal")


# ---- Account segment (admin) ------------------------------------------------


def test_admin_types_the_segment_member_cannot(ws):
    admin, member = browser(ADMIN), browser(MEMBER)
    acc = one(Account, ws, name="Tunebox Audio")
    page = admin.get(f"/app/accounts/{acc.id}").text
    assert "Save segment" in page and "Save ARR" in page
    assert "Save segment" not in member.get(f"/app/accounts/{acc.id}").text

    assert member.post(f"/app/x/accounts/{acc.id}/segment", headers=HX, data={"segment": "SMB"}).status_code == 403
    assert admin.post(f"/app/x/accounts/{acc.id}/segment", headers=HX, data={"segment": " Enterprise "}).status_code == 204
    assert query(lambda s: s.get(Account, acc.id)).segment == "Enterprise"
    row = last_activity(ws)
    assert (row.actor, row.action, row.detail_json["was"]) == (str(user_id(ws, ADMIN[0])), "edit_account_segment",
                                                                "mid_market")
    assert admin.post(f"/app/x/accounts/{acc.id}/segment", headers=HX, data={"segment": "x" * 101}).status_code == 400
    assert admin.post(f"/app/x/accounts/{acc.id}/segment", headers=HX, data={"segment": ""}).status_code == 204
    assert query(lambda s: s.get(Account, acc.id)).segment is None


# ---- Activity shows who --------------------------------------------------------


def test_activity_shows_each_persons_name(ws):
    html = browser(ADMIN).get("/app/activity").text
    assert "Maya Chen" in html and "Liam Patel" in html and "Claude" in html
    for action in ("edit_request", "edit_signal", "dismiss_signal", "edit_account_segment"):
        assert action in html


def test_delete_a_task_from_action_centre(ws):
    """A trash button on each task deletes it (e.g. one Claude made that isn't wanted)."""
    member = browser(MEMBER)
    account = one(Account, ws, name="Zippy Rides")
    task_id = query(lambda s: _make_task(s, ws, account.id))
    page = member.get("/app/tasks").text
    assert f'hx-post="/app/x/tasks/{task_id}/delete"' in page and "Delete task" in page

    resp = member.post(f"/app/x/tasks/{task_id}/delete", headers=HX)
    assert resp.status_code == 204 and resp.headers["HX-Refresh"] == "true"
    assert query(lambda s: s.get(Task, task_id)) is None
    assert "Unwanted Claude task" not in member.get("/app/tasks").text
    row = last_activity(ws)
    assert (row.action, row.actor, row.detail_json["title"]) == (
        "delete_task", str(user_id(ws, MEMBER[0])), "Unwanted Claude task")

    # Deleting again, or a task in another workspace, is refused.
    assert member.post(f"/app/x/tasks/{task_id}/delete", headers=HX).status_code == 400


def _make_task(session, ws_id, account_id):
    from app.services import tasks as task_service
    task = task_service.create_task(session, ws_id, "claude", account_id, "Unwanted Claude task")
    session.commit()
    return task.id
