"""
The shared acceptance run (contract section 8, Plan A and Plan B final checks): the 12 unusual requests of
scripts/unusual_requests.json through the whole of FORGE with every switch on: the chat, the summary, planning, the
build with its database, the build gate and the live preview, then the integration and live checks.

A simulated owner talks to the chat: it presses the "you decide" quick reply when there is one, otherwise the first
quick reply, otherwise says "You decide the rest." It confirms the summary with the selected theme and approves the
plan. Nothing else is volunteered, so every question FORGE asks is counted.

Real model calls are made (OpenRouter, the models of agents/models.json): roughly $0.10 to $0.30 a request.
Each site is built into a throwaway project on TEST_DATABASE_URL, which is removed afterwards.

    .venv\\Scripts\\python.exe scripts\\run_acceptance.py               # all 12
    .venv\\Scripts\\python.exe scripts\\run_acceptance.py U03 U12       # only these
    .venv\\Scripts\\python.exe scripts\\run_acceptance.py --no-build    # chat and plan only (cheaper)

Results: docs/eval-runs/acceptance-<time>.md (the table) and scripts/runs/acceptance_<time>.json (every detail).
Rows are saved after each request, so a crash never loses the finished ones.
"""
import argparse
import asyncio
import json
import sys
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer  # noqa: E402
from langgraph.types import Command  # noqa: E402

from agents import file_store, gateway, preview  # noqa: E402
from agents.database_generator import agent as database_agent, provision  # noqa: E402
from agents.orchestrator import build_forge_graph  # noqa: E402
from agents.state import RequestInfo, initial_state, msgpack_allowlist  # noqa: E402
from backend.core.config import settings  # noqa: E402
from backend.routes.requests import _run_config  # noqa: E402
from backend.services import site_data  # noqa: E402

CASES = ROOT / "scripts" / "unusual_requests.json"
MAX_CHAT_TURNS = 8
CHAT_BUDGET = 0.05                # contract section 7: clarification cost per request
SITE_BUDGET = 0.12                # contract section 7: total model cost per site with custom parts


def owner_reply(pause: dict) -> str:
    buttons = pause.get("quick_replies") or []
    return next((b for b in buttons if "decide" in b.lower()), buttons[0] if buttons else "You decide the rest.")


async def _pause(graph, config) -> dict | None:
    snapshot = await graph.aget_state(config)
    return snapshot.interrupts[0].value if snapshot.interrupts else None


async def _usage(graph, config):
    """The run's usage; while paused inside a subgraph it lives in that subgraph's state."""
    snapshot = await graph.aget_state(config, subgraphs=True)
    for task in snapshot.tasks:
        if task.state is not None and task.state.values.get("usage") is not None:
            return task.state.values["usage"]
    return snapshot.values.get("usage")


async def run_one(graph, case: dict, project: str, build: bool) -> dict:
    calls: list = []                     # every model call of this request (gateway records: model, task, cost)
    with gateway.recording(calls.append):
        row = await _run_one(graph, case, project, build)
    by: dict[str, dict] = {}
    for c in calls:
        key = f"{c.task} / {c.model_used or c.model}{' (fallback)' if c.is_fallback else ''}"
        slot = by.setdefault(key, {"calls": 0, "cost": 0.0, "failed": 0})
        slot["calls"] += 1
        slot["cost"] = round(slot["cost"] + (c.cost_usd or 0.0), 4)
        slot["failed"] += c.status != "ok"
    row["model_calls"] = by
    return row


