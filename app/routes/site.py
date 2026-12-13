"""The public website at / : what SignalDesk does, and where to log in.

The page holds no secrets: no MCP key or connector URL, no inbound token and
no passwords (tests/test_site.py checks). Evaluators get those from the
submission. /samples/<name> serves the three sample inputs as plain text, and
/samples.zip downloads all three.
"""

import io
import zipfile
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

from app import config
from app.services import NotFound
from app.views import templates

router = APIRouter()

SAMPLES_DIR = Path(__file__).resolve().parents[2] / "samples"
SAMPLES = ("call_note.txt", "transcript.txt", "email.txt")


@router.get("/")
def home(request: Request):
    # SUPPORT_EMAIL is a public contact address, not a secret.
    return templates.TemplateResponse(request, "site/home.html", {"support_email": config.SUPPORT_EMAIL})


@router.get("/samples/{name}")
def sample(name: str):
    """One of the three demo inputs, as plain text (no other files)."""
    if name not in SAMPLES:
        raise NotFound("No such sample.")
    return PlainTextResponse((SAMPLES_DIR / name).read_text(encoding="utf-8"))


@router.get("/samples.zip")
def samples_zip():
    """The three sample inputs in one zip ("Download sample files")."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in SAMPLES:
            zf.writestr(name, (SAMPLES_DIR / name).read_text(encoding="utf-8"))
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="signaldesk-samples.zip"'})
