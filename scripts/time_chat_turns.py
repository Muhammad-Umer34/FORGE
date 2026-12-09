"""Real time of each chat turn with the real models (D-331). Paid, about $0.05 for the default script.
Run on the machine that runs FORGE, with the same .env:   python scripts/time_chat_turns.py [--no-front] [--runs 2]
For every owner message it prints: seconds until the first words appeared (streamed front reply), seconds until the
whole reply, who answered (front model or agent), and each model call (model, seconds, cost).
Stops at the summary or after the script's messages. Nothing is planned or built."""
import argparse
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer  # noqa: E402
from langgraph.types import Command  # noqa: E402

from agents import gateway  # noqa: E402
from agents.orchestrator import build_forge_graph  # noqa: E402
from agents.state import Limits, RequestInfo, RunConfig, initial_state, msgpack_allowlist  # noqa: E402

SCRIPT = [
    ("greeting", "hi"),
    ("small talk", "thanks, what can you do for me?"),
    ("normal", "I run a small bakery in Johar Town Lahore. People should be able to order cakes on the site."),
    ("normal", "They pick up the cake. We are open 10 am to 8 pm, Monday to Saturday."),
]


def turn(graph, config, first: bool, text: str):
    calls, started, firsts = [], time.perf_counter(), []
    with gateway.recording(calls.append):
        source = (initial if first else Command(resume={"text": text}))
        for chunk in graph.stream(source, config, stream_mode="custom", subgraphs=True):
            part = chunk[1] if isinstance(chunk, tuple) else chunk
            if isinstance(part, dict) and part.get("stream") and not firsts:
                firsts.append(time.perf_counter() - started)
    return time.perf_counter() - started, (firsts[0] if firsts else None), calls


def main() -> None:
    global initial
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-front", action="store_true")
    ap.add_argument("--runs", type=int, default=1)
    args = ap.parse_args()
    if args.no_front:
        import os
        os.environ["FRONT_REPLY"] = "off"
    print(f"provider={gateway.provider()} chat={gateway.model_for('clarification_chat')} "
          f"front={'off' if not gateway.front_enabled() else gateway.model_for('clarification_front')} "
          f"thinking={gateway.chat_thinking_level()}")
    gateway.warm_up(("clarification_chat", "clarification_front") if gateway.front_enabled() else ("clarification_chat",))
    serde = JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())
    total = 0.0
    for run in range(args.runs):
        graph = build_forge_graph().compile(checkpointer=InMemorySaver(serde=serde))
        rid = f"time_{uuid.uuid4().hex[:8]}"
        config = {"configurable": {"thread_id": rid}}
        initial = initial_state(RequestInfo(request_id=rid, user_id="t", project_id="t", prompt=SCRIPT[0][1],
                                            created_at=datetime.now(timezone.utc)), RunConfig(limits=Limits(chat_agent=True)))
        print(f"\n--- run {run + 1} ---")
        for n, (kind, text) in enumerate(SCRIPT):
            seconds, first, calls = turn(graph, config, n == 0, text)
            snap = graph.get_state(config, subgraphs=True)
            values = snap.tasks[0].state.values if snap.tasks else {}
            c = values.get("clarification")
            reply = c.chat[-1].text if c and c.chat else "(no reply)"
            cost = sum(r.cost_usd or 0 for r in calls)
            total += cost
            who = "front" if calls and all(r.task == "clarification_front" for r in calls) else "agent"
            print(f"[{kind:<10}] {text[:48]!r}\n   total {seconds:5.1f} s | first words {'%.1f s' % first if first else '-':>7} | "
                  f"answered by {who} | {len(calls)} calls | ${cost:.4f}")
            for r in calls:
                print(f"      {r.task:<20}{(r.model_used or r.model):<26}{(r.latency_ms or 0) / 1000:5.1f} s  "
                      f"in {r.input_tokens or 0} out {r.output_tokens or 0}  cached {r.cached_tokens or 0}")
            print(f"   FORGE: {reply[:140]}")
    print(f"\nTotal cost ${total:.4f}")


initial = None
if __name__ == "__main__":
    main()
