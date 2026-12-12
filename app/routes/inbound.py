"""POST /inbound/<workspace inbound token>: a mail forwarder or Zapier posts an
email as JSON {from, subject, text, received_at}; it lands in that workspace's
Inbox for Claude to process. Unknown tokens get 401. Bodies are capped at 200 KB.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import db
from app.services import ServiceError, inbox, quotes

router = APIRouter()

MAX_REQUEST_BYTES = quotes.MAX_BODY_CHARS + 20_000  # the text plus a little JSON around it


def error(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"error": detail}, status_code=status)


def parse_received(value) -> datetime | None:
    if not value:
        return None
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


@router.post("/inbound/{token}")
async def inbound_email(token: str, request: Request, session: Session = Depends(db.get_session)):
    ws = inbox.workspace_for_token(session, token)
    if ws is None:
        return error(401, "Unknown inbound token.")
    if int(request.headers.get("content-length") or 0) > MAX_REQUEST_BYTES:
        return error(413, "Body is over 200 KB.")
    try:
        payload = await request.json()
    except ValueError:
        return error(400, "Send JSON: {from, subject, text, received_at}.")
    if not isinstance(payload, dict):
        return error(400, "Send JSON: {from, subject, text, received_at}.")
    text = str(payload.get("text") or "")
    if len(text.encode("utf-8")) > quotes.MAX_BODY_CHARS:
        return error(413, "Body is over 200 KB.")
    try:
        item = inbox.add_inbound_email(session, ws.id, str(payload.get("from") or ""),
                                       str(payload.get("subject") or ""), text,
                                       parse_received(payload.get("received_at")))
    except ServiceError as exc:
        return error(400, str(exc))
    session.commit()
    return JSONResponse({"id": item.id, "status": item.status, "account_id": item.account_id}, status_code=201)
