"""
Agentic builds over the API (D-482): the six-role pipeline of agents/agentic, started by a signed-in owner.

    POST /agentic/runs              start a build (or change an existing project of yours); returns its run id
    GET  /agentic/runs/{id}         where the run stands, and its log events after ?after=<seq>
    GET  /agentic/runs/{id}/zip     the built site as a zip

The same sign-in, daily limits and spend cap as the main flow. Builds run AGENTIC_BUILDS_AT_ONCE at a time (default
one); the rest wait in line in the order they came. Every event is written to `run_events` and every model call to
`llm_calls`.

shortcut: run states are kept in memory, so a restart forgets runs in flight (their events stay in the database);
          move the state to a table when more than one server process runs.
shortcut: no pauses over the API (questions off, plan approved automatically) and the client polls for events;
          compile the graph with the checkpointer and stream when the studio gets a page for this flow.
"""
import asyncio
import io
import os
import re
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from agents import gateway
from agents.agentic.config import AgenticConfig, single_agent
from agents.agentic.run import run_project
from agents.agentic.sandbox import PROJECTS, open_sandbox
from backend.core.config import settings
from backend.core.deps import get_current_user_id, get_verified_user_id
from backend.db.session import app_sessionmaker, get_session
from backend.services import call_records, limits, run_events

router = APIRouter(prefix="/agentic", tags=["agentic"])
_QUEUE = ThreadPoolExecutor(max_workers=int(os.getenv("AGENTIC_BUILDS_AT_ONCE", "1")), thread_name_prefix="agentic")
_RUNS: dict[str, dict] = {}
SANDBOX = os.getenv("AGENTIC_SANDBOX", "docker")          # "local" only on a developer's own machine


class StartRun(BaseModel):
    message: str = Field(min_length=3, max_length=8000)
    project: str | None = Field(default=None, max_length=80)
    mode: Literal["full", "single-agent"] = "full"


def _owned(project: str, user_id: uuid.UUID) -> bool:
    """A project name starts with its owner's id, so nobody can name their way into another owner's folder."""
    return bool(re.fullmatch(rf"u{user_id.hex}-[a-z0-9]{{1,20}}", project))


def _config(mode: str) -> AgenticConfig:
    config = single_agent() if mode == "single-agent" else AgenticConfig()
    config.sandbox, config.approve = SANDBOX, "auto"
    config.agents.questions = False
    return config


def _work(run_id: str, body: StartRun, project: str, config: AgenticConfig, events, calls) -> None:
    run = _RUNS[run_id]
    run["status"] = "running"
    try:
        with gateway.recording(calls):
            run["result"] = run_project(body.message, config, project, run_id, events)
        run["status"] = run["result"]["status"] or "failed"
    except Exception as error:                              # the owner sees a failed run, never a hanging one
        run.update(status="failed", result={"failure": f"The build stopped: {type(error).__name__}"})
        events({"run_id": run_id, "seq": 100000, "role": "run", "kind": "crashed", "name": type(error).__name__,
                "ok": False, "at": datetime.now(timezone.utc).isoformat(), "elapsed_s": 0,
                "payload": {"error": str(error)[:500]}})


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_run(body: StartRun, http: Request, user_id: uuid.UUID = Depends(get_verified_user_id),
                    session: AsyncSession = Depends(get_session)):
    run_id = uuid.uuid4().hex[:12]
    project = body.project or f"u{user_id.hex}-{run_id}"
    if not _owned(project, user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    if body.project and not (PROJECTS / project / "package.json").is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    if any(r["project"] == project and r["status"] in ("queued", "running") for r in _RUNS.values()):
        raise HTTPException(status.HTTP_409_CONFLICT, "This project is already being built.")
    if settings.FORGE_SPEND_CAP_USD and await call_records.total_cost(session) >= settings.FORGE_SPEND_CAP_USD:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail={
            "code": "budget_used_up", "message": "The test budget for FORGE is used up, so no new websites can be started."})
    try:
        await limits.take(session, (f"requests:user:{user_id}", settings.LIMIT_REQUESTS_PER_USER_DAY, limits.DAY),
                          ("requests:all", settings.LIMIT_REQUESTS_PER_DAY, limits.DAY))
    except limits.RateLimited as error:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "You have reached today's limit of builds.",
                            headers={"Retry-After": str(error.retry_after_s)})
    maker = getattr(http.app.state, "agentic_sessionmaker", None) or app_sessionmaker()
    events = run_events.RunEventWriter(maker, run_id, project, user_id)
    calls = call_records.CallRecorder(maker, run_id, None, user_id)
    waiting = sum(r["status"] == "queued" for r in _RUNS.values())
    _RUNS[run_id] = {"user": user_id, "project": project, "status": "queued", "result": None}
    _QUEUE.submit(_work, run_id, body, project, _config(body.mode), events, calls)
    return {"run_id": run_id, "project": project, "status": "queued", "ahead_in_line": waiting}


def _mine(run_id: str, user_id: uuid.UUID) -> dict:
    run = _RUNS.get(run_id)
    if not run or run["user"] != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found.")
    return run


@router.get("/runs/{run_id}")
async def get_run(run_id: str, after: int = 0, user_id: uuid.UUID = Depends(get_current_user_id),
                  session: AsyncSession = Depends(get_session)):
    events = await run_events.events_of(session, run_id, user_id, after)
    run = _RUNS.get(run_id)
    if run and run["user"] == user_id:
        return {"run_id": run_id, "project": run["project"], "status": run["status"], "result": run["result"],
                "events": events}
    if not events and not after:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found.")
    return {"run_id": run_id, "status": "unknown", "result": None, "events": events}     # a run from before a restart


@router.get("/runs/{run_id}/zip")
async def run_zip(run_id: str, user_id: uuid.UUID = Depends(get_current_user_id)):
    run = _mine(run_id, user_id)
    if run["status"] != "done":
        raise HTTPException(status.HTTP_409_CONFLICT, "The site is not built yet.")

    def pack() -> bytes:
        box = open_sandbox("local", run["project"])          # only reads the project folder; nothing is started
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for rel in box.list_files():                     # what git tracks: no packages, no build output
                archive.write(box.path(rel), rel)
        return out.getvalue()
    return Response(await asyncio.to_thread(pack), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{run["project"]}.zip"'})
