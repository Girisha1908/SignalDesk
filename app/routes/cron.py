"""POST /cron/digest/<token>: send this week's Monday digest.

Called by the GitHub Actions workflow .github/workflows/monday-digest.yml every
Monday at 09:00 IST. The token is the workspace's inbound token
(DEMO_INBOUND_TOKEN for the demo), checked by hash like POST /inbound/<token>;
an unknown token gets 401. Calling it twice in the same week sends nothing new.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import db
from app.services import ServiceError, digest, inbox, outbox

router = APIRouter()


@router.post("/cron/digest/{token}")
def cron_digest(token: str, background: BackgroundTasks, session: Session = Depends(db.get_session)):
    ws = inbox.workspace_for_token(session, token)
    if ws is None:
        return JSONResponse({"error": "Unknown token."}, status_code=401)
    week = digest.week_of(datetime.now(timezone.utc)).isoformat()
    try:
        ids = digest.queue(session, ws.id, "system")
    except ServiceError as exc:  # everyone already has this week's digest
        return JSONResponse({"week": week, "queued": 0, "message": str(exc)})
    session.commit()
    background.add_task(outbox.send_queued, ids)
    return JSONResponse({"week": week, "queued": len(ids)})
