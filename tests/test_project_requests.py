"""
Integration tests: website requests belong to projects (D-179, D-180), on a real PostgreSQL database.
The agent graph is replaced by a small stand-in, so these tests check ownership, records and clean-up
without any model calls. Skipped unless TEST_DATABASE_URL is set.
"""
import asyncio
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
from backend.db.session import make_sessionmaker
import pytest
from fastapi import FastAPI, Header
from sqlalchemy import text

from backend.core.deps import get_current_user_id, get_verified_user_id
from backend.db.session import get_session
from backend.routes.projects import router as projects_router
from backend.routes.requests import router as requests_router
from pg_support import migrate_test_database, new_engine, requires_db, session_dependency

pytestmark = requires_db
QUESTION = {"type": "question", "id": "q1", "text": "What should visitors do?"}
PLAN = {"type": "plan_approval", "pages": [], "changes_left": 1}


@pytest.fixture(scope="module", autouse=True)
def migrated_database():
    migrate_test_database()


class FakeGraph:
    """Stands in for the compiled FORGE graph and its checkpointer."""

    def __init__(self):
        self.threads: dict[str, str] = {}   # thread id -> what the run produced
        self.inputs: dict[str, object] = {}
        self.history: list[tuple[str, object]] = []   # every input, so a late first run cannot hide the approval
        self.calls: list[str] = []
        self.deleted: list[str] = []
        self.next_outcome = "question"
        self.during_run = None             # optional coroutine factory run inside ainvoke
        self.checkpointer = self

    async def ainvoke(self, graph_input, config, **kwargs):   # like the real graph (durability=...)
        thread = config["configurable"]["thread_id"]
        self.calls.append(f"invoke:{thread}")
        self.inputs[thread] = graph_input
        self.history.append((thread, graph_input))
        if self.during_run:
            await self.during_run()
        self.threads[thread] = self.next_outcome

    async def astream(self, graph_input, config, **kwargs):   # the API streams build progress (D-233)
        await self.ainvoke(graph_input, config, **kwargs)
        return
        yield

    async def aget_state(self, config):
        thread = config["configurable"]["thread_id"]
        self.calls.append(f"state:{thread}")
        outcome = self.threads.get(thread)
        if outcome is None:
            return SimpleNamespace(values={}, interrupts=(), next=())
        if outcome in ("question", "plan"):
            screen = QUESTION if outcome == "question" else PLAN
            return SimpleNamespace(values={"run": True}, interrupts=(SimpleNamespace(value=screen),), next=("agent",))
        reply = SimpleNamespace(model_dump=lambda: {"kind": "greeting", "message": "Hello!"})
        return SimpleNamespace(values={"clarification": SimpleNamespace(status="replied", reply=reply)}, interrupts=(), next=())

    async def adelete_thread(self, thread_id):
        self.deleted.append(thread_id)
        self.threads.pop(thread_id, None)


class Harness:
    def __init__(self, engine, client, graph):
        self.engine, self.client, self.graph = engine, client, graph
        self.users: list[uuid.UUID] = []

    async def user_with_projects(self, count: int = 1) -> tuple[uuid.UUID, list[uuid.UUID]]:
        uid = uuid.uuid4()
        projects = [uuid.uuid4() for _ in range(count)]
        async with self.engine.begin() as conn:
            await conn.execute(text("INSERT INTO users (id, email, password_hash, display_name) "
                                    "VALUES (:id, :e, '!', 'Test')"), {"id": uid, "e": f"req-test-{uid}@example.com"})
            for i, pid in enumerate(projects):
                await conn.execute(text("INSERT INTO projects (id, owner_id, name) VALUES (:p, :o, :n)"),
                                   {"p": pid, "o": uid, "n": f"Project {i}"})
        self.users.append(uid)
        return uid, projects

    def call(self, method: str, uid: uuid.UUID | None, path: str, **kwargs):
        headers = {"x-test-user": str(uid)} if uid else {}
        return self.client.request(method, path, headers=headers, **kwargs)

    async def start(self, uid, pid, prompt: str = "A website for my bakery") -> httpx.Response:
        return await self.call("POST", uid, f"/api/projects/{pid}/requests", json={"prompt": prompt})

    async def rows(self, pid: uuid.UUID) -> list:
        async with self.engine.connect() as conn:
            return (await conn.execute(text("SELECT id, status FROM requests WHERE project_id = :p"), {"p": pid})).all()


