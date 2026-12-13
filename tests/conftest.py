"""Test setup: every test session rebuilds the schema in TEST_DATABASE_URL
with the real Alembic migration, then each test gets a session on it."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app import config, db
from app.models import Base

# Every MCP tool SignalDesk exposes. Tests check the server lists exactly these.
MCP_TOOLS = {
    "whoami", "list_accounts", "upsert_account", "log_source", "log_signal", "find_requests",
    "upsert_feature_request", "add_person_fact", "create_task", "get_board",
    "update_signal_quote", "set_account_arr", "get_inbox", "ignore_inbox_item", "list_waiting", "get_digest",
    "search_signals", "add_contact", "get_request_contacts", "save_email_drafts",
}


def test_db_url() -> str:
    """TEST_DATABASE_URL must be set and must not be the main database,
    because these tests drop every table."""
    url = config.TEST_DATABASE_URL
    if not url:
        pytest.exit("TEST_DATABASE_URL is not set. Add a separate test database to .env.", returncode=2)
    if url == config.DATABASE_URL:
        pytest.exit("TEST_DATABASE_URL equals DATABASE_URL. Use a separate database for tests.", returncode=2)
    return url


def reset_schema(url: str) -> None:
    """Drop everything, then run the Alembic migration from scratch."""
    engine = db.make_engine(url)
    with engine.begin() as conn:
        Base.metadata.drop_all(conn)
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    engine.dispose()

    cfg = Config("alembic.ini")
    cfg.attributes["url"] = url
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session", autouse=True)
def database():
    url = test_db_url()
    reset_schema(url)
    db.configure(url)
    yield url


@pytest.fixture
def session(database):
    s = db.new_session()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


@pytest.fixture(scope="session")
def client(database):
    """One client that runs the app lifespan (the MCP session manager can only
    start once per process). Used for MCP calls, which carry no cookies."""
    from starlette.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c