async def _run_one(graph, case: dict, project: str, build: bool) -> dict:
    rid = f"acc_{case['id']}_{uuid.uuid4().hex[:6]}"
    config = {"configurable": {"thread_id": rid}}
    run_config = _run_config()
    if not build:
        run_config = run_config.model_copy(update={"preview": False, "build_gate": False, "database": False})
    row: dict = {"id": case["id"], "text": case["text"], "request_id": rid,
                 "switches": {k: getattr(run_config, k) for k in ("preview", "build_gate", "database")}}
    started = time.perf_counter()

    # 1. the chat, up to the summary
    await graph.ainvoke(initial_state(RequestInfo(request_id=rid, user_id="acceptance", project_id=project,
                                                  prompt=case["text"], created_at=datetime.now(timezone.utc)),
                                      config=run_config), config)
    owner, questions, said = 1, 0, []
    pause = await _pause(graph, config)
    for _ in range(MAX_CHAT_TURNS):
        if not pause or pause.get("type") != "chat":
            break
        text = pause["messages"][-1]["text"]
        said.append(text)
        questions += text.count("?")
        owner += 1
        await graph.ainvoke(Command(resume={"text": owner_reply(pause)}), config)
        pause = await _pause(graph, config)
    usage = await _usage(graph, config)
    row.update(chat_seconds=round(time.perf_counter() - started, 1), owner_messages=owner, questions=questions,
               chat_requests=getattr(usage, "calls", 0), chat_cost=round(getattr(usage, "estimated_cost_usd", 0.0), 4),
               forge_said=said)
    if not pause or pause.get("type") != "confirmation":
        values = (await graph.aget_state(config)).values
        c = values.get("clarification")
        row["stopped_at"] = "chat"
        row["outcome"] = getattr(c, "status", None) if c else None
        row["error"] = (c.failure.detail[:300] if c and c.failure else f"no summary (last pause: {pause and pause.get('type')})")
        return row
    row.update(
        refused=[{"asked": n["asked"], "reason": n["reason"], "alternative": n["alternative"]} for n in pause["limits_notice"]],
        features=[f["name"] for f in pause["features"]], pages=pause["pages"],
        extras_offered=[e["name"] for e in pause["extras"]], business_type=pause["business_type"],
        heard=[f'{h["asked"]}: {h["status"]}' for h in pause["heard"]],
    )
    snapshot = await graph.aget_state(config, subgraphs=True)
    c_state = next((t.state.values.get("clarification") for t in snapshot.tasks if t.state is not None), None)
    loc = getattr(c_state, "locale", None)
    row["locale"] = loc.model_dump() if loc is not None else None

    # 2. confirm, then planning up to the plan screen
    t = time.perf_counter()
    await graph.ainvoke(Command(resume={"decision": "confirm"}), config)
    pause = await _pause(graph, config)
    row["plan_seconds"] = round(time.perf_counter() - t, 1)
    if not pause or pause.get("type") != "plan_approval":
        values = (await graph.aget_state(config, subgraphs=True)).values
        p = values.get("planning")
        row["stopped_at"] = "plan"
        row["error"] = (p.failure.detail[:300] if p and p.failure else f"no plan (last pause: {pause and pause.get('type')})")
        row["total_cost"] = round(getattr(await _usage(graph, config), "estimated_cost_usd", 0.0), 4)
        return row
    usage = await _usage(graph, config)
    row["plan_cost"] = round(getattr(usage, "estimated_cost_usd", 0.0) - row["chat_cost"], 4)
    row["plan_pages"] = len(pause.get("pages") or [])
    if not build:
        row["stopped_at"] = "plan screen (--no-build)"
        row["total_cost"] = round(getattr(usage, "estimated_cost_usd", 0.0), 4)
        return row

    # 3. approve: the build, with its progress lines timed (the longest silent wait)
    t, lines, last_event, longest_quiet = time.perf_counter(), [], time.perf_counter(), 0.0
    async for event in graph.astream(Command(resume={"decision": "approve", "change_text": None}), config,
                                     stream_mode="custom", subgraphs=True):
        event = event[1] if isinstance(event, tuple) else event
        now = time.perf_counter()
        longest_quiet, last_event = max(longest_quiet, now - last_event), now
        if isinstance(event, dict) and (event.get("message") or event.get("label")):
            lines.append(event.get("message") or event.get("label"))
    row["build_seconds"] = round(time.perf_counter() - t, 1)
    row["longest_quiet_seconds"] = round(longest_quiet, 1)
    values = (await graph.aget_state(config)).values
    arts = values.get("artifacts") or {}
    row["statuses"] = {a: getattr(arts[a], "status", None) for a in arts}
    stored = file_store.active_store().read(rid)
    summary = json.loads(stored.get("forge/integration.json") or "{}")
    live = summary.get("live")
    row.update(checks_passed=summary.get("passed", 0), checks=summary.get("total", 0),
               failed_checks=[c["message"] for c in summary.get("checks", []) if not c["ok"]],
               live=None if live is None else all(s["ok"] for s in live), live_steps=live,
               ready=any("Your site is ready" in line for line in lines),
               problems=[m for m in lines if "fail" in m.lower() or "bug" in m.lower()][:8], lines=lines[-40:])
    control = values.get("control")
    row["failed"] = bool(control and control.failed)
    row["failure"] = (control.failure_reason or "")[:300] if control else ""
    row["total_cost"] = round(getattr(values.get("usage"), "estimated_cost_usd", 0.0), 4)
    row["stopped_at"] = "built" if row["ready"] and not row["failed"] else "build"
    row["seconds"] = round(time.perf_counter() - started, 1)
    return row


def verdict(row: dict) -> str:
    """Pass when the chat refused only what it should (only U12, only the payment) and, when built, the site is ready
    with every integration and live check passing."""
    refused = row.get("refused") or []
    wrong_refusal = (row["id"] != "U12" and refused) or (row["id"] == "U12" and not any(
        "pay" in (r["asked"] + r["reason"]).lower() for r in refused))
    if wrong_refusal:
        return "FAIL (refusal)"
    features = row.get("features") or []
    if len(features) != len(set(features)):
        return "FAIL (duplicate parts)"
    if row.get("error") and row.get("stopped_at") in ("chat", "plan"):
        return f"FAIL ({row['stopped_at']})"
    if row.get("stopped_at") == "plan screen (--no-build)":
        return "pass (chat+plan)"
    if row.get("stopped_at") != "built":
        return "FAIL (build)"
    if row.get("checks") and row["checks_passed"] != row["checks"]:
        return "FAIL (checks)"
    if row.get("live") is False:
        return "FAIL (live)"
    return "pass"


