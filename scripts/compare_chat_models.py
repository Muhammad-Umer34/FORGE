"""Which model should the chat run on? (D-327). Paid: about $0.20 to $0.50 in all. Run on the PC that runs FORGE:

    python scripts/compare_chat_models.py                       # the three models below
    python scripts/compare_chat_models.py gemini-3.5-flash-lite # only these

For each model it times (1) the first reply to "hi", (2) the first reply to a long real request (the restaurant),
and (3) three whole chats up to the summary (scripts/check_chat_flow.py cases 1, 2 and 5): seconds, cost, chat turns,
whether the summary was reached. The chat prompt, tools and thinking setting are FORGE's own. One line per run."""
import contextlib
import io
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer  # noqa: E402

import check_chat_flow as flow  # noqa: E402
from agents.orchestrator import build_forge_graph  # noqa: E402
from agents.state import Limits, RequestInfo, RunConfig, initial_state, msgpack_allowlist  # noqa: E402

MODELS = ["gemini-4-hydrogen", "gemini-3.5-flash-lite", "gemini-3.8-flash"]
LONG = ("I have a fast food restaurant with two branches in Lahore. I want a website where customers can see my menu and "
        "order, and I deliver within 5 km of each branch. Customers should be able to track their order, and I want to "
        "change each order's status. The menu has many categories.")


def graph():
    return build_forge_graph().compile(checkpointer=InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())))


def first_reply(prompt: str) -> tuple[float, str]:
    rid = f"cmp_{uuid.uuid4().hex[:8]}"
    state = initial_state(RequestInfo(request_id=rid, user_id="cmp", project_id="cmp", prompt=prompt,
                                      created_at=datetime.now(timezone.utc)), RunConfig(limits=Limits(chat_agent=True)))
    t = time.perf_counter()
    result = graph().invoke(state, {"configurable": {"thread_id": rid}})
    seconds = time.perf_counter() - t
    pause = (result.get("__interrupt__") or [None])[0]
    pause = pause.value if pause else {}
    msgs = pause.get("messages") or []
    return seconds, (msgs[-1]["text"][:110] if msgs else str(pause.get("type")))


def main() -> int:
    models = [a for a in sys.argv[1:] if not a.isdigit()] or MODELS
    rows = []
    for model in models:
        os.environ["CLARIFICATION_CHAT_MODEL"] = model
        print(f"\n##### {model}  (thinking: {os.getenv('CHAT_THINKING_LEVEL', 'low')})", flush=True)
        for label, prompt in (("first reply to 'hi'", "hi"), ("first reply to the long restaurant request", LONG)):
            try:
                s, text = first_reply(prompt)
                print(f"{label:<46}{s:7.1f} s   FORGE: {text}", flush=True)
                rows.append((model, label, s, 0.0, ""))
            except Exception as error:  # noqa: BLE001
                print(f"{label:<46}FAILED {type(error).__name__}: {str(error)[:120]}", flush=True)
        for number in (1, 2, 5):
            title, prompt, lines = flow.CASES[number - 1]
            buf = io.StringIO()
            t = time.perf_counter()
            try:
                with contextlib.redirect_stdout(buf):
                    cost = flow.run_case(graph(), f"{number}. {title}", prompt, list(lines))
                seconds, out = time.perf_counter() - t, buf.getvalue()
                turns = out.count("\nFORGE:") + out.count("\nFORGE (")
                ok = "--- SUMMARY ---" in out
                print(f"whole chat {number} ({title[:28]}){'':<6}{seconds:7.1f} s  ${cost:.3f}  {turns} forge messages  summary reached: {ok}", flush=True)
            except Exception as error:  # noqa: BLE001
                print(f"whole chat {number} FAILED {type(error).__name__}: {str(error)[:120]}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