@asynccontextmanager
async def harness():
    engine = new_engine()
    graph = FakeGraph()

    def test_user(x_test_user: uuid.UUID | None = Header(default=None)) -> uuid.UUID:
        if x_test_user is None:
            from fastapi import HTTPException
            raise HTTPException(401, "Please sign in.")
        return x_test_user

    app = FastAPI()
    app.include_router(projects_router)
    app.include_router(requests_router)
    app.state.forge_graph = graph
    app.dependency_overrides[get_session] = session_dependency(engine)
    import backend.routes.requests as request_routes           # background builds record with their own session
    original_maker = request_routes.app_sessionmaker
    request_routes.app_sessionmaker = lambda: make_sessionmaker(engine)
    app.dependency_overrides[get_current_user_id] = test_user
    app.dependency_overrides[get_verified_user_id] = test_user
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=60) as client:
        h = Harness(engine, client, graph)
        try:
            yield h
        finally:
            request_routes.app_sessionmaker = original_maker
            if h.users:
                async with engine.begin() as conn:
                    await conn.execute(text("DELETE FROM users WHERE id = ANY(:ids)"), {"ids": h.users})
            await engine.dispose()


def run(coro):
    return asyncio.run(coro)


def test_request_is_recorded_in_the_project_with_the_real_user():
    async def scenario():
        async with harness() as h:
            uid, (pid,) = await h.user_with_projects()
            response = await h.start(uid, pid)
            assert response.status_code == 200
            envelope = response.json()
            assert envelope["status"] == "needs_clarification"
            rid = envelope["request_id"]
            assert await h.rows(pid) == [(rid, "needs_clarification")]
            info = h.graph.inputs[rid]["request"]
            assert (info.user_id, info.project_id) == (str(uid), str(pid))

            listed = (await h.call("GET", uid, f"/api/projects/{pid}/requests")).json()
            assert [(r["id"], r["status"], r["prompt"]) for r in listed] == [(rid, "needs_clarification", "A website for my bakery")]
            again = await h.call("GET", uid, f"/api/projects/{pid}/requests/{rid}")
            assert again.status_code == 200 and again.json()["data"] == QUESTION
    run(scenario())


def test_nobody_else_can_see_or_continue_a_request():
    async def scenario():
        async with harness() as h:
            owner, (pid, other_pid) = await h.user_with_projects(2)
            stranger, (stranger_pid,) = await h.user_with_projects()
            rid = (await h.start(owner, pid)).json()["request_id"]
            h.graph.calls.clear()

            attempts = [
                ("GET", stranger, f"/api/projects/{pid}/requests/{rid}", {}),
                ("GET", stranger, f"/api/projects/{stranger_pid}/requests/{rid}", {}),
                ("GET", owner, f"/api/projects/{other_pid}/requests/{rid}", {}),  # right user, wrong project
                ("GET", stranger, f"/api/projects/{pid}/requests", {}),
                ("POST", stranger, f"/api/projects/{pid}/requests/{rid}/answer",
                 {"json": {"question_id": "q1", "kind": "you_decide"}}),
                ("POST", stranger, f"/api/projects/{pid}/requests/{rid}/confirmation", {"json": {"decision": "confirm"}}),
                ("POST", stranger, f"/api/projects/{pid}/requests/{rid}/plan", {"json": {"decision": "approve"}}),
                ("POST", stranger, f"/api/projects/{pid}/requests/{rid}/image?kind=logo",
                 {"files": {"file": ("logo.png", b"not really an image", "image/png")}}),
                ("POST", stranger, f"/api/projects/{pid}/requests", {"json": {"prompt": "Mine now"}}),
            ]
            for method, uid, path, kwargs in attempts:
                response = await h.call(method, uid, path, **kwargs)
                assert response.status_code == 404, (method, path, response.status_code)
            assert h.graph.calls == []  # the agent graph was never touched
            assert await h.rows(pid) == [(rid, "needs_clarification")]
    run(scenario())


