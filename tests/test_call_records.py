"""
Model call records in the database and the cost totals (D-273), on a real PostgreSQL database. The model is faked; the
gateway, the recorder, the table and the views are real. Skipped unless TEST_DATABASE_URL is set.
"""
import asyncio
import threading
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import BaseModel
from sqlalchemy import text

from agents import gateway
from backend.db.session import make_sessionmaker
from backend.services import call_records
from pg_support import migrate_test_database, new_engine, requires_db

pytestmark = requires_db


@pytest.fixture(scope="module", autouse=True)
def migrated_database():
    migrate_test_database()


class Small(BaseModel):
    name: str


class _LLM:
    def __init__(self, script):
        self.script = list(script)

    def with_structured_output(self, schema, include_raw, **_options):
        return self

    def invoke(self, messages):
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        raw = SimpleNamespace(usage_metadata={"input_tokens": 2_000, "output_tokens": 500},
                              response_metadata={"model_name": "openai/gpt-6-luna", "id": "gen-x",
                                                 "token_usage": {"cost": 0.0004}})
        if step == "bad":
            return {"raw": raw, "parsed": None, "parsing_error": "missing field"}
        return {"raw": raw, "parsed": Small(name="ok"), "parsing_error": None}


@pytest.fixture
def openrouter(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(gateway, "_BACKOFF_SECONDS", (0, 0))

    def use(*script):
        llm = _LLM(script)
        monkeypatch.setattr(gateway, "_llm", lambda model, task="planning": llm)
    return use


async def _setup(engine):
    """An owner with a project and two requests: one complete, one cancelled. Returns their ids."""
    owner, project = uuid.uuid4(), uuid.uuid4()
    done, cancelled = f"req_{uuid.uuid4().hex[:20]}", f"req_{uuid.uuid4().hex[:20]}"
    async with engine.begin() as conn:
        await conn.execute(text("INSERT INTO users (id, email, password_hash, display_name) VALUES (:id, :e, 'x', 'T')"),
                           {"id": owner, "e": f"{owner.hex[:10]}@example.com"})
        await conn.execute(text("INSERT INTO projects (id, owner_id, name) VALUES (:id, :o, 'Bakery')"),
                           {"id": project, "o": owner})
        for rid, status in ((done, "complete"), (cancelled, "cancelled")):
            await conn.execute(text("INSERT INTO requests (id, project_id, prompt, status) VALUES (:id, :p, 'x', :s)"),
                               {"id": rid, "p": project, "s": status})
    return owner, project, done, cancelled


async def _cleanup(engine, owner, project):
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM llm_calls WHERE project_id = :p"), {"p": project})
        await conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": owner})


def _run_step(recorder, task="clarification"):
    """What a graph step does: call the gateway from a worker thread, inside the run's recording."""
    def step():
        with gateway.recording(recorder):
            return gateway.call_structured(task, Small, "s", "u", budget_usd=1.0)
    return asyncio.to_thread(step)


def test_each_attempt_is_written_and_cancelled_runs_keep_their_cost(openrouter):
    async def scenario():
        engine = new_engine()
        maker = make_sessionmaker(engine)
        owner, project, done, cancelled = await _setup(engine)
        try:
            openrouter("bad", "ok", "ok")
            first = call_records.CallRecorder(maker, done, project, owner)
            await _run_step(first)                                  # invalid output, then the corrective retry
            second = call_records.CallRecorder(maker, cancelled, project, owner)
            await _run_step(second, "planning")
            await first.flush()
            await second.flush()
            assert (first.written, second.written) == (2, 1)

            async with engine.connect() as conn:
                rows = (await conn.execute(text(
                    "SELECT request_id, agent, provider, model, model_used, status, cost_usd, cost_source, "
                    "provider_call_id, input_tokens FROM llm_calls WHERE project_id = :p ORDER BY started_at"),
                    {"p": project})).all()
            assert [r.status for r in rows] == ["invalid_output", "ok", "ok"]
            assert rows[0].provider == "openrouter" and rows[0].model == "openai/gpt-6-luna"
            assert rows[2].agent == "planning" and rows[2].model == gateway.model_for("planning")
            assert all(float(r.cost_usd) == pytest.approx(0.0004) and r.cost_source == "provider" for r in rows)
            assert rows[0].provider_call_id == "gen-x" and rows[0].input_tokens == 2_000

            # the request is forgotten (a greeting) or the project deleted: the cost stays
            async with engine.begin() as conn:
                await conn.execute(text("DELETE FROM requests WHERE id = :id"), {"id": cancelled})
            async with maker() as session:
                costs = await call_records.project_costs(session, owner, project)
            assert costs["total"]["runs"] == 2 and costs["total"]["calls"] == 3
            assert costs["total"]["cost_usd"] == pytest.approx(0.0012)
            assert costs["total"]["complete_runs_cost_usd"] == pytest.approx(0.0008)
            statuses = {r["request_id"]: r["request_status"] for r in costs["runs"]}
            assert statuses == {done: "complete", cancelled: "removed"}

            async with engine.begin() as conn:
                await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": project})
                user_total = await conn.scalar(text("SELECT cost_usd FROM user_costs WHERE user_id = :o"), {"o": owner})
            assert float(user_total) == pytest.approx(0.0012)
        finally:
            await _cleanup(engine, owner, project)
            await engine.dispose()
    asyncio.run(scenario())


def test_only_the_owner_sees_a_projects_costs(openrouter):
    async def scenario():
        engine = new_engine()
        maker = make_sessionmaker(engine)
        owner, project, done, _ = await _setup(engine)
        try:
            openrouter("ok")
            recorder = call_records.CallRecorder(maker, done, project, owner)
            await _run_step(recorder)
            await recorder.flush()
            async with maker() as session:
                theirs = await call_records.project_costs(session, owner, project)
                stranger = await call_records.project_costs(session, uuid.uuid4(), project)
            assert theirs["total"]["calls"] == 1
            assert stranger is None                       # the route answers 404
        finally:
            await _cleanup(engine, owner, project)
            await engine.dispose()
    asyncio.run(scenario())


def test_a_failed_write_never_stops_the_run(openrouter, caplog):
    async def scenario():
        def broken_maker():
            raise RuntimeError("database down")
        openrouter("ok")
        recorder = call_records.CallRecorder(broken_maker, "req_x", None, None)
        result, _ = await _run_step(recorder)
        await recorder.flush()
        assert result.name == "ok" and recorder.written == 0
    asyncio.run(scenario())
    assert "Could not save a model call record" in caplog.text


def test_budget_blocked_calls_are_recorded_without_cost(openrouter):
    async def scenario():
        engine = new_engine()
        maker = make_sessionmaker(engine)
        owner, project, done, _ = await _setup(engine)
        try:
            recorder = call_records.CallRecorder(maker, done, project, owner)

            def step():
                with gateway.recording(recorder), pytest.raises(gateway.BudgetExceededError):
                    gateway.call_structured("planning", Small, "s", "u", budget_usd=0)
            await asyncio.to_thread(step)
            await recorder.flush()
            async with maker() as session:
                costs = await call_records.project_costs(session, owner, project)
            assert costs["runs"][0]["calls"] == 0 and costs["total"]["cost_usd"] == 0
        finally:
            await _cleanup(engine, owner, project)
            await engine.dispose()
    asyncio.run(scenario())
