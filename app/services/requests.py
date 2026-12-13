"""Feature requests: de-duplication, evidence and counts.

Mentions and accounts per request are computed from request_evidence,
never stored. This module never sets status or portal_* fields for Claude;
those belong to people (see the web routes in Phase 3).
"""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CLASSIFICATIONS, PRIORITIES, FeatureRequest, RequestEvidence, Signal, Source
from app.services import NotFound, ServiceError, activity
from app.services.signals import get_signal

# Title similarity comes from pg_trgm: the greatest of similarity() and
# word_similarity() in both directions. word_similarity catches a short title that fits inside a
# longer one ("Weekly Excel export" vs "Scheduled Excel export of expense
# reports" scores 0.61; plain similarity() gives only 0.26).
DUPLICATE_SCORE = 0.45   # creating a request this close to an open one is held back
SHOW_MATCH_SCORE = 0.25  # find_requests lists matches scoring at least this
DUPLICATE_MESSAGE = ("Add evidence to one of these with request_id, or call again with "
                     "confirm_new=true if it's truly different.")


def title_score(query: str):
    """SQL expression scoring feature_requests.title against `query` (0 to 1).
    word_similarity is one-directional (how well the first text fits inside the
    second), so both directions are checked: a short new title inside a long
    existing one, and a long new title around a short existing one."""
    return func.greatest(func.similarity(FeatureRequest.title, query),
                         func.word_similarity(query, FeatureRequest.title),
                         func.word_similarity(FeatureRequest.title, query))


# ---- Reads ---------------------------------------------------------------


@dataclass
class RequestStats:
    mentions: int
    accounts: int
    arr: int = 0          # KNOWN ARR, summed over the DISTINCT accounts in the evidence
    arr_missing: int = 0  # how many of those accounts have no ARR set (NULL, never 0)


def get_request(session: Session, workspace_id: int, request_id: int) -> FeatureRequest:
    req = session.scalar(select(FeatureRequest).where(FeatureRequest.id == request_id,
                                                      FeatureRequest.workspace_id == workspace_id))
    if not req:
        raise NotFound(f"No feature request {request_id} in this workspace. Use find_requests.")
    return req


def follow_merge(session: Session, workspace_id: int, req: FeatureRequest) -> FeatureRequest:
    """A merged request points at the one it was merged into; use that one."""
    seen = set()
    while req.merged_into_id and req.id not in seen:
        seen.add(req.id)
        req = get_request(session, workspace_id, req.merged_into_id)
    return req


def live_requests(session: Session, workspace_id: int) -> list[FeatureRequest]:
    """Requests that have not been merged into another one."""
    stmt = select(FeatureRequest).where(FeatureRequest.workspace_id == workspace_id,
                                        FeatureRequest.merged_into_id.is_(None))
    return list(session.scalars(stmt))


def stats_for(session: Session, workspace_id: int, request_ids: list[int]) -> dict[int, RequestStats]:
    """Mentions (evidence rows) and distinct accounts per request, in one query."""
    if not request_ids:
        return {}
    stmt = (
        select(RequestEvidence.request_id, func.count(), func.count(func.distinct(Signal.account_id)))
        .join(Signal, Signal.id == RequestEvidence.signal_id)
        .where(RequestEvidence.workspace_id == workspace_id, RequestEvidence.request_id.in_(request_ids))
        .group_by(RequestEvidence.request_id)
    )
    found = {rid: RequestStats(m, a) for rid, m, a in session.execute(stmt)}
    for rid, (arr, missing) in arr_parts(session, workspace_id, request_ids).items():
        if rid in found:
            found[rid].arr, found[rid].arr_missing = arr, missing
    return {rid: found.get(rid, RequestStats(0, 0)) for rid in request_ids}


def arr_for(session: Session, workspace_id: int, request_ids: list[int]) -> dict[int, int]:
    """Known ARR per request (see arr_parts)."""
    return {rid: arr for rid, (arr, _) in arr_parts(session, workspace_id, request_ids).items()}


