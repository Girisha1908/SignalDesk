"""Customer portal at /portal. Customers only.

A customer sees only requests that are portal_visible AND have evidence from
their own account, and for each only: portal title (or title), status,
customer note, and the date their account first raised it. There is no
per-request page, so there is no URL to guess.
"""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import auth, db
from app.auth import customer_user
from app.models import Account, User, Workspace
from app.services import requests as request_service
from app.views import templates

router = APIRouter(prefix="/portal")


def login_workspace_name(session: Session) -> str | None:
    """Before login we don't know the customer's workspace. With one
    workspace (the demo) show its name; otherwise stay generic."""
    names = session.scalars(select(Workspace.name).limit(2)).all()
    return names[0] if len(names) == 1 else None


def login_page_response(request: Request, session: Session, status_code: int = 200, **context):
    return templates.TemplateResponse(request, "portal/login.html",
                                      {"workspace_name": login_workspace_name(session), **context},
                                      status_code=status_code)


@router.get("/login")
def login_page(request: Request, session: Session = Depends(db.get_session)):
    return login_page_response(request, session)


@router.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form(""),
          session: Session = Depends(db.get_session)):
    user = auth.authenticate(session, email, password)
    if user is None:
        return login_page_response(request, session, 401, error="Wrong email or password.", email=email)
    if user.role != "customer":
        return login_page_response(request, session, 403, email=email,
                                   error="This is the customer portal. Team members log in at /app/login.")
    auth.log_in(request, user)
    return RedirectResponse("/portal", status_code=303)


@router.post("/logout")
def logout(request: Request):
    auth.log_out(request)
    return RedirectResponse("/portal/login", status_code=303)


@router.get("")
def my_requests(request: Request, user: User = Depends(customer_user), session: Session = Depends(db.get_session)):
    """My requests: what you asked for, and where it stands."""
    account = session.get(Account, user.account_id)
    workspace = session.get(Workspace, user.workspace_id)
    items = request_service.portal_requests(session, user.workspace_id, user.account_id)
    return templates.TemplateResponse(request, "portal/home.html", {
        "workspace_name": workspace.name, "account_name": account.name, "email": user.email, "items": items})
