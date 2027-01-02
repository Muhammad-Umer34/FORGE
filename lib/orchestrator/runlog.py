"""
The run log (plan component 18): every agent step, model call, tool call and check of a run, in order, with tokens
and cost. It is the research data (trajectories, cost per role, failures) and the record a run can be replayed from.

Agents never touch the database: a RunLog hands each event to its sinks. The CLI gives it a JSONL file; the
API adds the writer of the `events` table (lib/db.py). Model calls arrive on their own:
`RunLog.recording()` wraps the gateway's recorder, so each CallRecord becomes a `model_call` event and still reaches
the recorder that writes `llm_calls`.

Texts are cut to MAX_TEXT, and anything that looks like a key is removed before it is stored.
"""
import dataclasses
import json
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from lib.models import gateway

MAX_TEXT = 4000
Sink = Callable[[dict], None]


def _clean(value):
    """Cut long texts and strip secrets, at any depth."""
    if isinstance(value, str):
        from lib.backend.secret_scan import scrub
        text = scrub(value)[0]
        return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + f"... [{len(text) - MAX_TEXT} more characters]"
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


class RunLog:
    def __init__(self, run_id: str, *sinks: Sink, events: list[dict] | None = None):
        """`events`: what an earlier part of the same run logged (a run that paused), so the numbering, the clock
        and the money spent carry on."""
        self.run_id, self.sinks = run_id, list(sinks)
        self.events: list[dict] = list(events or [])
        self._lock = threading.Lock()
        self._role = "run"
        self._started = time.perf_counter() - (self.events[-1]["elapsed_s"] if self.events else 0)

    @contextmanager
    def role(self, name: str) -> Iterator[None]:
        """Events inside the block belong to this role (router, planner, builder, gate, qa, reviewer)."""
        before, self._role = self._role, name
        try:
            yield
        finally:
            self._role = before

    def add(self, kind: str, name: str = "", ok: bool | None = None, role: str | None = None, **payload) -> dict:
        with self._lock:
            event = {"run_id": self.run_id, "seq": len(self.events) + 1, "role": role or self._role, "kind": kind,
                     "name": name[:60], "ok": ok, "at": datetime.now(timezone.utc).isoformat(),
                     "elapsed_s": round(time.perf_counter() - self._started, 2), "payload": _clean(payload)}
            self.events.append(event)
        for sink in self.sinks:
            try:
                sink(event)
            except Exception:                 # a log that cannot be written never stops a run
                pass
        return event

    @contextmanager
    def recording(self) -> Iterator[None]:
        """Every model call made inside the block becomes a `model_call` event, and still reaches the recorder that
        was set before ."""
        outer = gateway._recorder.get()

        def record(call: gateway.CallRecord) -> None:
            row = dataclasses.asdict(call)
            self.add("model_call", call.model_used or call.model, ok=call.status == "ok",
                     role={"judge": "qa"}.get(call.task, call.task),
                     **{k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in row.items()
                        if k in ("task", "provider", "model", "model_used", "attempt", "is_fallback", "input_tokens",
                                 "output_tokens", "cached_tokens", "cache_write_tokens", "reasoning_tokens", "cost_usd", "cost_source",
                                 "status", "error", "latency_ms")})
            if outer:
                outer(call)

        with gateway.recording(record):
            yield

    # ------------------------------------------------------------ totals for the report (cost per role)
    def totals(self) -> dict:
        """Requests, tokens and dollars per role, plus the run's totals. Only model calls that were sent count."""
        roles: dict[str, dict] = {}
        for event in self.events:
            p = event["payload"]
            if event["kind"] != "model_call" or p.get("status") == "budget_blocked":
                continue
            row = roles.setdefault(event["role"], {"requests": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
            row["requests"] += 1
            row["input_tokens"] += p.get("input_tokens") or 0
            row["output_tokens"] += p.get("output_tokens") or 0
            row["cost_usd"] = round(row["cost_usd"] + (p.get("cost_usd") or 0.0), 6)
        total = {key: round(sum(r[key] for r in roles.values()), 6) for key in
                 ("requests", "input_tokens", "output_tokens", "cost_usd")}
        return {"roles": roles, "total": total, "seconds": round(time.perf_counter() - self._started, 1)}

    def cost(self) -> float:
        return self.totals()["total"]["cost_usd"]


def jsonl_sink(path: Path) -> Sink:
    path.parent.mkdir(parents=True, exist_ok=True)

    def write(event: dict) -> None:
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
    return write


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