def test_signed_out_callers_are_refused():
    async def scenario():
        async with harness() as h:
            _, (pid,) = await h.user_with_projects()
            assert (await h.call("GET", None, f"/api/projects/{pid}/requests")).status_code == 401
            assert (await h.call("POST", None, f"/api/projects/{pid}/requests", json={"prompt": "x"})).status_code == 401
            assert (await h.call("GET", None, f"/api/projects/{pid}/requests/req_000000000000")).status_code == 401
            assert h.graph.calls == []
    run(scenario())


def test_a_greeting_is_answered_but_not_kept():
    async def scenario():
        async with harness() as h:
            uid, (pid,) = await h.user_with_projects()
            h.graph.next_outcome = "reply"
            response = await h.start(uid, pid, "hello")
            assert response.json()["status"] == "reply"
            rid = response.json()["request_id"]
            assert await h.rows(pid) == []
            assert h.graph.deleted == [rid]
    run(scenario())


def test_deleting_a_project_deletes_its_requests_and_paused_runs():
    async def scenario():
        async with harness() as h:
            uid, (pid, keep_pid) = await h.user_with_projects(2)
            first = (await h.start(uid, pid)).json()["request_id"]
            async with h.engine.begin() as conn:   # "Start over": one website per project at a time
                await conn.execute(text("UPDATE requests SET status = 'cancelled' WHERE id = :r"), {"r": first})
            second = (await h.start(uid, pid)).json()["request_id"]
            kept = (await h.start(uid, keep_pid)).json()["request_id"]

            assert (await h.call("DELETE", uid, f"/api/projects/{pid}")).status_code == 204
            assert await h.rows(pid) == []
            assert sorted(h.graph.deleted) == sorted([first, second])
            assert kept in h.graph.threads and await h.rows(keep_pid) == [(kept, "needs_clarification")]
            assert (await h.call("GET", uid, f"/api/projects/{pid}/requests/{first}")).status_code == 404
    run(scenario())


def test_project_deleted_while_the_agent_runs():
    async def scenario():
        async with harness() as h:
            uid, (pid,) = await h.user_with_projects()

            async def delete_project_meanwhile():
                async with h.engine.begin() as conn:
                    await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": pid})

            h.graph.during_run = delete_project_meanwhile
            response = await h.start(uid, pid)
            assert response.status_code == 404
            assert len(h.graph.deleted) == 1  # the orphaned run was removed
            assert h.graph.threads == {}
    run(scenario())


def test_the_plan_screen_is_approved_or_changed_through_its_own_route():
    async def scenario():
        async with harness() as h:
            uid, (pid,) = await h.user_with_projects()
            h.graph.next_outcome = "plan"
            rid = (await h.start(uid, pid)).json()["request_id"]
            assert await h.rows(pid) == [(rid, "awaiting_plan_approval")]
            plan = f"/api/projects/{pid}/requests/{rid}/plan"
            assert (await h.call("POST", uid, plan, json={"decision": "change"})).status_code == 422   # no text
            assert (await h.call("POST", uid, f"/api/projects/{pid}/requests/{rid}/answer",
                                 json={"question_id": "q1", "kind": "you_decide"})).status_code == 409
            assert (await h.start(uid, pid, "Another website")).status_code == 409   # one website per project
            response = await h.call("POST", uid, plan, json={"decision": "approve"})
            assert response.status_code == 200
            approval = {"decision": "approve", "change_text": None, "edit": None}
            for _ in range(100):                 # the approval is passed on by the background run (D-233)
                if any(t == rid and getattr(i, "resume", None) == approval for t, i in h.graph.history):
                    break
                await asyncio.sleep(0.05)
            assert any(t == rid and getattr(i, "resume", None) == approval for t, i in h.graph.history)
            PLAN["changes_left"] = 0
            try:
                for _ in range(100):                 # approval starts the build in the background (D-233)
                    refused = await h.call("POST", uid, plan, json={"decision": "change", "change_text": "Add a blog"})
                    if refused.status_code != 409:
                        break
                    await asyncio.sleep(0.05)
                assert refused.status_code == 422
            finally:
                PLAN["changes_left"] = 1
    run(scenario())


def test_main_app_registers_projects_and_request_routes():
    from backend.main import app
    paths = app.openapi()["paths"]
    assert "/api/projects" in paths and "/api/projects/{project_id}/requests/{request_id}/answer" in paths
    assert "/api/projects/{project_id}/requests/{request_id}/plan" in paths
    assert not any(p.startswith("/api/requests") for p in paths)  # the old anonymous routes are gone


