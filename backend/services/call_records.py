# D:\FYP\FORGE-1\backend\services\call_records.py
"""
Model call records and cost totals (D-273). The gateway makes one CallRecord per attempt (agents/gateway.py); a
CallRecorder, set for each run step with `gateway.recording(...)`, writes each one to `llm_calls` as soon as it
happens, so a run that is cancelled, fails or is stopped halfway still has every call it made. Agents never touch the
database (D-133): the gateway only hands the record over; this module, in the API layer, writes it.

A record that cannot be written is logged and dropped; it never stops a run. Totals come from the views run_costs,
project_costs and user_costs (migration 0012).
"""
import asyncio
import concurrent.futures
import dataclasses
import logging
import uuid

from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from agents.gateway import CallRecord
from backend.db.tables import LlmCall

logger = logging.getLogger(__name__)
FLUSH_TIMEOUT_S = 10


def row_of(record: CallRecord, request_id: str | None, project_id: uuid.UUID | None,
           user_id: uuid.UUID | None) -> dict:
    row = dataclasses.asdict(record)
    row["error"] = (row["error"] or None) and row["error"][:500]
    row["step"] = (row["step"] or None) and row["step"][:60]
    return {**row, "request_id": request_id, "project_id": project_id, "user_id": user_id}


class CallRecorder:
    """Callable handed to `gateway.recording()`. The gateway calls it from the graph's worker threads; each record is
    written on the server's event loop in the background. `flush()` waits for the writes still running."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], request_id: str | None,
                 project_id: uuid.UUID | None, user_id: uuid.UUID | None,
                 loop: asyncio.AbstractEventLoop | None = None):
        self.maker, self.loop = sessionmaker, loop or asyncio.get_running_loop()
        self.request_id, self.project_id, self.user_id = request_id, project_id, user_id
        self._pending: set = set()
        self.written = 0

    def __call__(self, record: CallRecord) -> None:
        self._submit(self._write(row_of(record, self.request_id, self.project_id, self.user_id)))

    def _submit(self, coro) -> None:
        try:
            here = asyncio.get_running_loop()
        except RuntimeError:
            here = None
        if here is self.loop:
            future = self.loop.create_task(coro)
        else:                                          # a graph step's thread: hand the write to the server's loop
            future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        self._pending.add(future)
        future.add_done_callback(self._pending.discard)

    async def _write(self, row: dict) -> None:
        try:
            async with self.maker() as session:
                await session.execute(insert(LlmCall).values(**row))
                await session.commit()
            self.written += 1
        except Exception:
            logger.exception("Could not save a model call record for request %s", self.request_id)

    async def flush(self, timeout: float = FLUSH_TIMEOUT_S) -> None:
        waits = [asyncio.wrap_future(f) if isinstance(f, concurrent.futures.Future) else f for f in list(self._pending)]
        if waits:
            await asyncio.wait(waits, timeout=timeout)


async def recorder_for(maker: async_sessionmaker[AsyncSession], request_id: str) -> CallRecorder:
    """A recorder for one run step: the request's project and owner are looked up once, so each row carries them."""
    project_id = user_id = None
    try:
        async with maker() as session:
            found = (await session.execute(text(
                "SELECT r.project_id, p.owner_id FROM requests r JOIN projects p ON p.id = r.project_id "
                "WHERE r.id = :id"), {"id": request_id})).first()
        if found:
            project_id, user_id = found
    except Exception:          # the run goes on; its rows just lack the project
        logger.exception("Could not look up the project of request %s", request_id)
    return CallRecorder(maker, request_id, project_id, user_id)


async def total_cost(session: AsyncSession) -> float:
    """Everything the recorded model calls have cost so far, all users (D-274)."""
    async with session.bind.connect() as conn:       # its own connection: the caller's session must not start a transaction
        return float(await conn.scalar(text("SELECT COALESCE(SUM(cost_usd), 0) FROM llm_calls")) or 0)


async def request_cost(session: AsyncSession, request_id: str) -> float:
    """What the recorded model calls of one request have cost (KI-45)."""
    async with session.bind.connect() as conn:
        return float(await conn.scalar(text("SELECT COALESCE(SUM(cost_usd), 0) FROM llm_calls WHERE request_id = :id"),
                                       {"id": request_id}) or 0)


def saved_spend(snapshot) -> float:
    """What a saved run knows it spent: the run's total plus the total of a subgraph (planning, the chat) paused
    inside it, which reaches the run's total only when that subgraph ends."""
    def of(values) -> float:
        usage = (values or {}).get("usage")
        return float(getattr(usage, "estimated_cost_usd", 0.0) or 0.0)
    total = of(snapshot.values)
    for task in getattr(snapshot, "tasks", ()) or ():
        inner = getattr(task, "state", None)
        if inner is not None and hasattr(inner, "values"):
            total += of(inner.values)
    return total


def _plain(row) -> dict:
    out = dict(row._mapping)
    for key, value in out.items():
        if hasattr(value, "is_finite"):               # Decimal -> float for JSON
            out[key] = float(value)
    return out


async def project_costs(session: AsyncSession, owner_id: uuid.UUID, project_id: uuid.UUID) -> dict | None:
    """The project's total and each of its runs, newest first. Only the owner's own calls are counted. None when the
    project is not theirs and they have no calls in it (a project they deleted keeps its costs)."""
    params = {"project": project_id, "owner": owner_id}
    total = (await session.execute(text(
        "SELECT runs, calls, input_tokens, output_tokens, cost_usd, complete_runs_cost_usd, "
        "cancelled_or_failed_cost_usd, last_call_at FROM project_costs WHERE project_id = :project AND user_id = :owner"
    ), params)).first()
    runs = (await session.execute(text(
        "SELECT request_id, request_status, calls, failed_calls, input_tokens, output_tokens, cached_tokens, cost_usd, "
        "models, providers, first_call_at, last_call_at FROM run_costs WHERE project_id = :project AND user_id = :owner "
        "ORDER BY first_call_at DESC"
    ), params)).all()
    if total is None and not await session.scalar(text(
            "SELECT 1 FROM projects WHERE id = :project AND owner_id = :owner"), params):
        return None
    empty = {"runs": 0, "calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0,
             "complete_runs_cost_usd": 0.0, "cancelled_or_failed_cost_usd": 0.0, "last_call_at": None}
    return {"project_id": str(project_id), "total": _plain(total) if total else empty,
            "runs": [_plain(r) for r in runs]}
