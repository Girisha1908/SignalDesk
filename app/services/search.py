"""Search signals across accounts: "Which enterprise accounts mentioned API
latency or stalled onboarding in the last 30 days?"

Plain SQL, no AI:
- terms match at the start of a word (Postgres regex \\m), case-insensitive,
  in the signal title, summary, quote or category name. Several terms = any
  of them. Claude passes the words and synonyms; with no terms it gets every
  signal in the window and judges by meaning itself.
- The window is on when the customer said it (sources.occurred_at).
- Dismissed signals are left out.
Every hit carries the exact quote, its quote check, the source date and the
in-call timestamp, so each answer can be backed by evidence.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import SIGNAL_TYPES, Account, Signal, SignalCategory, Source
from app.services import ServiceError, categories

DEFAULT_DAYS = 30
MAX_DAYS = 365
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
MAX_TERMS = 20


@dataclass(frozen=True)
class Hit:
    signal: Signal
    source: Source
    account: Account
    category: str | None


def tier_key(segment: str) -> str:
    """"Mid-market", "mid market" and "mid_market" are the same tier."""
    return "_".join(segment.strip().lower().replace("-", " ").split())


def term_pattern(term: str) -> str:
    """A Postgres regex matching the term at the start of a word. Punctuation
    is escaped; spaces match any run of whitespace."""
    words = [re.sub(r"([^\w])", r"\\\1", w) for w in term.split()]
    return r"\m" + r"\s+".join(words)


def clean_terms(terms: list[str] | None) -> list[str]:
    cleaned = [t.strip()[:100] for t in (terms or []) if t and t.strip()]
    if len(cleaned) > MAX_TERMS:
        raise ServiceError(f"Pass at most {MAX_TERMS} terms.")
    return cleaned


def check_types(types: list[str] | None) -> list[str]:
    for t in types or []:
        if t not in SIGNAL_TYPES:
            raise ServiceError(f"types must be from {', '.join(SIGNAL_TYPES)}.")
    return list(types or [])


def check_categories(session: Session, workspace_id: int, names: list[str] | None) -> list[str]:
    """Lower-cased category names; refuses a name the workspace does not have."""
    known = {c.name.lower() for c in categories.list_categories(session, workspace_id)}
    wanted = [n.strip().lower() for n in names or [] if n and n.strip()]
    for name in wanted:
        if name not in known:
            raise ServiceError(f"Unknown category '{name}'. Categories: {', '.join(sorted(known))}.")
    return wanted


def search_signals(session: Session, workspace_id: int, terms: list[str] | None = None,
                   types: list[str] | None = None, category_names: list[str] | None = None,
                   segment: str | None = None, account_id: int | None = None,
                   since_days: int = DEFAULT_DAYS, limit: int = DEFAULT_LIMIT,
                   now: datetime | None = None) -> tuple[list[Hit], bool]:
    """Matching signals, newest source first, and whether more were cut off."""
    terms = clean_terms(terms)
    types = check_types(types)
    wanted_cats = check_categories(session, workspace_id, category_names)
    since_days = max(1, min(int(since_days), MAX_DAYS))
    limit = max(1, min(int(limit), MAX_LIMIT))
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=since_days)

    stmt = (
        select(Signal, Source, Account, SignalCategory.name)
        .join(Source, Source.id == Signal.source_id)
        .join(Account, Account.id == Signal.account_id)
        .outerjoin(SignalCategory, SignalCategory.id == Signal.category_id)
        .where(Signal.workspace_id == workspace_id, Signal.status != "dismissed",
               Source.occurred_at >= cutoff)
    )
    if terms:
        fields = (Signal.title, Signal.summary, Signal.quote, SignalCategory.name)
        stmt = stmt.where(or_(*[f.op("~*")(term_pattern(t)) for t in terms for f in fields]))
    if types:
        stmt = stmt.where(Signal.type.in_(types))
    if wanted_cats:
        stmt = stmt.where(func.lower(SignalCategory.name).in_(wanted_cats))
    if segment and segment.strip():
        stored = func.replace(func.replace(func.lower(Account.segment), "-", "_"), " ", "_")
        stmt = stmt.where(stored == tier_key(segment))
    if account_id is not None:
        stmt = stmt.where(Account.id == account_id)

    stmt = stmt.order_by(Source.occurred_at.desc(), Signal.id.desc()).limit(limit + 1)
    hits = [Hit(sig, src, acc, cat) for sig, src, acc, cat in session.execute(stmt)]
    return hits[:limit], len(hits) > limit


def by_account(hits: list[Hit]) -> list[dict]:
    """One row per account in the hits: highest ARR first, then most signals."""
    rows: dict[int, dict] = {}
    for h in hits:
        row = rows.setdefault(h.account.id, {
            "id": h.account.id, "name": h.account.name, "segment": h.account.segment,
            "arr": h.account.arr, "signals": 0, "latest": h.source.occurred_at.date().isoformat()})
        row["signals"] += 1
    return sorted(rows.values(), key=lambda r: (-(r["arr"] or 0), -r["signals"], r["name"]))
