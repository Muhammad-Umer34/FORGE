"""
Paid measurement of the clarification chat on the 12 shared acceptance requests (scripts/unusual_requests.json, shared
contract section 8; Plan B phase 4). Each request goes through the chat graph in memory; the owner answers every
question with "You decide" (or the first button). Stops at the summary: nothing is planned or built.

Writes docs/eval-runs/chat-<date>.md with, per request: model requests, owner messages, questions asked, cost, what was
refused, and whether the summary opened. Needs LLM_PROVIDER and its key in .env (about $0.01 to $0.05 per request).

    python scripts/measure_chat.py            # all 12
    python scripts/measure_chat.py U03 U12    # only these
"""
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer  # noqa: E402
from langgraph.types import Command  # noqa: E402

from agents.orchestrator import build_forge_graph  # noqa: E402
from agents.state import Limits, RequestInfo, RunConfig, initial_state, msgpack_allowlist  # noqa: E402

MAX_TURNS = 8
BUDGET = 0.05            # shared contract section 7: clarification cost per request


def _usage(graph, config, result):
    try:                                              # a paused chat keeps its usage in the clarification subgraph
        return graph.get_state(config, subgraphs=True).tasks[0].state.values.get("usage") or result.get("usage")
    except Exception:  # noqa: BLE001
        return result.get("usage")


def measure(graph, case: dict) -> dict:
    rid = f"msr_{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": rid}}
    state = initial_state(RequestInfo(request_id=rid, user_id="measure", project_id="measure", prompt=case["text"],
                                      created_at=datetime.now(timezone.utc)), RunConfig(limits=Limits(chat_agent=True)))
    result = graph.invoke(state, config)
    owner_messages, questions, summary = 1, 0, None
    for _ in range(MAX_TURNS):
        pause = (result.get("__interrupt__") or [None])[0]
        pause = pause.value if pause else None
        if not pause or pause["type"] != "chat":
            summary = pause if pause and pause["type"] == "confirmation" else None
            break
        last = pause["messages"][-1]
        questions += last["text"].count("?")
        buttons = pause.get("quick_replies") or []
        answer = next((b for b in buttons if "decide" in b.lower()), buttons[0] if buttons else "You decide the rest.")
        owner_messages += 1
        result = graph.invoke(Command(resume={"text": answer}), config)
    usage = _usage(graph, config, result)
    return {"id": case["id"], "requests": getattr(usage, "calls", 0) if usage else 0, "owner_messages": owner_messages,
            "questions": questions, "cost": getattr(usage, "estimated_cost_usd", 0.0) if usage else 0.0,
            "refused": [n["asked"] for n in (summary or {}).get("limits_notice", [])],
            "summary": summary is not None}


def main() -> int:
    wanted = set(sys.argv[1:])
    cases = [c for c in json.loads((ROOT / "scripts/unusual_requests.json").read_text(encoding="utf-8"))["requests"]
             if not wanted or c["id"] in wanted]
    graph = build_forge_graph().compile(
        checkpointer=InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())))
    rows = []
    for case in cases:
        try:
            row = measure(graph, case)
        except Exception as error:  # noqa: BLE001: one broken case does not stop the run
            row = {"id": case["id"], "error": f"{type(error).__name__}: {error}"[:200]}
        rows.append(row)
        print(json.dumps(row))
    done = [r for r in rows if "error" not in r]
    lines = [f"# Clarification chat on the acceptance set, {datetime.now():%Y-%m-%d %H:%M}", "",
             "| Request | Model requests | Owner messages | Questions | Cost (USD) | Refused | Summary |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['id']} | error: {r['error']} |||||| " if "error" in r else
                     f"| {r['id']} | {r['requests']} | {r['owner_messages']} | {r['questions']} | {r['cost']:.4f}"
                     f"{' (over)' if r['cost'] > BUDGET else ''} | {', '.join(r['refused']) or '-'} | {'yes' if r['summary'] else 'no'} |")
    if done:
        lines += ["", f"Average cost ${sum(r['cost'] for r in done) / len(done):.4f}; average requests per owner message "
                      f"{sum(r['requests'] for r in done) / sum(r['owner_messages'] for r in done):.2f}; "
                      f"over budget: {sum(r['cost'] > BUDGET for r in done)} of {len(done)}."]
    out = ROOT / "docs" / "eval-runs" / f"chat-{datetime.now():%Y-%m-%d-%H%M}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"written {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
