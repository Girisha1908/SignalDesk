"""Settings read from environment variables (and a local .env file).

Nothing here is ever printed: DATABASE_URL and SECRET_KEY are secrets.
"""

import os

from dotenv import load_dotenv

# Load .env from the repo root if present. Real env vars win over .env.
load_dotenv()


def normalise_db_url(url: str) -> str:
    """Make a plain Postgres URL use the psycopg 3 driver.

    Neon and Render hand out URLs starting with postgres:// or postgresql://.
    SQLAlchemy needs postgresql+psycopg:// to pick psycopg 3.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = normalise_db_url(os.environ.get("DATABASE_URL", ""))
TEST_DATABASE_URL = normalise_db_url(os.environ.get("TEST_DATABASE_URL", ""))
SECRET_KEY = os.environ.get("SECRET_KEY", "")
BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000").rstrip("/")
# Public contact address for the landing page's "Talk to us" button (hidden when unset).
SUPPORT_EMAIL = os.environ.get("SUPPORT_EMAIL", "").strip()

# Optional SMTP for "planned" / "shipped" emails. Without SMTP_HOST and
# SMTP_FROM, emails are only logged in the Outbox (demo mode).
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587") or 587)
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", "")

# "Waiting on us": a planned or building request counts as waiting for an
# account once this many days pass without a customer email or status change.
STALE_AFTER_DAYS = int(os.environ.get("STALE_AFTER_DAYS", "30") or 30)

