# D:\FYP\FORGE-1\backend\routes\requests.py
"""
Website-request API (v6 Section 18, D-130). Starts a FORGE run, returns its pending question or
confirmation screen, and resumes it with the user's answer. One run = one LangGraph thread
(thread id = request id); paused runs live in the checkpointer opened in main.py.

Every request belongs to a project of the signed-in, verified user (D-179, D-188): the routes live under
/api/projects/{project_id}/requests, and each one first checks that the request is in that project
and the project is the user's - otherwise 404, before the agent graph is touched. The API layer
records each request and its latest status in the database; agents never do (D-133).

Persistence: every step is saved before the next starts. A run that stops mid-way (crash, model outage) is
"paused" and continues from its last saved step through /resume; only the step that was cut off runs again.
"""
import asyncio
import json
import logging
import uuid
from contextlib import nullcontext
from datetime import datetime, timezone

import psycopg
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from langgraph.types import Command
from psycopg_pool import PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession

from agents import file_store, gateway, logo_colours, preview, tracing

from agents.orchestrator.graph import BUILD_NODES
from agents.catalogue import load_catalogue
from agents.clarification import slots
from agents.clarification.prompts import PROMPT_VERSIONS
from agents.gateway import model_for, provider
from agents.planning.nodes import plan_view
from agents.state import STATE_VERSION, AgentArtifacts, Limits, Question, RequestInfo, RunConfig, initial_state
from backend.core.config import settings
from backend.core.deps import get_verified_user_id
from backend.db.session import app_sessionmaker, get_session
from backend.models.requests import (
    ChatAnswer, ConfirmationDecision, CreateRequest, PlanDecision, RequestEnvelope, RequestSummary, UserAnswer,
)
from backend.services import call_records, limits, progress_log
from backend.services import requests as service

router = APIRouter(prefix="/api/projects/{project_id}/requests", tags=["Requests"])
logger = logging.getLogger(__name__)

_PAUSED = "FORGE stopped before finishing. Your progress is saved, so you can continue where you left off."
_GONE = "This request can no longer be continued. Please start a new one."
_UPDATED = "FORGE was updated since this request stopped. Please start it again."
_SCREENS = {"question": "needs_clarification", "chat": "needs_clarification", "confirmation": "awaiting_confirmation",
            "plan_approval": "awaiting_plan_approval"}
# Statuses whose run has ended but still holds the project's website, so Start over may cancel them.
_FINISHED_WEBSITE = ("complete", "planned", "built")
_WORKING = "FORGE is still working on this request."


def _config(request_id: str) -> dict:
    return {"configurable": {"thread_id": request_id}}


def _run_config() -> RunConfig:
    cat = load_catalogue()
    return RunConfig(
        limits=Limits(chat_agent=settings.FORGE_CHAT_AGENT),          # D-316: the chat or the old questions
        model_per_task={task: f"{provider()}/{model_for(task)}"
                        for task in ("clarification", "clarification_chat", "planning", "planning_fix")},
        catalogue_version=cat.version,
        catalogue_hash=cat.catalogue_hash,
        unsupported_list_hash=cat.unsupported_list_hash,
        baselines_hash=cat.baselines_hash,
        prompt_versions={f"clarification.{k}": v for k, v in PROMPT_VERSIONS.items()},
        preview=settings.FORGE_PREVIEW,
        build_gate=settings.FORGE_BUILD_GATE,
        database=settings.FORGE_DATABASE,
    )


_PART_WORDS = {"database": "setting up where your site keeps its orders and bookings",
               "backend": "connecting your forms to that storage",
               "frontend": "putting the pages of your site together"}


def build_outcome(values: dict) -> dict | None:
    """How the build ended, read from the saved run (D-298): None when no build has finished, else
    {"status": "done" | "failed", "reason": plain words, with no file names or error codes}. A finished build is
    never reported as ready unless the Integration Agent said so."""
    artifacts = values.get("artifacts") or {}
    final = artifacts.get("integration")
    if final is None or final.status not in ("done", "failed"):
        return None
    front = artifacts.get("frontend")
    # D-309: each part made for this site (custom or changed for it), built or not finished; only when there are some
    parts = {"parts": [p.model_dump() for p in front.parts]} if front is not None and getattr(front, "parts", None) else {}
    if final.status == "done":
        return {"status": "done", "reason": "", **parts}
    broken = [_PART_WORDS[a] for a in ("database", "backend", "frontend") if a in artifacts and artifacts[a].status == "failed"]
    reason = (f"The step of {' and '.join(broken)} did not finish." if broken
              else "The parts of your site did not fit together.")
    return {"status": "failed", "reason": reason + " This is a problem on our side, not something you did.", **parts}


