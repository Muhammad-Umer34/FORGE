"""
Previews (plan: "a separate preview domain"). A second small server answers on its own port and serves each
project's built site at p-<project>.<preview domain>. That address is a different site from the studio, so a
generated page is never sent the studio's sign-in cookie and cannot call its API.

It serves the built files in dist/, so there is nothing to start or stop per project: an idle preview costs nothing,
and a project whose dist/ is gone is built again from its folder on the next visit.

A site that is not live yet saves its data here too: the same address answers as its Supabase project would (lib/backend/previews.py).

shortcut: static files served by this process. On the demo server, previews run in containers behind Traefik
          (infra/docker-compose.yml), which this replaces only for local use.
"""
import logging
import mimetypes
import re
import threading

import psycopg
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from lib import db, settings
from lib.backend import previews
from lib.backend.provider import BackendError

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
_HOST = re.compile(r"^p-([a-z0-9][a-z0-9_-]{0,62})\.", re.I)
_building = threading.Lock()
MAX_BODY = 1_000_000                  # bytes in one request to a preview's database
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")

_PAGE = ("<!doctype html><meta charset=utf-8><title>Preview</title><body style=\"font-family:system-ui;display:grid;"
         "place-items:center;height:100vh;margin:0;color:#555\"><p>{}</p>")


def _rebuild(project_id: str) -> bool:
    """Build dist/ again from the project's folder (it was cleaned away). One at a time."""
    from lib.sandbox.sandbox import open_sandbox
    with _building:
        sandbox = open_sandbox("local", project_id)
        sandbox.database = previews.values(project_id)
        try:
            return sandbox.exec(["npm", "run", "build"], timeout=300).ok
        finally:
            sandbox.stop()


def _project(request: Request) -> dict | None:
    match = _HOST.match(request.headers.get("host", ""))
    return match and db.one("SELECT id, built FROM projects WHERE id = ?", match.group(1).lower())


async def data(request: Request):
    """The preview's own database. Same address as its pages, so no other website may call it from a browser."""
    def refuse(status: int, message: str) -> JSONResponse:
        return JSONResponse({"message": message}, status)
    project = await run_in_threadpool(_project, request)
    if not project or not await run_in_threadpool(previews.uses, project["id"]):
        return refuse(404, "There is no preview database at this address.")
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > MAX_BODY:
            return refuse(413, "This is too much data for the preview.")
    address = request.scope["raw_path"].split(b"?")[0].decode("latin-1") + (f"?{request.url.query}" if request.url.query else "")
    try:
        status, headers, content = await run_in_threadpool(previews.answer, project["id"], request.method, address, dict(request.headers), body)
    except (BackendError, psycopg.Error):
        logging.getLogger("builder.preview").exception("the preview database of %s did not open", project["id"])
        return refuse(503, "The preview's database is not available right now.")
    return Response(content, status, headers)


for _service in ("rest", "auth", "storage", "functions", "realtime"):
    app.add_api_route(f"/{_service}/v1/{{path:path}}", data, methods=["GET", "HEAD", "POST", "PATCH", "PUT", "DELETE"])


@app.get("/{path:path}")
def serve(path: str, request: Request):
    project = _project(request)
    if not project:
        return HTMLResponse(_PAGE.format("There is no preview at this address."), 404)
    if not project["built"]:
        return HTMLResponse(_PAGE.format("This site is not built yet."), 404)
    dist = (settings.PROJECTS / project["id"] / "dist").resolve()
    if not (dist / "index.html").is_file() and not _rebuild(project["id"]):
        return HTMLResponse(_PAGE.format("The preview could not be built."), 500)
    target = (dist / path).resolve()
    if dist not in target.parents and target != dist:
        return Response(status_code=404)
    if target.is_file():
        return FileResponse(target, headers={"Cache-Control": "no-cache"})
    if "." in path.rsplit("/", 1)[-1]:                       # a missing file, not a page of the site
        return Response(status_code=404)
    return FileResponse(dist / "index.html", headers={"Cache-Control": "no-store"})
