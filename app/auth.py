"""Passwords, workspace API keys, logins and role checks.

Web logins use a signed session cookie (Starlette SessionMiddleware) that
stores only the user id. Roles:
- admin, member: the team app at /app
- customer: only the portal at /portal; any /app route returns 403
"""

import hashlib
import secrets

import bcrypt
from fastapi import Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import db
from app.models import User

TEAM_ROLES = ("admin", "member")


# ---- Secrets --------------------------------------------------------------


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


def new_api_key() -> str:
    """A random, URL-safe workspace key (it also appears in the /mcp/k/<key> path)."""
    return "sd_" + secrets.token_urlsafe(24)


def hash_api_key(key: str) -> str:
    """SHA-256 hex of the key. Keys are long and random, so a fast hash is fine
    and lets us look a workspace up by hash in one indexed query."""
    return hashlib.sha256(key.encode()).hexdigest()


# ---- Login sessions -------------------------------------------------------


class LoginRequired(Exception):
    """Raised by a dependency; main.py turns it into a redirect to a login page."""

    def __init__(self, login_path: str):
        self.login_path = login_path


class Forbidden(Exception):
    """Raised by a dependency; main.py turns it into a 403 page that links
    the user to the part of SignalDesk they can use."""

    def __init__(self, link: str = "/portal", link_text: str = "Go to the customer portal"):
        self.link = link
        self.link_text = link_text


def authenticate(session: Session, email: str, password: str) -> User | None:
    user = session.scalar(select(User).where(func.lower(User.email) == (email or "").strip().lower()))
    if user and verify_password(password or "", user.password_hash):
        return user
    return None


def log_in(request: Request, user: User) -> None:
    request.session.clear()
    request.session["user_id"] = user.id


def log_out(request: Request) -> None:
    request.session.clear()


def current_user(request: Request, session: Session) -> User | None:
    user_id = request.session.get("user_id")
    return session.get(User, user_id) if user_id else None


# ---- FastAPI dependencies -------------------------------------------------


def team_user(request: Request, session: Session = Depends(db.get_session)) -> User:
    """A logged-in admin or member. Customers get 403 on every /app route."""
    user = current_user(request, session)
    if user is None:
        raise LoginRequired("/app/login")
    if user.role not in TEAM_ROLES:
        raise Forbidden()
    return user


def customer_user(request: Request, session: Session = Depends(db.get_session)) -> User:
    """A logged-in customer with an account. Team users get 403 on /portal."""
    user = current_user(request, session)
    if user is None:
        raise LoginRequired("/portal/login")
    if user.role != "customer" or user.account_id is None:
        raise Forbidden(link="/app", link_text="Go to the team app")
    return user


def admin_user(user: User = Depends(team_user)) -> User:
    if user.role != "admin":
        raise Forbidden(link="/app", link_text="Back to the team app")
    return user