def _envelope(request_id: str, values: dict, interrupts) -> RequestEnvelope:
    if interrupts:
        payload = interrupts[0].value
        return RequestEnvelope(request_id=request_id, status=_SCREENS[payload.get("type")], data=payload)

    c, p = values["clarification"], values.get("planning")
    if c.status == "done" and p and p.status == "done":
        view = plan_view(values["plan"], p, values["run_config"].limits)
        outcome = build_outcome(values)
        if outcome:
            view["build"] = outcome     # D-400: a finished site (done or failed) is "built", no longer "planned"
            return RequestEnvelope(request_id=request_id, status="built", data=view)
        return RequestEnvelope(request_id=request_id, status="planned", data=view)
    if c.status == "done" and p and p.status == "cancelled":
        return RequestEnvelope(request_id=request_id, status="cancelled")
    if c.status == "done" and p and p.status == "failed":
        return RequestEnvelope(request_id=request_id, status="failed", data={
            "category": "system", "message": p.failure.message if p.failure else "The site could not be planned.",
            "missing": [], "can_retry_plan": True})      # D-327: planning again needs no new chat
    if c.status == "done":     # runs that finished before planning existed keep their brief
        brief = values["brief"]
        return RequestEnvelope(request_id=request_id, status="complete", data={
            "requirement": brief.model_dump(mode="json", exclude={"test_cases"}),
            "test_cases": [t.model_dump(mode="json") for t in brief.test_cases],
        })
    if c.status == "out_of_scope" and c.out_of_scope:
        return RequestEnvelope(request_id=request_id, status="out_of_scope", data=c.out_of_scope.model_dump())
    if c.status == "replied" and c.reply:
        return RequestEnvelope(request_id=request_id, status="reply", data=c.reply.model_dump())
    if c.status == "cancelled":
        return RequestEnvelope(request_id=request_id, status="cancelled")
    failure = c.failure
    return RequestEnvelope(request_id=request_id, status="failed", data={
        "category": failure.category if failure else "system",
        "message": failure.message if failure else "The request could not be completed.",
        "missing": failure.missing if failure else [],
    })


def _message(request_id: str, status_: str, message: str) -> RequestEnvelope:
    data = {"message": message}
    if status_ == "failed":
        data |= {"category": "system", "missing": []}
    return RequestEnvelope(request_id=request_id, status=status_, data=data)


async def _run(app, request_id: str, graph_input, durability: str = "sync") -> RequestEnvelope:
    """Run the graph until it waits for the user or ends. Callers hold `one_step_at_a_time`. `durability` "exit"
    saves once, when the run pauses: for a question answer, whose few quick steps would otherwise cost about 40 round
    trips to the database (12 s); a crash then only asks the same question again (D-262)."""
    graph = app.state.forge_graph
    if request_id not in progress:
        progress_log.fresh(request_id)
    recorder = await _call_recorder(app, request_id)
    try:   # "sync": each step is saved before the next one starts, so a crash loses at most the current step
        with gateway.recording(recorder) if recorder else nullcontext():   # every model call to llm_calls (D-273)
            async for chunk in graph.astream(graph_input, tracing.run_config(request_id, ("studio",)),
                                             durability=durability, stream_mode="custom", subgraphs=True):
                # subgraphs=True: the chat's "FORGE is checking" lines are written inside the clarification subgraph
                # (D-316); each chunk is then (where it came from, the line)
                progress_log.add(request_id, chunk[1] if isinstance(chunk, tuple) else chunk)   # D-233, D-404
    except Exception as error:   # a bug or an outage, never the user's fault
        logger.exception("Run %s stopped", request_id)
        state, _ = await service.run_state(graph, request_id, count_running=False)
        if state == "paused":
            return _message(request_id, "paused", _PAUSED)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                            "FORGE had a technical problem. Your request was fine. Please try again.") from error
    finally:
        progress_log.ended(request_id)
        if recorder:
            await recorder.flush()                   # the step's rows are saved before its answer is sent
    snapshot = await graph.aget_state(_config(request_id))
    return _envelope(request_id, snapshot.values, snapshot.interrupts)