def arr_parts(session: Session, workspace_id: int, request_ids: list[int]) -> dict[int, tuple[int, int]]:
    """Per request: (sum of KNOWN accounts.arr, number of accounts with no ARR
    set), over the DISTINCT accounts in its evidence (an account with three
    quotes counts once). Unknown ARR is NULL and never counted as 0. SQL."""
    from app.models import Account

    pairs = (
        select(RequestEvidence.request_id.label("request_id"), Signal.account_id.label("account_id"))
        .join(Signal, Signal.id == RequestEvidence.signal_id)
        .where(RequestEvidence.workspace_id == workspace_id, RequestEvidence.request_id.in_(request_ids))
        .distinct()
        .subquery()
    )
    stmt = (select(pairs.c.request_id, func.coalesce(func.sum(Account.arr), 0),
                   func.count().filter(Account.arr.is_(None)))
            .join(Account, Account.id == pairs.c.account_id)
            .group_by(pairs.c.request_id))
    return {rid: (int(total), int(missing)) for rid, total, missing in session.execute(stmt)}


def scored_requests(session: Session, workspace_id: int, query: str, min_score: float,
                    open_only: bool = False, limit: int = 10) -> list[tuple[float, FeatureRequest]]:
    """Live requests ranked by title similarity to `query` (pg_trgm)."""
    score = title_score(query).label("score")
    stmt = (select(score, FeatureRequest)
            .where(FeatureRequest.workspace_id == workspace_id, FeatureRequest.merged_into_id.is_(None),
                   score >= min_score)
            .order_by(score.desc(), FeatureRequest.id)
            .limit(limit))
    if open_only:
        stmt = stmt.where(FeatureRequest.status.not_in(("shipped", "declined")))
    return [(round(float(s), 2), r) for s, r in session.execute(stmt)]


def match_rows(session: Session, workspace_id: int, scored: list[tuple[float, FeatureRequest]]) -> list[dict]:
    stats = stats_for(session, workspace_id, [r.id for _, r in scored])
    return [{"id": r.id, "title": r.title, "similarity": s, "mentions": stats[r.id].mentions,
             "accounts": stats[r.id].accounts, "arr": stats[r.id].arr, "arr_not_set": stats[r.id].arr_missing,
             "status": r.status} for s, r in scored]


def find_requests(session: Session, workspace_id: int, query: str, limit: int = 10) -> list[dict]:
    """Existing requests whose titles look like `query`, best first."""
    if not query or not query.strip():
        return []
    return match_rows(session, workspace_id, scored_requests(session, workspace_id, query.strip(),
                                                             SHOW_MATCH_SCORE, limit=limit))


def possible_duplicates(session: Session, workspace_id: int, title: str, exclude_id: int | None = None) -> list[dict]:
    """Open requests whose title scores >= DUPLICATE_SCORE against `title`."""
    scored = [(s, r) for s, r in scored_requests(session, workspace_id, title, DUPLICATE_SCORE, open_only=True)
              if r.id != exclude_id]
    return match_rows(session, workspace_id, scored)


# ---- Writes --------------------------------------------------------------


def evidence_ids(session: Session, request_id: int) -> set[int]:
    stmt = select(RequestEvidence.signal_id).where(RequestEvidence.request_id == request_id)
    return set(session.scalars(stmt))


def add_evidence(session: Session, workspace_id: int, actor: str, req: FeatureRequest,
                 signal_ids: list[int], action: str, log: bool = True) -> list[int]:
    """Link signals to a request (skipping ones already linked). Returns new ids.
    log=False when the caller records one activity row for the whole call."""
    already = evidence_ids(session, req.id)
    added = []
    for sid in dict.fromkeys(signal_ids):  # keep order, drop repeats
        sig = get_signal(session, workspace_id, sid)
        if sid in already:
            continue
        session.add(RequestEvidence(request_id=req.id, signal_id=sid, workspace_id=workspace_id))
        added.append(sid)
        # The request was first mentioned when its earliest source happened.
        src_time = session.scalar(select(Source.occurred_at).where(Source.id == sig.source_id))
        if src_time and src_time < req.first_mentioned_at:
            req.first_mentioned_at = src_time
    session.flush()
    if added and log:
        activity.record(session, workspace_id, actor, action, "feature_request", req.id,
                        {"title": req.title, "added_signal_ids": added})
    return added


