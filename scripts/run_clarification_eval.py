# D:\FYP\FORGE-1\scripts\run_clarification_eval.py
"""
Run the owner test set (scripts/owner_requests.json) through the REAL Clarification Agent and report the three
numbers of the clarification quality plan: redundant questions (0), requests accounted for (100%), internal notes
shown to the owner (0). The simulated owner takes the recommended option of every question and stops at the
confirmation screen (no planning, no build). Real model calls are made (uses credits: about $0.03-$0.05 per request).
Only run it when the owner of the project has said so.

Run from the FORGE-1 folder with LLM_PROVIDER=claude in .env:
    .venv\\Scripts\\python.exe scripts\\run_clarification_eval.py                 # every request
    .venv\\Scripts\\python.exe scripts\\run_clarification_eval.py --only R1,R6
Results: scripts/runs/clarification_<time>.json (gitignored) and a summary table in the terminal.
The recorded model answers in owner_requests.json are what the offline tests use; a live line whose wording differs
from the recorded one is listed under missing_lines so a person can judge it.
"""
import argparse
import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer  # noqa: E402

import clarification_metrics as metrics  # noqa: E402
from agents.gateway import provider  # noqa: E402
from agents.orchestrator import build_forge_graph  # noqa: E402
from agents.state import RequestInfo, initial_state, msgpack_allowlist  # noqa: E402

OUTPUT_DIR = ROOT / "scripts" / "runs"   # gitignored


def run_one(graph, request: dict) -> dict:
    rid = f"clar_eval_{request['id']}_{uuid.uuid4().hex[:6]}"
    config = {"configurable": {"thread_id": rid}}
    state = initial_state(RequestInfo(request_id=rid, user_id="eval", project_id="eval", prompt=request["text"],
                                      created_at=datetime.now(timezone.utc)))
    started, error, asked, screen = time.perf_counter(), None, [], None
    try:
        asked, screen = metrics.drive(graph, config, graph.invoke(state, config))
    except Exception as e:   # an outage or a bug is a result too; keep going with the other requests
        error = f"{type(e).__name__}: {e}"[:300]
    report = metrics.measure(request, asked, screen, fuzzy=True)
    usage = graph.get_state(config).values.get("usage")
    report["cost_usd"] = round(usage.estimated_cost_usd, 4) if usage else 0.0
    report.update(error=error, seconds=round(time.perf_counter() - started, 1), clean=metrics.clean(report))
    print(f"  {request['id']}: {'clean' if report['clean'] else 'NOT CLEAN'}, "
          f"{len(asked)} questions, accounted {report.get('accounted', '-')}, {report['seconds']}s, ${report['cost_usd']:.3f}")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="comma-separated request ids, e.g. R1,R6")
    only = set(filter(None, (parser.parse_args().only or "").split(",")))
    requests = [r for r in metrics.load_requests() if not only or r["id"] in only]
    serde = JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())
    graph = build_forge_graph().compile(checkpointer=InMemorySaver(serde=serde))
    print(f"Provider: {provider()}, {len(requests)} requests")
    rows = [run_one(graph, r) for r in requests]
    redundant = sum(len(r.get("redundant", [])) for r in rows)
    notes = sum(len(r.get("internal_notes", [])) for r in rows)
    wanted = sum(len(r["expect"]["lines"]) for r in requests)
    found = sum(int(r["accounted"].split("/")[0]) for r in rows if "accounted" in r)
    print(f"\nRedundant questions: {redundant} (want 0)\nRequests accounted for: {found}/{wanted} (want all)\n"
          f"Internal notes shown: {notes} (want 0)\nClean requests: {sum(r['clean'] for r in rows)}/{len(rows)}\n"
          f"Cost: ${sum(r['cost_usd'] for r in rows):.3f}, time {sum(r['seconds'] for r in rows):.0f}s")
    OUTPUT_DIR.mkdir(exist_ok=True)
    out = OUTPUT_DIR / f"clarification_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps({"provider": provider(), "rows": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