async def _call_recorder(app, request_id: str) -> call_records.CallRecorder | None:
    """Writes the run's model calls (D-273). Uses the app's own database; tests may set app.state.call_sessionmaker.
    None when there is no database (then the run works as before, without records)."""
    maker = getattr(app.state, "call_sessionmaker", None) or (app_sessionmaker() if settings.SUPABASE_DB_URL else None)
    return await call_records.recorder_for(maker, request_id) if maker else None


async def _current(graph, session: AsyncSession, request_id: str, count_running: bool = True) -> RequestEnvelope:
    """What the user should see now, read from the saved run."""
    state, snapshot = await service.run_state(graph, request_id, count_running)
    if state == "missing" and count_running and request_id in service.running_ids():
        state = "working"                                # a background start that has saved nothing yet
    if state == "working" and _working_as.get(request_id):
        return _message(request_id, _working_as[request_id], _WORKING)   # "planning" while the plan is made
    if state == "missing":
        if await service.stored_status(session, request_id) == "cancelled":
            return RequestEnvelope(request_id=request_id, status="cancelled")
        return _message(request_id, "failed", _GONE)
    if state == "paused":
        return _message(request_id, "paused", _PAUSED)
    if state == "working":
        return _message(request_id, "processing", _WORKING)
    return _envelope(request_id, snapshot.values, snapshot.interrupts)


async def repair_statuses(graph, session: AsyncSession, app=None) -> None:
    """At start-up: requests left on "processing" by a crash get their real state (usually paused); a build that was
    cut off is started again in the background (pass `app` for that)."""
    for request_id in await service.processing_request_ids(session):
        envelope = await _current(graph, session, request_id, count_running=False)
        snapshot = await graph.aget_state(_config(request_id))
        if envelope.status == "paused" and app is not None and BUILD_NODES & set(snapshot.next):
            held = service.one_step_at_a_time(request_id)        # a build cut off by a restart goes on (D-233)
            await held.__aenter__()
            start_in_background(app, request_id, None, held)
            logger.info("Request %s: build resumed after a restart", request_id)
            continue
        await service.sync_status(session, request_id, envelope.status)
        logger.info("Request %s was left processing; now %s", request_id, envelope.status)


async def _owned_request(project_id: uuid.UUID, request_id: str, user_id: uuid.UUID = Depends(get_verified_user_id),
                         session: AsyncSession = Depends(get_session)) -> str:
    """The request id, once it is known to be in this project of the signed-in user."""
    try:
        await service.require_request(session, user_id, project_id, request_id)
    except service.RequestNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown request id")
    return request_id


async def _record(app, session: AsyncSession, envelope: RequestEnvelope) -> RequestEnvelope:
    """Save the outcome. A greeting or question about FORGE (status 'reply') is not kept at all."""
    checkpointer = app.state.forge_graph.checkpointer
    if envelope.status == "reply":
        await service.forget_request(session, envelope.request_id)
        await service.delete_runs(checkpointer, [envelope.request_id])
    elif not await service.record_status(session, envelope.request_id, envelope.status):
        await service.delete_runs(checkpointer, [envelope.request_id])  # project deleted during the run
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This project was deleted.")
    return envelope


def _limited(error: limits.RateLimited, message: str) -> HTTPException:
    minutes = max(1, round(error.retry_after_s / 60))
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"{message} Please try again in about {minutes} minute(s).",
                         headers={"Retry-After": str(error.retry_after_s)})


_STILL_WORKING = "FORGE is still working on your last step. Please wait for it to finish."
_BUILDING = "FORGE is building your site."
_READING = "FORGE is reading your request."
_PLANNING = "FORGE is planning your site."

# Progress lines of each request's latest run, read by GET .../events (D-233). In memory: a run belongs to this one
# server process (see services.requests.one_step_at_a_time); a restarted build starts a fresh list.
progress = progress_log.progress            # request id -> its progress lines (backend/services/progress_log.py)
_background: set[asyncio.Task] = set()      # keeps running build tasks referenced until they end


async def _thumbnail(request_id: str) -> None:
    """After a build, a picture of the site's home page for the projects list (D-270). Never fails the build."""
    from sqlalchemy import select

    from agents import thumbnail
    from backend.db.tables import WebsiteRequest
    from backend.routes.business_details import save_thumbnail
    from backend.services import storage
    live = preview.get(request_id)
    if not live or storage.active() is None:
        return
    try:
        picture = await asyncio.to_thread(thumbnail.capture, getattr(live, "local_url", None) or live.url)   # D-339
        async with app_sessionmaker()() as session:
            project_id = await session.scalar(select(WebsiteRequest.project_id).where(WebsiteRequest.id == request_id))
            if project_id:
                await save_thumbnail(session, project_id, picture)
    except Exception:                                    # a missing browser or a slow page: just no picture
        logger.warning("No thumbnail for %s", request_id, exc_info=True)