def check_choice(value: str | None, allowed: tuple[str, ...], field: str) -> None:
    if value is not None and value not in allowed:
        raise ServiceError(f"{field} must be one of {', '.join(allowed)}.")


def create_request(session: Session, workspace_id: int, actor: str, title: str, description: str | None,
                   why_needed: str | None, urgency: str | None, classification: str | None,
                   impact_type: str | None, claude_summary: str | None, action: str) -> FeatureRequest:
    req = FeatureRequest(
        workspace_id=workspace_id, title=title.strip(), description=description, why_needed=why_needed,
        urgency=urgency or "medium", classification=classification or "nice_to_have",
        impact_type=impact_type, status="new", claude_summary=claude_summary, portal_visible=False,
    )
    session.add(req)
    session.flush()
    return req  # the caller records the activity row


def upsert_feature_request(session: Session, workspace_id: int, actor: str, request_id: int | None = None,
                           title: str | None = None, description: str | None = None,
                           why_needed: str | None = None, urgency: str | None = None,
                           classification: str | None = None, impact_type: str | None = None,
                           evidence_signal_ids: list[int] | None = None, claude_summary: str | None = None,
                           confirm_new: bool = False, action: str = "upsert_feature_request") -> dict:
    """Add evidence to a request, or create one.

    - With request_id: add evidence to that request (following merges).
    - Creating: if any open request's title scores >= DUPLICATE_SCORE, nothing
      is created; the result lists possible_duplicates instead, unless
      confirm_new is true.
    - Otherwise create a new request with status "new", hidden from the portal.
    Never sets status or portal fields.
    """
    check_choice(urgency, PRIORITIES, "urgency")
    check_choice(classification, CLASSIFICATIONS, "classification")
    signal_ids = evidence_signal_ids or []

    if request_id is not None:
        req = follow_merge(session, workspace_id, get_request(session, workspace_id, request_id))
        created = False
    else:
        if not title or not title.strip():
            raise ServiceError("Give request_id to add evidence, or a title to create a request.")
        duplicates = [] if confirm_new else possible_duplicates(session, workspace_id, title.strip())
        if duplicates:
            # Held back: Claude must pick one of these or confirm it is new.
            return {"request": None, "created": False, "added_signal_ids": [],
                    "possible_duplicates": duplicates, "message": DUPLICATE_MESSAGE}
        req = create_request(session, workspace_id, actor, title, description, why_needed, urgency,
                             classification, impact_type, claude_summary, action)
        created = True

    summary_updated = False
    if claude_summary and not created:
        # Claude may refresh its own summary; it is plain text from Claude.
        req.claude_summary = claude_summary.strip()
        summary_updated = True

    added = add_evidence(session, workspace_id, actor, req, signal_ids, action, log=False)
    # One activity row per call, saying what it did. A call held back for
    # possible duplicates (above) writes nothing, so it logs nothing.
    if created or added or summary_updated:
        detail = {"title": req.title}
        if created:
            detail["created"] = True
        if added:
            detail["added_signal_ids"] = added
        if summary_updated:
            detail["updated"] = "claude_summary"
        activity.record(session, workspace_id, actor, action, "feature_request", req.id, detail)
    stats = stats_for(session, workspace_id, [req.id])[req.id]
    return {"request": req, "created": created,
            "added_signal_ids": added, "mentions": stats.mentions, "accounts": stats.accounts, "arr": stats.arr,
            "arr_not_set": stats.arr_missing,
            "possible_duplicates": []}


# ---- Web app: lists, detail, edits by people --------------------------------

REQUEST_STATUSES_ORDER = ("new", "planned", "building", "shipped", "declined")
EDITABLE_TEXT_FIELDS = ("title", "description", "why_needed", "impact_type", "portal_note", "portal_title")