def test_an_answer_from_an_old_tab_and_a_blank_request_are_refused_plainly():
    """Examiner testing R1 and R4: an answer to a question that has moved on is a conflict with a plain message
    (the studio then shows the current question); a request of spaces is refused before anything is stored."""
    async def scenario():
        async with harness() as h:
            uid, (pid,) = await h.user_with_projects()
            blank = await h.start(uid, pid, "     ")
            assert blank.status_code == 422 and "Please describe the website you need" in blank.text
            assert await h.rows(pid) == []
            rid = (await h.start(uid, pid)).json()["request_id"]
            stale = await h.call("POST", uid, f"/api/projects/{pid}/requests/{rid}/answer",
                                 json={"question_id": "q_old", "kind": "you_decide"})
            assert stale.status_code == 409 and "already answered in another tab" in stale.json()["detail"]
    run(scenario())


# ---------------------------------------------------------------- model call records through the API (D-273)
class _OneReply:
    """A model that answers every call with a valid reply that cost $0.002 (what OpenRouter reports)."""
    def with_structured_output(self, schema, include_raw, **_options):
        return self

    def invoke(self, messages):
        from types import SimpleNamespace
        raw = SimpleNamespace(usage_metadata={"input_tokens": 3_000, "output_tokens": 400},
                              response_metadata={"model_name": "openai/gpt-6-luna", "id": "gen-api",
                                                 "token_usage": {"cost": 0.002}})
        return {"raw": raw, "parsed": "ok", "parsing_error": None}


@pytest.fixture
def model_calls(monkeypatch):
    from agents import gateway
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(gateway, "_llm", lambda model, task="planning": _OneReply())

    def step(calls: int = 1):
        """What a graph step does during the run: model calls from a worker thread."""
        def work():
            for _ in range(calls):
                gateway.call_structured("clarification", object, "s", "u", budget_usd=1.0)
        return asyncio.to_thread(work)
    return step


def test_each_runs_model_calls_are_saved_and_cost_survives_cancel_and_greetings(model_calls):
    async def scenario():
        async with harness() as h:
            h.client._transport.app.state.call_sessionmaker = make_sessionmaker(h.engine)
            uid, (pid,) = await h.user_with_projects()
            stranger, _ = await h.user_with_projects()

            h.graph.during_run = lambda: model_calls(2)
            first = (await h.start(uid, pid)).json()["request_id"]
            cancelled = await h.call("POST", uid, f"/api/projects/{pid}/requests/{first}/cancel")
            assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"

            h.graph.next_outcome, h.graph.during_run = "reply", lambda: model_calls(1)
            greeting = (await h.start(uid, pid, "hello")).json()
            assert greeting["status"] == "reply" and len(await h.rows(pid)) == 1   # the greeting is not kept...

            costs = (await h.call("GET", uid, f"/api/projects/{pid}/costs")).json()   # ...but its cost is
            assert costs["total"]["runs"] == 2 and costs["total"]["calls"] == 3
            assert costs["total"]["cost_usd"] == pytest.approx(0.006)
            assert costs["total"]["cancelled_or_failed_cost_usd"] == pytest.approx(0.004)
            runs = {r["request_id"]: r for r in costs["runs"]}
            assert runs[first]["request_status"] == "cancelled" and runs[first]["models"] == ["openai/gpt-6-luna"]
            assert runs[greeting["request_id"]]["request_status"] == "removed"

            assert (await h.call("GET", stranger, f"/api/projects/{pid}/costs")).status_code == 404
            assert (await h.call("DELETE", uid, f"/api/projects/{pid}")).status_code == 204
            after = (await h.call("GET", uid, f"/api/projects/{pid}/costs")).json()     # a deleted project keeps its cost
            assert after["total"]["cost_usd"] == pytest.approx(0.006)
            async with h.engine.begin() as conn:
                await conn.execute(text("DELETE FROM llm_calls WHERE user_id = :u"), {"u": uid})
    run(scenario())


def test_a_new_project_has_no_costs_yet():
    async def scenario():
        async with harness() as h:
            uid, (pid,) = await h.user_with_projects()
            costs = (await h.call("GET", uid, f"/api/projects/{pid}/costs")).json()
            assert costs["total"]["runs"] == 0 and costs["runs"] == []
    run(scenario())