_working_as: dict[str, str] = {}             # request id -> the status a GET shows while its background step runs


def start_in_background(app, request_id: str, graph_input, held, working_as: str = "processing",
                        durability: str = "sync", built: bool = True) -> None:
    """Run the rest of the graph without the HTTP request waiting (the build can outlast the proxy's 180 s, D-181;
    planning and the first chat turn too, D-404). `held` is the request's one-step lock, already taken by the caller
    and released when the run ends. `built`: a build ran, so a thumbnail of the site is taken afterwards."""
    progress_log.fresh(request_id)
    _working_as[request_id] = working_as

    async def go() -> None:
        try:
            envelope = await _run(app, request_id, graph_input, durability)
            async with app_sessionmaker()() as session:
                await _record(app, session, envelope)
        except Exception:   # _run already turned outages into "paused"; anything else is logged, the run stays saved
            logger.exception("Background run %s stopped", request_id)
        finally:
            _working_as.pop(request_id, None)
            await held.__aexit__(None, None, None)
            progress_log.ended(request_id)
        if built:
            await _thumbnail(request_id)

    task = asyncio.create_task(go())
    _background.add(task)
    task.add_done_callback(_background.discard)


async def _pending(http: Request, request_id: str, expected: str) -> dict:
    snapshot = await http.app.state.forge_graph.aget_state(_config(request_id))
    if not snapshot.values:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown request id")
    payload = snapshot.interrupts[0].value if snapshot.interrupts else None
    if not payload or payload.get("type") != expected:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This request is not waiting for a {expected}")
    return payload


@router.get("", response_model=list[RequestSummary])
async def list_requests(project_id: uuid.UUID, user_id: uuid.UUID = Depends(get_verified_user_id),
                        session: AsyncSession = Depends(get_session)):
    try:
        return await service.list_requests(session, user_id, project_id)
    except service.ProjectNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")


@router.post("", response_model=RequestEnvelope)
async def create_request(project_id: uuid.UUID, body: CreateRequest, http: Request,
                         user_id: uuid.UUID = Depends(get_verified_user_id), session: AsyncSession = Depends(get_session)):
    request_id = f"req_{uuid.uuid4().hex[:12]}"
    if settings.FORGE_SPEND_CAP_USD and await call_records.total_cost(session) >= settings.FORGE_SPEND_CAP_USD:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail={
            "code": "budget_used_up", "message": "The test budget for FORGE is used up, so no new websites can be started. Thank you for trying it."})
    rules = ((f"requests:user:{user_id}", settings.LIMIT_REQUESTS_PER_USER_DAY, limits.DAY),
             ("requests:all", settings.LIMIT_REQUESTS_PER_DAY, limits.DAY))
    if str(user_id) in settings.LIMIT_EXEMPT_USER_IDS:
        rules = rules[1:]
    try:  # every request runs the model, so it is limited per user and for the whole app (D-191)
        await limits.take(session, *rules)
    except limits.RateLimited as error:
        raise _limited(error, "You have reached today's limit of website requests.")
    try:
        await service.start_request(session, user_id, project_id, request_id, body.prompt)
    except service.ProjectNotFound:
        await limits.give_back(session, *rules)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    except service.WebsiteInProgress:
        await limits.give_back(session, *rules)
        raise HTTPException(status.HTTP_409_CONFLICT, detail={
            "code": "website_in_progress",
            "message": "This project already has a website in progress. Continue it, or use Start over first. "
                       "Building a different website? Create a new project.",
        })
    state = initial_state(
        RequestInfo(request_id=request_id, user_id=str(user_id), project_id=str(project_id),
                    prompt=body.prompt, created_at=datetime.now(timezone.utc)),
        config=_run_config(),
    )
    if settings.FORGE_ASYNC_STEPS:                         # answers at once; the studio follows .../events (D-404)
        held = service.one_step_at_a_time(request_id)
        await held.__aenter__()
        try:                                               # the status is saved first, so the run's own end comes last
            envelope = await _record(http.app, session, _message(request_id, "processing", _READING))
        except BaseException:
            await held.__aexit__(None, None, None)
            raise
        start_in_background(http.app, request_id, state, held, built=False)
        return envelope
    try:
        async with service.one_step_at_a_time(request_id):   # so a GET meanwhile says "working"
            envelope = await _run(http.app, request_id, state)
    except HTTPException:  # nothing could be saved: not left at "processing", not counted
        await service.record_status(session, request_id, "failed")
        await limits.give_back(session, *rules)
        raise
    return await _record(http.app, session, envelope)