@dataclass
class RequestRow:
    request: FeatureRequest
    mentions: int
    accounts: int
    arr: int = 0          # known ARR only
    arr_missing: int = 0  # accounts behind it with no ARR set


SORTS = ("arr", "accounts")


def list_requests(session: Session, workspace_id: int, status: str | None = None,
                  query: str | None = None, sort: str = "arr") -> list[RequestRow]:
    """Live (unmerged) requests, filtered by status and title text. Sorted by
    ARR asking (default) or by number of accounts."""
    reqs = live_requests(session, workspace_id)
    if status:
        reqs = [r for r in reqs if r.status == status]
    if query and query.strip():
        q = query.strip().lower()
        reqs = [r for r in reqs if q in r.title.lower()]
    stats = stats_for(session, workspace_id, [r.id for r in reqs])
    rows = [RequestRow(r, stats[r.id].mentions, stats[r.id].accounts, stats[r.id].arr, stats[r.id].arr_missing)
            for r in reqs]
    if sort == "accounts":
        rows.sort(key=lambda row: (row.accounts, row.arr, row.mentions, row.request.id), reverse=True)
    else:
        # Known ARR first; where that ties (e.g. none known yet), more accounts rank higher.
        rows.sort(key=lambda row: (row.arr, row.accounts, row.mentions, row.request.id), reverse=True)
    return rows


def open_request_arr(session: Session, workspace_id: int) -> int:
    """ARR behind open requests: each account counted once, however many open
    requests it backs (Overview card)."""
    from app.models import Account

    accounts = (
        select(Signal.account_id)
        .join(RequestEvidence, RequestEvidence.signal_id == Signal.id)
        .join(FeatureRequest, FeatureRequest.id == RequestEvidence.request_id)
        .where(RequestEvidence.workspace_id == workspace_id, FeatureRequest.merged_into_id.is_(None),
               FeatureRequest.status.not_in(("shipped", "declined")))
        .distinct()
        .subquery()
    )
    total = session.scalar(select(func.coalesce(func.sum(Account.arr), 0))
                           .where(Account.id.in_(select(accounts.c.account_id))))
    return int(total or 0)


@dataclass
class EvidenceRow:
    signal: Signal
    source: Source
    account_name: str


def evidence_for(session: Session, workspace_id: int, request_id: int) -> list[EvidenceRow]:
    """Every quote behind a request, with its account, source and date (newest first)."""
    from app.models import Account

    stmt = (
        select(Signal, Source, Account.name)
        .join(RequestEvidence, RequestEvidence.signal_id == Signal.id)
        .join(Source, Source.id == Signal.source_id)
        .join(Account, Account.id == Signal.account_id)
        .where(RequestEvidence.request_id == request_id, RequestEvidence.workspace_id == workspace_id)
        .order_by(Source.occurred_at.desc(), Signal.id.desc())
    )
    return [EvidenceRow(sig, src, name) for sig, src, name in session.execute(stmt)]


def portal_counts(session: Session, workspace_id: int) -> tuple[int, int]:
    """(visible, total) live requests, for "x of y requests visible"."""
    reqs = live_requests(session, workspace_id)
    return sum(1 for r in reqs if r.portal_visible), len(reqs)


def update_request(session: Session, workspace_id: int, actor: str, request_id: int,
                   action: str = "edit_request", **fields) -> FeatureRequest:
    """A person edits text fields, urgency, classification or status.
    Portal visibility has its own admin-only function."""
    req = get_request(session, workspace_id, request_id)
    changes = {}
    for name, value in fields.items():
        if value is None:
            continue
        if name in EDITABLE_TEXT_FIELDS:
            value = value.strip()
            if name == "title" and not value:
                raise ServiceError("Title cannot be empty.")
            value = value or None
        elif name == "urgency":
            check_choice(value, PRIORITIES, "urgency")
        elif name == "classification":
            check_choice(value, CLASSIFICATIONS, "classification")
        elif name == "status":
            check_choice(value, REQUEST_STATUSES_ORDER, "status")
        else:
            raise ServiceError(f"{name} cannot be edited here.")
        if getattr(req, name) != value:
            setattr(req, name, value)
            changes[name] = value
            if name == "status":
                req.status_changed_at = func.now()  # starts the "Waiting on us" clock again
    if changes:
        session.flush()
        activity.record(session, workspace_id, actor, action, "feature_request", req.id,
                        {"title": req.title, **changes})
    return req


