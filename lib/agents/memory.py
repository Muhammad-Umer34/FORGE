"""
The conversation of one project as text for a model: what the owner asked, what FORGE replied and what became of it.

Everything comes from the saved requests (the worker reads them; nothing here touches the database). What happened to a
request is worked out by code, never by a model. Keys are removed again from every text, because the database keeps a
message as it was typed.
"""
import json
import re

from lib.backend.secret_scan import scrub

# Bytes and not characters, so scripts that take more tokens (Urdu) count for more. About 20,000 tokens of English.
MAX_BYTES = 80_000
EXACT = 10                             # the newest requests always keep FORGE's full reply
RESULT = {"done": "done", "failed": "failed, not in the site", "cancelled": "stopped by the owner", "answered": "answered"}
KIND = {"new_site": "build", "edit": "change", "question": "question", "restore": "undo"}


def _line(text: str) -> str:
    """One line without keys, so no text can look like the start of another entry."""
    return " ".join(scrub(text or "")[0].split())


def _undone(runs: list[dict], states: list[dict]) -> tuple[set[int], dict[int, int]]:
    """(the requests whose change is not in the site now, undo request -> the request it went back to)."""
    active: list[int] = []
    left_by: dict[str, tuple[int, list[int]]] = {}         # version -> (the request that made it, what the site then had)
    back: dict[int, int] = {}
    for n, (run, state) in enumerate(zip(runs, states)):
        if run["status"] != "done":
            continue
        if state.get("restore"):
            if state["restore"] in left_by:
                back[n], active = left_by[state["restore"]]
            continue
        active = [*active, n]
        if state.get("version"):
            left_by[state["version"]] = (n, active)
    changed = {n for n, (r, s) in enumerate(zip(runs, states)) if r["status"] == "done" and not s.get("restore")}
    return changed - set(active), back


def conversation(runs: list[dict], plan_changes: dict[str, list[str]] | None = None) -> str:
    """`runs`: the project's earlier requests, oldest first, as rows of `runs`. `plan_changes`: run id -> the changes the
    owner asked for in the plan. Empty when there is nothing yet."""
    states = [json.loads(r["state"] or "{}") for r in runs]
    undone, back = _undone(runs, states)
    entries: list[tuple[str, str]] = []                    # (the owner's part, FORGE's reply)
    for n, (run, state) in enumerate(zip(runs, states)):
        if n + 1 < len(runs) and run["status"] in ("failed", "cancelled") and runs[n + 1]["message"] == run["message"]:
            continue                                       # "Try again": the same request is shown once, with its last result
        result = "undone, not in the site now" if n in undone else RESULT.get(run["status"], run["status"])
        said = f"Go back to the site as it was after #{back[n] + 1}" if n in back else _line(run["message"])
        lines = [f"#{n + 1}, {run['created_at'][:10]}, {KIND.get(state.get('kind', ''), 'request')}, {result}", f"Owner: {said}"]
        lines += [f"Owner, answering FORGE: {_line(state['answers']).removeprefix("The owner's answers: ")}"] if state.get("answers") else []
        lines += [f"Owner, about the plan: {_line(change)}" for change in (plan_changes or {}).get(run["id"], [])]
        entries.append(("\n".join(lines), "" if n in back else _line(run["summary"] or run["failure"])))
    return _fit(entries)


def _fit(entries: list[tuple[str, str]]) -> str:
    def text(items: list[tuple[str, str]]) -> str:
        return "\n\n".join(owner + (f"\nFORGE: {reply}" if reply else "") for owner, reply in items)

    if len(text(entries).encode()) <= MAX_BYTES:
        return text(entries)
    old = [(owner, reply.split(". ")[0][:200]) for owner, reply in entries[:-EXACT]]
    entries = old + entries[-EXACT:]
    # shortcut: past the limit the oldest requests after the first are left out; replace it with summaries of the old
    # part when a real project gets this long
    left_out = 0
    while len(entries) > EXACT + 1 and len(text(entries).encode()) > MAX_BYTES:
        del entries[1]
        left_out += 1
    if left_out:
        entries.insert(1, (f"[{left_out} older requests are left out here]", ""))
    return text(entries)


def owner_rules(history: str, quotes: list[str]) -> list[str]:
    """The quotes that really are the owner's own words. A model may not invent a rule."""
    said = [line.split(": ", 1)[1].lower() for line in history.splitlines() if line.startswith("Owner") and ": " in line]
    kept = []
    for quote in quotes:
        words = re.sub(r"^Owner[^:]{0,20}: ", "", " ".join(quote.split())).strip(" \"'")
        if words and words not in kept and any(words.lower() in line for line in said):
            kept.append(words)
    return kept[:10]