@router.get("/{request_id}", response_model=RequestEnvelope)
async def get_request(http: Request, request_id: str = Depends(_owned_request),
                      session: AsyncSession = Depends(get_session)):
    envelope = await _current(http.app.state.forge_graph, session, request_id)
    if envelope.status != "processing":
        await service.sync_status(session, request_id, envelope.status)   # keep the list's badge truthful
    return envelope


@router.post("/{request_id}/resume", response_model=RequestEnvelope)
async def resume_request(http: Request, request_id: str = Depends(_owned_request),
                         session: AsyncSession = Depends(get_session)):
    """Continue a paused run from its last saved step. Only the step that was cut off runs again."""
    graph = http.app.state.forge_graph
    try:
        async with service.one_step_at_a_time(request_id):
            state, snapshot = await service.run_state(graph, request_id, count_running=False)
            if state != "paused":
                raise HTTPException(status.HTTP_409_CONFLICT,
                                    f"This request cannot be continued: it is {state.replace('_', ' ')}.")
            if getattr(snapshot.values.get("run_config"), "state_version", STATE_VERSION) != STATE_VERSION:
                return await _record(http.app, session, _message(request_id, "failed", _UPDATED))
            try:   # free (same request), but limited so a request that keeps failing is not retried forever
                await limits.take(session, (f"resume:{request_id}", settings.LIMIT_RESUMES_PER_REQUEST_HOUR, limits.HOUR))
            except limits.RateLimited as error:
                raise _limited(error, "This request was continued many times in the last hour.")
            unsaved = await _unsaved_spend(graph, session, request_id)
            with gateway.counting_unsaved_spend(unsaved):      # the failed step's calls count toward the cap (KI-45)
                return await _record(http.app, session, await _run(http.app, request_id, None))
    except service.RunInProgress:
        raise HTTPException(status.HTTP_409_CONFLICT, _STILL_WORKING)


async def _unsaved_spend(graph, session: AsyncSession, request_id: str) -> float:
    """Recorded spend of the request that its saved run does not know about: the calls of the step that stopped the
    run (KI-45). 0 when there are no records (no database) or they cannot be read."""
    try:
        recorded = await call_records.request_cost(session, request_id)
        snapshot = await graph.aget_state(_config(request_id), subgraphs=True)
    except Exception:            # the cap then works as before; never stop a resume for this
        logger.exception("Could not read the spend of request %s", request_id)
        return 0.0
    return max(recorded - call_records.saved_spend(snapshot), 0.0)


@router.post("/{request_id}/cancel", response_model=RequestEnvelope)
async def cancel_request(http: Request, request_id: str = Depends(_owned_request),
                         session: AsyncSession = Depends(get_session)):
    """End the project's current website request for good ("Start over", or Cancel on a paused run) and delete
    what was saved for it. The request stays in the history as cancelled."""
    graph = http.app.state.forge_graph
    try:
        async with service.one_step_at_a_time(request_id):
            state, _ = await service.run_state(graph, request_id, count_running=False)
            stored = await service.stored_status(session, request_id)
            finished_website = state == "finished" and stored in _FINISHED_WEBSITE
            if state not in ("paused", "waiting_for_user") and not finished_website:
                raise HTTPException(status.HTTP_409_CONFLICT,
                                    f"There is nothing to cancel: this request is {state.replace('_', ' ')}.")
            await service.delete_runs(graph.checkpointer, [request_id])
            return await _record(http.app, session, RequestEnvelope(request_id=request_id, status="cancelled"))
    except service.RunInProgress:
        raise HTTPException(status.HTTP_409_CONFLICT, _STILL_WORKING)


@router.post("/{request_id}/answer", response_model=RequestEnvelope)
async def answer_question(body: UserAnswer, http: Request, request_id: str = Depends(_owned_request),
                          session: AsyncSession = Depends(get_session)):
    try:
        async with service.one_step_at_a_time(request_id):
            payload = await _pending(http, request_id, "question")
            if body.question_id != payload.get("question_id"):   # answered in another tab (examiner test R1)
                raise HTTPException(status.HTTP_409_CONFLICT,
                                    "This question was already answered in another tab. Here is the next step.")
            question = Question.model_validate({k: v for k, v in payload.items() if k != "type"})
            error = slots.validate_answer(question, body)
            if error:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, error)
            return await _record(http.app, session, await _run(http.app, request_id, Command(resume=body.model_dump()),
                                                               durability="exit"))
    except service.RunInProgress:
        raise HTTPException(status.HTTP_409_CONFLICT, _STILL_WORKING)