def set_portal_visible(session: Session, workspace_id: int, actor: str, request_id: int, visible: bool) -> FeatureRequest:
    """Admin only (checked by the route). Never reachable from MCP."""
    req = get_request(session, workspace_id, request_id)
    if req.portal_visible != visible:
        req.portal_visible = visible
        session.flush()
        activity.record(session, workspace_id, actor, "show_in_portal" if visible else "hide_from_portal",
                        "feature_request", req.id, {"title": req.title})
    return req


def push_all_candidates(rows: list[RequestRow]) -> list[FeatureRequest]:
    """Requests in a filtered list that Push all would make visible:
    status other than "new", and not visible yet."""
    return [row.request for row in rows if row.request.status != "new" and not row.request.portal_visible]


def push_all_to_portal(session: Session, workspace_id: int, actor: str, status: str | None = None,
                       query: str | None = None) -> int:
    """Make visible every request in the filtered list whose status is not "new"."""
    targets = push_all_candidates(list_requests(session, workspace_id, status, query))
    for req in targets:
        set_portal_visible(session, workspace_id, actor, req.id, True)
    return len(targets)


def merge_requests(session: Session, workspace_id: int, actor: str, source_id: int, target_id: int) -> FeatureRequest:
    """Merge one request into another: its evidence moves to the target, and it
    is marked merged (and hidden from the portal)."""
    if source_id == target_id:
        raise ServiceError("Pick a different request to merge into.")
    source = get_request(session, workspace_id, source_id)
    target = follow_merge(session, workspace_id, get_request(session, workspace_id, target_id))
    if target.id == source.id:
        raise ServiceError("That request is already merged into this one.")
    moved = add_evidence(session, workspace_id, actor, target, sorted(evidence_ids(session, source.id)),
                         "merge_requests")
    source.merged_into_id = target.id
    source.portal_visible = False
    if source.first_mentioned_at < target.first_mentioned_at:
        target.first_mentioned_at = source.first_mentioned_at
    session.flush()
    activity.record(session, workspace_id, actor, "merge_requests", "feature_request", target.id,
                    {"merged": source.title, "into": target.title, "moved_signal_ids": moved})
    return target


# ---- Customer portal -------------------------------------------------------------


@dataclass(frozen=True)
class PortalItem:
    """Everything a customer may see about a request, and nothing more:
    no quotes, summaries, other accounts, signals, people or tasks."""

    title: str
    status: str
    note: str | None
    raised_at: object  # datetime: when this customer's account first raised it


def portal_requests(session: Session, workspace_id: int, account_id: int) -> list[PortalItem]:
    """Requests a customer may see: portal_visible, not merged, and at least
    one evidence signal from the customer's own account (spec rule 4)."""
    stmt = (
        select(FeatureRequest, func.min(Source.occurred_at))
        .join(RequestEvidence, RequestEvidence.request_id == FeatureRequest.id)
        .join(Signal, Signal.id == RequestEvidence.signal_id)
        .join(Source, Source.id == Signal.source_id)
        .where(FeatureRequest.workspace_id == workspace_id,
               RequestEvidence.workspace_id == workspace_id,
               FeatureRequest.portal_visible.is_(True),
               FeatureRequest.merged_into_id.is_(None),
               Signal.account_id == account_id)
        .group_by(FeatureRequest.id)
        .order_by(func.min(Source.occurred_at).desc())
    )
    return [PortalItem(title=req.portal_title or req.title, status=req.status, note=req.portal_note,
                       raised_at=raised_at)
            for req, raised_at in session.execute(stmt)]
