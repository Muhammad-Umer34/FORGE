# D:\FYP\FORGE-1\scripts\clarification_metrics.py
"""
Measuring the Clarification Agent on the owner test set (clarification quality plan, Day 5): used by the offline tests
(recorded model answers) and by scripts/run_clarification_eval.py (the real model). No model calls here.

Three numbers per request, each with the plain list of what failed:
- redundant questions: questions the owner's own words already answered (must be 0);
- requests accounted for: expected lines of "What we heard from you" that are on the screen with the right mark (100%);
- internal notes shown to the owner: component ids, table.field names or developer wording in owner-facing text (0).
"""
import json
import re
from pathlib import Path

from langgraph.types import Command

from agents.catalogue import load_catalogue
from agents.planning import data_patterns

REQUESTS = Path(__file__).resolve().parent / "owner_requests.json"
_WORDS = re.compile(r"\b(confirm how|todo|tbd|component|tier|library|recipe|capability|schema|json)\b", re.I)


def load_requests() -> list[dict]:
    return json.loads(REQUESTS.read_text(encoding="utf-8"))["requests"]


def pending(result) -> dict | None:
    interrupts = result.get("__interrupt__") or []
    return interrupts[0].value if interrupts else None


def pick(question: dict) -> dict:
    """The simulated owner: the recommended option, else the first one."""
    options = question["options"]
    chosen = next((o for o in options if o.get("recommended")), options[0])
    return {"question_id": question["question_id"], "kind": "option", "option_ids": [chosen["option_id"]]}


def drive(graph, config, result, limit: int = 12) -> tuple[list[dict], dict | None]:
    """Answer every question until the confirmation screen. Returns (the questions asked, the screen)."""
    asked = []
    for _ in range(limit):
        shown = pending(result)
        if not shown:
            return asked, None
        if shown.get("type") == "question":
            asked.append(shown)
            result = graph.invoke(Command(resume=pick(shown)), config)
        elif shown.get("type") == "confirmation":
            return asked, shown
        else:
            return asked, None
    return asked, None


def owner_strings(asked: list[dict], screen: dict) -> list[str]:
    """Everything the owner reads on the way and on the summary, apart from the theme cards."""
    out = [q["text"] for q in asked] + [o["label"] for q in asked for o in q["options"]]
    out += [screen["summary"], *screen["assumptions"], *screen["please_check"]]
    out += [e["reason"] for e in screen["extras"]] + [e["name"] for e in screen["extras"]]
    out += [f"{u['reason']} {u['alternative']}" for u in screen["limits_notice"]]
    out += [c["how"] for c in screen.get("covered_notice", [])]
    out += [f"{h['asked']} {h['detail']}" for h in screen.get("heard", [])]
    return out


def internal_notes(texts: list[str]) -> list[str]:
    cat = load_catalogue()
    ids = {i for i in [*cat.features, *cat.components, *cat.capabilities] if "-" in i}
    fields = set(data_patterns.switch_fields())
    return [t for t in texts if _WORDS.search(t) or any(i in t for i in ids | fields)]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", text.lower())}


def _met(wanted: tuple[str, str], screen: dict, fuzzy: bool) -> bool:
    """A live model words a line its own way: with `fuzzy`, the same mark and half of the expected words is enough."""
    if not fuzzy:
        return wanted in {(h["asked"], h["status"]) for h in screen.get("heard", [])}
    need = _words(wanted[0])
    return any(h["status"] == wanted[1] and len(need & _words(f"{h['asked']} {h.get('detail', '')}")) * 2 >= len(need)
               for h in screen.get("heard", []))


def measure(request: dict, asked: list[dict], screen: dict | None, fuzzy: bool = False) -> dict:
    expect = request["expect"]
    if screen is None:
        return {"id": request["id"], "reached_summary": False}
    heard = {w for w in [(x["asked"], x["status"]) for x in expect["lines"]] if _met(w, screen, fuzzy)}
    wanted = [(x["asked"], x["status"]) for x in expect["lines"]]
    shown = {f["id"] for f in screen["features"]}
    return {
        "id": request["id"],
        "reached_summary": True,
        "questions": [q["slot"] for q in asked],
        "heard": [[h["asked"], h["status"]] for h in screen.get("heard", [])],
        "redundant": [q["slot"] for q in asked if q["slot"] in expect.get("no_question", [])],
        "missing_lines": [w for w in wanted if w not in heard],
        "accounted": f"{len(wanted) - len([w for w in wanted if w not in heard])}/{len(wanted)}",
        "missing_features": [f for f in expect.get("features", []) if f not in shown],
        "missing_suggestions": [f for f in expect.get("suggested", []) if f not in {e["id"] for e in screen["extras"]}],
        "not_asked": [s for s in expect.get("asked_exactly", []) if s not in [q["slot"] for q in asked]],
        "internal_notes": internal_notes(owner_strings(asked, screen)),
    }


def clean(report: dict) -> bool:
    return bool(report.get("reached_summary")) and not any(
        report[k] for k in ("redundant", "missing_lines", "missing_features", "missing_suggestions", "not_asked", "internal_notes"))