@router.post("/{request_id}/message", response_model=RequestEnvelope)
async def send_message(body: ChatAnswer, http: Request, request_id: str = Depends(_owned_request),
                       session: AsyncSession = Depends(get_session)):
    """The owner's next message in the clarification chat (D-316): typed text, or the text of a quick reply they pressed.
    The agent answers with its next message (`status` needs_clarification and `data.type` "chat") or the summary."""
    if not body.text.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Please write a message.")
    try:
        async with service.one_step_at_a_time(request_id):
            await _pending(http, request_id, "chat")
            progress_log.fresh(request_id)                           # the "FORGE is checking" lines of this turn only
            return await _record(http.app, session, await _run(http.app, request_id, Command(resume=body.model_dump()),
                                                               durability="exit"))
    except service.RunInProgress:
        raise HTTPException(status.HTTP_409_CONFLICT, _STILL_WORKING)


@router.post("/{request_id}/confirmation", response_model=RequestEnvelope)
async def confirm_brief(body: ConfirmationDecision, http: Request, request_id: str = Depends(_owned_request),
                        user_id: uuid.UUID = Depends(get_verified_user_id), session: AsyncSession = Depends(get_session)):
    if settings.FORGE_ASYNC_STEPS and body.decision == "confirm":   # planning runs on in the background (D-404)
        held = service.one_step_at_a_time(request_id)
        try:
            await held.__aenter__()
        except service.RunInProgress:
            raise HTTPException(status.HTTP_409_CONFLICT, _STILL_WORKING)
        try:
            payload = await _pending(http, request_id, "confirmation")
            if body.decision not in payload["actions"]:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"'{body.decision}' is not available now")
            envelope = await _record(http.app, session, _message(request_id, "planning", _PLANNING))
            start_in_background(http.app, request_id, Command(resume=body.model_dump()), held, "planning", built=False)
            held = None
            return envelope
        finally:
            if held is not None:
                await held.__aexit__(None, None, None)
    try:
        async with service.one_step_at_a_time(request_id):
            return await _confirm(body, http, request_id, user_id, session)
    except service.RunInProgress:
        raise HTTPException(status.HTTP_409_CONFLICT, _STILL_WORKING)


async def _confirm(body: ConfirmationDecision, http: Request, request_id: str, user_id: uuid.UUID,
                   session: AsyncSession) -> RequestEnvelope:
    payload = await _pending(http, request_id, "confirmation")
    if body.decision not in payload["actions"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"'{body.decision}' is not available now")
    if body.decision == "edit" and not (body.edit_text or "").strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "edit_text is required for an edit")
    if body.decision == "theme_source":
        source = body.theme_source
        if source is None or not payload["theme_sources_left"].get(source.kind):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "This theme source can't be used again for this request")
        if source.kind == "website" and not (source.url or "").strip():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Please paste a website address")
        if source.kind == "logo" and not source.colour:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Please choose one of the logo colours")
        if source.kind == "website":  # each read starts a browser (D-193)
            try:
                await limits.take(session, (f"website-reads:user:{user_id}", settings.LIMIT_WEBSITE_READS_PER_USER_DAY, limits.DAY))
            except limits.RateLimited as error:
                raise _limited(error, "You have reached today's limit for reading websites.")
    if body.decision == "edit":
        progress_log.fresh(request_id)                                # a change is a chat turn: its own progress lines (D-316)
    return await _record(http.app, session, await _run(http.app, request_id, Command(resume=body.model_dump())))


