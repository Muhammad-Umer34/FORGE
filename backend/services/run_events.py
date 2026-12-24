"""
The agentic run log in the database (D-481): the sink the API gives to agents/agentic/runlog.RunLog. Each event is
one row of `run_events`, written as it happens, so a run that fails or is stopped keeps everything it did. Agents
never touch the database (D-133). An event that cannot be written is logged and dropped; it never stops a run.
"""
import logging
import uuid
from datetime import datetime

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.tables import RunEvent
from backend.services.call_records import CallRecorder

logger = logging.getLogger(__name__)
_COLUMNS = ("run_id", "seq", "role", "kind", "name", "ok", "elapsed_s", "payload")


class RunEventWriter(CallRecorder):
    """Callable sink: called from the run's worker thread, writes on the server's event loop (see CallRecorder)."""

    def __init__(self, sessionmaker, run_id: str, project: str, user_id: uuid.UUID | None, loop=None):
        super().__init__(sessionmaker, run_id, None, user_id, loop)
        self.project = project

    def __call__(self, event: dict) -> None:
        row = {c: event[c] for c in _COLUMNS} | {"at": datetime.fromisoformat(event["at"]), "user_id": self.user_id,
                                                 "project": self.project}
        self._submit(self._write_event(row))

    async def _write_event(self, row: dict) -> None:
        try:
            async with self.maker() as session:
                await session.execute(insert(RunEvent).values(**row))
                await session.commit()
            self.written += 1
        except Exception:
            logger.exception("Could not save an event of run %s", self.request_id)


async def events_of(session: AsyncSession, run_id: str, user_id: uuid.UUID, after: int = 0) -> list[dict]:
    """The owner's events of one run, in order, after sequence number `after`."""
    rows = (await session.execute(
        select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.user_id == user_id, RunEvent.seq > after)
        .order_by(RunEvent.seq))).scalars().all()
    return [{"seq": r.seq, "role": r.role, "kind": r.kind, "name": r.name, "ok": r.ok, "at": r.at.isoformat(),
             "elapsed_s": float(r.elapsed_s), "payload": r.payload} for r in rows]
