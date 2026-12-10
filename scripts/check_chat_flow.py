# D:\FYP\FORGE-1\scripts\check_chat_flow.py
"""
Paid check of the whole clarification chat with the real model (forge-chatbot Day 7/8). Runs a few different
businesses through the chat graph in memory; the owner's replies are fixed lines, so only the chat agent and the
promise check call the model. Stops at the summary (nothing is planned or built). Prints the chat, the summary's
"heard" lines and the cost. Needs LLM_PROVIDER and its key in .env. About $0.02 to $0.04 per case.

    python scripts/check_chat_flow.py            # the 5 quick cases below
    python scripts/check_chat_flow.py 2 3        # only these case numbers
    python scripts/check_chat_flow.py main       # the main test set (scripts/chat_cases.py), what MUST happen printed under each
    python scripts/check_chat_flow.py main 1 4   # only these main cases
    python scripts/check_chat_flow.py old main   # the same cases through the OLD fixed questions (side-by-side table)
    add --judge to also ask a model whether each question was specific (a few cents more)

Each case ends with a PASS/FAIL line (turns, refused tool calls, unresolved promises; scripts/chat_checks.py).
"""
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer  # noqa: E402
from langgraph.types import Command  # noqa: E402

import chat_checks  # noqa: E402
from agents.orchestrator import build_forge_graph  # noqa: E402
from agents.state import Limits, RequestInfo, RunConfig, initial_state, msgpack_allowlist  # noqa: E402

CASES = [
    ("salon asks for product delivery",
     "I run a ladies salon in Gulberg Lahore. Customers should book haircuts online and I also want home delivery of my hair products.",
     ["Yes, that works for me", "Monday to Saturday, 10 am to 8 pm", "Looks good, you decide the rest"]),
    ("cloud kitchen with order status",
     "I have a small cloud kitchen in Lahore. Customers order online and I want to see each order and mark it as preparing or out for delivery.",
     ["Delivery only, within 5 km", "Yes please", "You decide the rest"]),
    ("online tutor, payments and live video",
     "I teach Quran online to kids. Parents should pay monthly by card on the site and watch live class video there.",
     ["OK, skip what you cannot do", "Just a contact form and my timings", "You decide the rest"]),
    ("not a website", "What is the weather in Lahore today?", []),
    ("very vague", "a website for my shop", ["It sells shoes", "Just to show my shoes and my shop address", "You decide the rest"]),
]


def run_case(graph, title: str, prompt: str, owner_lines: list[str], must: str = "", old: bool = False,
             judge: bool = False) -> float:
    log = chat_checks.ToolLog()
    with log:
        return _run_case(graph, title, prompt, owner_lines, must, old, judge, log)


def _run_case(graph, title, prompt, owner_lines, must, old, judge, log) -> float:
    questions: list[str] = []
    final: dict | None = None
    print(f"\n=== {title} ===\nOWNER: {prompt}")
    if must:
        print(f"MUST: {must}")
    rid = f"chk_{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": rid}}
    state = initial_state(RequestInfo(request_id=rid, user_id="check", project_id="check", prompt=prompt,
                                      created_at=datetime.now(timezone.utc)), RunConfig(limits=Limits(chat_agent=not old)))
    result = graph.invoke(state, config)
    seen, turns = 1, 0
    while True:
        pause = (result.get("__interrupt__") or [None])[0]
        pause = pause.value if pause else None
        if pause is None:
            print(f"ENDED without a pause: status={result.get('status')} reply={getattr(result.get('clarification'), 'reply', None)}")
            break
        if pause["type"] == "chat":
            for m in pause["messages"][seen:]:
                print(f"{m['who'].upper()}: {m['text']}  {m.get('quick_replies') or ''}")
                if m['who'] == 'forge' and '?' in m['text']:
                    questions.append(m['text'])
            seen = len(pause["messages"])
            turns += 1
            if turns > 8:
                print("STOP: more than 8 chat turns")
                break
            line = owner_lines.pop(0) if owner_lines else "Looks good, you decide the rest"
            print(f"OWNER: {line}")
            seen += 1
            result = graph.invoke(Command(resume={"text": line}), config)
            continue
        if pause["type"] == "question":                  # the old path (chat_agent off): answer with the first option
            options = pause.get("options") or []
            print(f"FORGE (question {pause['number']}): {pause['text']} {[o['label'] for o in options]}")
            answer = ({"question_id": pause["question_id"], "kind": "option", "option_ids": [options[0]["option_id"]]} if options
                      else {"question_id": pause["question_id"], "kind": "other", "text": owner_lines.pop(0) if owner_lines else "Looks good"})
            print(f"OWNER: {answer.get('text') or options[0]['label']}")
            turns += 1
            if turns > 12:
                print("STOP: more than 12 questions")
                break
            result = graph.invoke(Command(resume=answer), config)
            continue
        if pause["type"] == "confirmation":
            final = pause
            print("--- SUMMARY ---\n" + pause["summary"])
            for h in pause.get("heard") or []:
                print(f"  heard [{h['status']}] {h['asked']}: {h['detail']}")
            for n in pause.get("limits_notice") or []:
                print(f"  limit: {n['asked']} - {n['reason']} (instead: {n['alternative']})")
            for a in (pause.get("assumptions") or []) + (pause.get("please_check") or []):
                print(f"  assumption: {a}")
            print("  features:", [f["name"] for f in pause["features"]])
        else:
            print("OTHER pause:", pause.get("type"))
        break
    usage = result.get("usage")
    try:                                              # a paused chat keeps its usage in the clarification subgraph
        inner = graph.get_state(config, subgraphs=True).tasks[0].state.values.get("usage")
        usage = inner or usage
    except Exception:  # noqa: BLE001
        pass
    cost = getattr(usage, "estimated_cost_usd", 0.0) if usage else 0.0
    report = chat_checks.check(turns, log, final)
    print(report.line())
    if judge and questions:
        specific, total, vague = chat_checks.judge_specific(questions)
        print(f"specific questions: {specific} of {total}" + (f"; vague: {vague}" if vague else ""))
    print(f"cost so far: ${cost:.4f}")
    return cost


def main() -> int:
    args = sys.argv[1:]
    old = "old" in args
    judge = "--judge" in args
    main_set = "main" in args
    numbers = {int(a) for a in args if a.isdigit()}
    if main_set:
        from chat_cases import MAIN
        cases = [(t, p, lines, must) for t, p, lines, must in MAIN]
    else:
        cases = [(t, p, lines, "") for t, p, lines in CASES]
    wanted = numbers or set(range(1, len(cases) + 1))
    graph = build_forge_graph().compile(checkpointer=InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())))
    total = 0.0
    for i, (title, prompt, lines, must) in enumerate(cases, 1):
        if i in wanted:
            total += run_case(graph, f"{'OLD ' if old else ''}{title if main_set else f'{i}. {title}'}", prompt, list(lines), must, old, judge)
    print(f"\nTOTAL reported cost: ${total:.4f} (the llm_calls table, if the database is on, is the real record)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