@router.post("/{request_id}/plan", response_model=RequestEnvelope)
async def decide_plan(body: PlanDecision, http: Request, request_id: str = Depends(_owned_request),
                      session: AsyncSession = Depends(get_session)):
    """Approve the plan, ask for one change, or cancel (plan v2 step 8, D-204)."""
    held = service.one_step_at_a_time(request_id)
    try:
        await held.__aenter__()
    except service.RunInProgress:
        raise HTTPException(status.HTTP_409_CONFLICT, _STILL_WORKING)
    try:
        payload = await _pending(http, request_id, "plan_approval")
        if body.decision == "change":
            if not (body.change_text or "").strip():
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "change_text is required for a change")
            if not payload["changes_left"]:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No more changes can be made to this plan")
        if body.decision == "approve":            # the build runs on; the studio follows it on .../events (D-233)
            start_in_background(http.app, request_id, Command(resume=body.model_dump()), held)
            held = None
            return await _record(http.app, session, _message(request_id, "processing", _BUILDING))
        if body.decision == "change" and settings.FORGE_ASYNC_STEPS:     # the plan is changed in the background (D-404)
            envelope = await _record(http.app, session, _message(request_id, "planning", _PLANNING))
            start_in_background(http.app, request_id, Command(resume=body.model_dump()), held, "planning",
                                durability="exit", built=False)
            held = None
            return envelope
        # saved once at the end, not after each of its quick steps (KI-39: a data edit took about 10 s of saving);
        # a crash meanwhile only loses this one edit or change, which the owner makes again
        return await _record(http.app, session, await _run(http.app, request_id, Command(resume=body.model_dump()),
                                                           durability="exit"))
    finally:
        if held is not None:
            await held.__aexit__(None, None, None)


@router.post("/{request_id}/retry-build", response_model=RequestEnvelope)
async def retry_build(http: Request, request_id: str = Depends(_owned_request),
                      session: AsyncSession = Depends(get_session)):
    """Try a failed build again from the saved plan (D-298). Nothing is asked again and no planning call is made;
    the build step runs from its start (a part already written is not written twice)."""
    graph = http.app.state.forge_graph
    held = service.one_step_at_a_time(request_id)
    try:
        await held.__aenter__()
    except service.RunInProgress:
        raise HTTPException(status.HTTP_409_CONFLICT, _STILL_WORKING)
    try:
        snapshot = await graph.aget_state(_config(request_id))
        outcome = build_outcome(snapshot.values) if snapshot.values and not snapshot.interrupts else None
        if not outcome or outcome["status"] != "failed":
            raise HTTPException(status.HTTP_409_CONFLICT, "This site did not fail to build, so there is nothing to try again.")
        try:   # free for the owner, but limited so a build that keeps failing is not repeated forever
            await limits.take(session, (f"retry-build:{request_id}", settings.LIMIT_RESUMES_PER_REQUEST_HOUR, limits.HOUR))
        except limits.RateLimited as error:
            raise _limited(error, "This site was tried again many times in the last hour.")
        fresh = {a: AgentArtifacts(agent=a, status="pending") for a in ("database", "backend", "frontend", "integration")}
        await graph.aupdate_state(_config(request_id), {"artifacts": fresh}, as_node="after_planning")
        start_in_background(http.app, request_id, None, held)
        held = None
        return await _record(http.app, session, _message(request_id, "processing", _BUILDING))
    finally:
        if held is not None:
            await held.__aexit__(None, None, None)


@router.post("/{request_id}/retry-plan", response_model=RequestEnvelope)
async def retry_plan(http: Request, request_id: str = Depends(_owned_request),
                     session: AsyncSession = Depends(get_session)):
    """Plan the site again from the summary the owner already confirmed (D-327). Nothing is asked again and the chat is
    kept: only the planning step runs from its start, like the first time."""
    from agents.state import ControlState, PlanningState, Stage
    graph = http.app.state.forge_graph
    try:
        async with service.one_step_at_a_time(request_id):
            snapshot = await graph.aget_state(_config(request_id))
            values = snapshot.values or {}
            p, c = values.get("planning"), values.get("clarification")
            if snapshot.interrupts or not p or not c or c.status != "done" or p.status != "failed" or not values.get("brief"):
                raise HTTPException(status.HTTP_409_CONFLICT, "The planning of this site did not fail, so there is nothing to try again.")
            try:   # free for the owner, but limited so a plan that keeps failing is not repeated forever
                await limits.take(session, (f"retry-plan:{request_id}", settings.LIMIT_RESUMES_PER_REQUEST_HOUR, limits.HOUR))
            except limits.RateLimited as error:
                raise _limited(error, "This site was planned again many times in the last hour.")
            control = values["control"].model_copy(deep=True)
            control.stage, control.failed, control.failure_reason = Stage.RETRIEVING, False, ""
            await graph.aupdate_state(_config(request_id), {"planning": PlanningState(), "control": control},
                                      as_node="after_clarification")
            progress_log.fresh(request_id)
            return await _record(http.app, session, await _run(http.app, request_id, None))
    except service.RunInProgress:
        raise HTTPException(status.HTTP_409_CONFLICT, _STILL_WORKING)