def report(rows: list[dict], build: bool) -> str:
    out = [f"# Acceptance run, {datetime.now():%Y-%m-%d %H:%M}", "",
           f"12 unusual requests (contract section 8), {'every switch on (database, build gate, live preview)' if build else 'chat and plan only'}. "
           "Simulated owner: presses \"you decide\" or the first quick reply; confirms; approves.", "",
           "| Req | Verdict | Questions | Chat requests / owner msgs | Chat $ | Refused | Plan s | Build s | Quiet s | Checks | Live | Total $ |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if "fatal" in r:
            out.append(f"| {r['id']} | CRASH: {r['fatal']} |||||||||||")
            continue
        refused = "; ".join(x["asked"] for x in r.get("refused") or []) or "-"
        out.append(f"| {r['id']} | {verdict(r)} | {r.get('questions', '-')} | {r.get('chat_requests', '-')} / "
                   f"{r.get('owner_messages', '-')} | {r.get('chat_cost', 0):.3f}{' (over)' if r.get('chat_cost', 0) > CHAT_BUDGET else ''} "
                   f"| {refused} | {r.get('plan_seconds', '-')} | {r.get('build_seconds', '-')} | {r.get('longest_quiet_seconds', '-')} "
                   f"| {r.get('checks_passed', '-')}/{r.get('checks', '-')} | {r.get('live', '-')} | {r.get('total_cost', 0):.3f} |")
    done = [r for r in rows if "fatal" not in r]
    if done:
        avg = lambda key: sum(r.get(key) or 0 for r in done) / len(done)  # noqa: E731
        msgs = sum(r.get("owner_messages") or 0 for r in done)
        out += ["", f"- Passed: {sum(verdict(r).startswith('pass') for r in done)} of {len(rows)}.",
                f"- Chat: average ${avg('chat_cost'):.3f} (budget ${CHAT_BUDGET}); "
                f"{sum(r.get('chat_requests') or 0 for r in done) / max(1, msgs):.2f} model requests per owner message; "
                f"average {avg('questions'):.1f} questions.",
                f"- Planning: average {avg('plan_seconds'):.0f} s. Build: average {avg('build_seconds'):.0f} s.",
                f"- Total model cost per site: average ${avg('total_cost'):.3f} (budget ${SITE_BUDGET} with 2 custom parts)."]
        for r in done:
            if r.get("error") or r.get("failed_checks") or r.get("failure"):
                out.append(f"- {r['id']}: {r.get('error') or r.get('failure') or ''} {'; '.join(r.get('failed_checks') or [])}".rstrip())
    return "\n".join(out) + "\n"


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--no-build", action="store_true")
    args = parser.parse_args()
    build = not args.no_build
    cases = [c for c in json.loads(CASES.read_text(encoding="utf-8"))["requests"] if not args.ids or c["id"] in args.ids]
    server = url = None
    if build:
        import run_integration_eval as rie                   # the throwaway project and site-data API helpers
        if not settings.TEST_DATABASE_URL:
            raise SystemExit("TEST_DATABASE_URL is not set: the sites are built into the test database")
        url = provision.plain_url(settings.TEST_DATABASE_URL)
        settings.SITE_DB_URL = url
        database_agent.app_url = lambda: url
        site_data.use_pool(None)
        site_data.pool(url)
        server = rie.forge_api(url)
    graph = build_forge_graph().compile(
        checkpointer=InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())))
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
    json_out = ROOT / "scripts" / "runs" / f"acceptance_{stamp}.json"
    md_out = ROOT / "docs" / "eval-runs" / f"acceptance-{datetime.now():%Y-%m-%d-%H%M}.md"
    json_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for case in cases:                                         # one at a time: one live preview at a time
        user = project = None
        try:
            if build:
                user, project = rie.throwaway_project(url, case["id"])
            row = await run_one(graph, case, project or "acceptance", build)
        except Exception as error:                             # a crash is a result too
            row = {"id": case["id"], "fatal": f"{type(error).__name__}: {error}"[:300],
                   "traceback": traceback.format_exc()[-4000:]}
        finally:
            preview.stop_all()
            if user:
                rie.remove_project(url, user, project)
        rows.append(row)
        print(f"{row['id']}: {row.get('fatal') or verdict(row)}  chat ${row.get('chat_cost', 0):.3f}  "
              f"total ${row.get('total_cost', 0):.3f}  {row.get('seconds', row.get('chat_seconds', '-'))} s", flush=True)
        json_out.write_text(json.dumps(rows, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        md_out.write_text(report(rows, build), encoding="utf-8")
    if server:
        server.should_exit = True
    print(f"\nSaved: {md_out}\n       {json_out}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--no-build" not in args:
        from pg_support import migrate_test_database
        migrate_test_database()                                # alembic runs its own event loop: before ours
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
