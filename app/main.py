"""The one SignalDesk service.

Routes:
- /mcp and /mcp/k/<key>: the MCP server (app/mcp_server.py), behind key auth.
- /app/...: the team web app (app/routes/team.py, app/routes/htmx.py).
- /portal/...: the customer portal (app/routes/portal.py).
- /inbound/<token>: emails posted in by a forwarder land in the Inbox.
- /: the public website (app/routes/site.py), /samples/<name> for the demo inputs.
- /healthz: health check.

The /mcp paths are dispatched before FastAPI routing so that "/mcp" works
exactly, with no trailing-slash redirect (Claude's connector posts to it).
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app import config
from app.auth import Forbidden, LoginRequired
from app.mcp_server import mcp, mcp_asgi
from app.routes import cron, htmx, inbound, portal, site, team
from app.services import NotFound, ServiceError
from app.views import templates


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # A mounted MCP app's own lifespan never runs, so start its session
    # manager here (MCP Python SDK v2 docs, "Mounting").
    async with mcp.session_manager.run():
        yield


if not config.SECRET_KEY:
    raise RuntimeError("SECRET_KEY is not set. Add a random 32+ character value to .env.")

web = FastAPI(title="SignalDesk", lifespan=lifespan)
# Signed cookie holding only the user id. SameSite=lax stops other sites from
# sending it with cross-site POSTs; https_only follows BASE_URL.
web.add_middleware(SessionMiddleware, secret_key=config.SECRET_KEY, same_site="lax",
                   https_only=config.BASE_URL.startswith("https://"), max_age=60 * 60 * 24 * 7)
web.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
web.include_router(team.router)
web.include_router(htmx.router)
web.include_router(portal.router)
web.include_router(inbound.router)
web.include_router(cron.router)
web.include_router(site.router)


@web.get("/healthz")
def healthz() -> dict:
    """Health check for Render and uptime pingers. Touches no database."""
    return {"ok": True}


# ---- Errors -----------------------------------------------------------------


def is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


@web.exception_handler(LoginRequired)
def on_login_required(request: Request, exc: LoginRequired):
    if is_htmx(request):
        return PlainTextResponse("Your session ended. Reload the page and log in.", status_code=401,
                                 headers={"HX-Redirect": exc.login_path})
    return RedirectResponse(exc.login_path, status_code=303)


@web.exception_handler(Forbidden)
def on_forbidden(request: Request, exc: Forbidden):
    if is_htmx(request):
        return PlainTextResponse("You don't have permission to do that.", status_code=403)
    return templates.TemplateResponse(request, "error.html", {
        "status": 403, "title": "This page isn't for you",
        "message": "You don't have permission to see this page.",
        "link": exc.link, "link_text": exc.link_text}, status_code=403)


@web.exception_handler(NotFound)
def on_not_found(request: Request, exc: NotFound):
    if is_htmx(request):
        return PlainTextResponse(str(exc), status_code=404)
    return templates.TemplateResponse(request, "error.html", {
        "status": 404, "title": "Not found", "message": str(exc), "link": "/app", "link_text": "Back to Overview"},
        status_code=404)


@web.exception_handler(ServiceError)
def on_service_error(request: Request, exc: ServiceError):
    """A fixable problem (bad input). HTMX shows the text as a toast."""
    return PlainTextResponse(str(exc), status_code=400)


# ---- ASGI entry point ----------------------------------------------------------


def is_mcp_path(path: str) -> bool:
    return path == "/mcp" or path.startswith("/mcp/")


async def app(scope, receive, send):
    """/mcp... goes to the MCP server, everything else (including lifespan
    events) to FastAPI."""
    if scope["type"] == "http" and is_mcp_path(scope["path"]):
        await mcp_asgi(scope, receive, send)
        return
    await web(scope, receive, send)