@router.get("/{request_id}/events")
async def events(http: Request, request_id: str = Depends(_owned_request)):
    """Server-sent events: the progress lines of the request's run while it works, then "end" (D-233). Each line
    carries its id; a reader that reconnects with Last-Event-ID gets only the lines after it (D-404)."""
    try:
        start = int(http.headers.get("last-event-id") or 0)
    except ValueError:
        start = 0

    async def stream():
        last, woken = start, progress_log.reader(request_id)
        try:
            while True:
                woken.clear()                # before reading: a line added meanwhile wakes the wait below at once
                for line_id, event in progress_log.lines_after(request_id, last):
                    yield f"id: {line_id}\ndata: {json.dumps(event)}\n\n"
                    last = line_id
                if request_id not in service.running_ids():
                    yield 'event: end\ndata: {}\n\n'
                    return
                try:                         # woken by the next line; at most 1 s, to notice the run's end
                    await asyncio.wait_for(woken.wait(), 1.0)
                except asyncio.TimeoutError:
                    pass
                if await http.is_disconnected():
                    return
        finally:
            progress_log.leave(request_id, woken)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.post("/{request_id}/image")
async def read_image_colours(http: Request, project_id: uuid.UUID, request_id: str = Depends(_owned_request),
                             file: UploadFile = File(...), kind: str = Query("logo", pattern="^(logo|screenshot)$"),
                             user_id: uuid.UUID = Depends(get_verified_user_id), session: AsyncSession = Depends(get_session)):
    """
    Colours from an uploaded logo or website screenshot (theme Phase 2, D-163, D-164). Local code only
    (Pillow + Material quantizer), no model call; the user then picks a colour and sends it as a 'theme_source'
    confirmation decision. A screenshot is never stored; a logo is kept as the site's logo (D-270).
    """
    await _pending(http, request_id, "confirmation")
    try:
        await limits.take(session, (f"image-reads:user:{user_id}", settings.LIMIT_IMAGE_READS_PER_USER_HOUR, limits.HOUR))
    except limits.RateLimited as error:
        raise _limited(error, "You have uploaded many images in the last hour.")
    data = await file.read(logo_colours.MAX_BYTES + 1)
    try:
        extract = logo_colours.logo_colours if kind == "logo" else logo_colours.screenshot_colours
        colours = await run_in_threadpool(extract, data)
    except logo_colours.ImageError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error))
    if kind == "logo":
        from backend.routes.business_details import keep_logo
        colours["kept_as_logo"] = bool(await keep_logo(session, project_id, data, file.filename or "logo"))
    return colours


@router.get("/{request_id}/preview")
async def preview_status(request_id: str = Depends(_owned_request)):
    """Whether the request's live preview still runs (KI-47): {"running": true, "url"} or {"running": false,
    "stopped": "too_many_previews" | "not_running"}. When it is not running, the studio starts it again with POST."""
    return preview.status(request_id)


@router.post("/{request_id}/preview")
async def start_preview(project_id: str, request_id: str = Depends(_owned_request),
                        session: AsyncSession = Depends(get_session)):
    """The live preview of a built site, started again from its saved files (D-240): after a page reload or a server
    restart the preview is gone (it lives in memory), but every file is in the file store. A site with storage gets a
    fresh preview key, so its forms save again (D-247)."""
    if not settings.FORGE_PREVIEW:
        raise HTTPException(status.HTTP_409_CONFLICT, "The live preview is switched off on this server.")
    running = preview.get(request_id)
    if running:
        return {"url": running.url}
    try:
        saved = await run_in_threadpool(file_store.active_store().read, request_id)
    except (psycopg.Error, PoolTimeout):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "FORGE could not reach its database just now. Please try again in a moment.")
    files = {path: content for path, content in saved.items() if not path.startswith("forge/")}
    if "app/page.tsx" not in files:
        raise HTTPException(status.HTTP_409_CONFLICT, "This site has not been built yet.")
    from backend.routes.business_details import site_images
    files.update(await site_images(session, uuid.UUID(project_id)))     # the owner's pictures (D-260)
    if settings.FORGE_DATABASE:
        from agents.database_generator import provision
        key = await run_in_threadpool(provision.new_preview_key, settings.SUPABASE_DB_URL, project_id)
        if key:
            preview.set_site_key(request_id, key)
    try:
        live = await run_in_threadpool(preview.start, request_id, files)
    except preview.PreviewError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"The live preview could not start: {error}")
    return {"url": live.url}
