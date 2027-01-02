"""Run-log events as short plain sentences for the studio's activity list. An event with no line here is detail the
owner does not need (single model calls, the Builder's own notes); it stays in the full log."""

_TOOL = {"view": "Read {path}", "search": "Searched the code for \u201c{query}\u201d", "edit": "Edited {path}",
         "write": "Wrote {path}", "install": "Added packages", "plan": "Wrote its to-do list",
         "list_files": "Looked at the file list", "complete": "Said the work is finished",
         "browser_logs": "Opened the site in a browser to look for errors", "db_query": "Looked at the saved data",
         "find_photo": "Looked for a photo of \u201c{query}\u201d", "use_photo": "Added a photo to the site",
         "explain": "Explained what is going wrong"}
STAGES = ("understand", "plan", "build", "test", "review")       # the steps shown at the top of a run


def stage_of(event: dict) -> str:
    if event["kind"] == "data_check":          # also part of a change, which has no "test" step
        return "build" if event["name"] == "start" else ""
    return {"router": "understand", "reader": "understand", "planner": "plan", "builder": "build", "gate": "build", "qa": "test",
            "reviewer": "review"}.get(event["role"], "")


def describe(event: dict) -> str:
    kind, name, p = event["kind"], event["name"], event["payload"]
    if kind == "route":
        what = {"new_site": "a new website", "edit": "a change to the site", "question": "a question"}.get(name, name)
        return f"Understood the request as {what}" + (" that needs saved data" if p.get("needs_backend") else "") + (
            f": {p['meaning'][:200]}" if p.get("meaning") and name != "question" else "")
    if kind == "picked":
        return "Read the parts of the site's code that the question is about" if p.get("characters") else ""
    if kind == "opened":
        return f"Opened {p.get('address', 'the site')}"
    if kind == "popups":
        if p.get("place"):
            return f"Chose {p['place']} in its popup, to see the site"
        return "Closed what was covering it" if p.get("steps") else ""
    if kind == "look":
        return f"Read the design of {name}" if event["ok"] else f"Could not follow {name}: {p.get('reason', '')}"
    if kind == "link_skipped":
        return "Following another website works only for new sites for now, so the link was not opened"
    if kind == "questions":
        return f"Has {len(p.get('questions', []))} question(s) for you"
    if kind == "answers":
        return "Got your answers"
    if kind == "plan":
        return f"Wrote a plan: {p.get('pages')} page(s), {p.get('tests')} test(s)"
    if kind == "approved":
        return "You approved the plan"
    if kind == "change_asked":
        return "You asked for a change to the plan"
    if kind == "turn_start":
        fixing = "Tickets:" in str(p.get("task", ""))
        return "Fixing what the tests and the review found" if fixing else "Started working on the code"
    if kind == "tool":
        if name == "check":                    # the checks' own line (kind "gate") says how they went
            return ""
        args = p.get("arguments") or {}
        line = _TOOL.get(name, name).format(path=args.get("path", "a file"), query=str(args.get("query", ""))[:40])
        return line if event["ok"] is not False else f"{line} (did not work, trying again)"
    if kind == "gate" and name == "database":
        return "The database checks found a problem; fixing"
    if kind == "gate":
        if event["ok"]:
            return "Checks passed: the site builds with no errors"
        return f"Checks failed at \u201c{name}\u201d; fixing"
    if kind == "turn_end":
        return "Finished this round of coding" if event["ok"] else f"Stopped coding: {p.get('reason') or name}"
    if kind == "qa_round":
        r = p.get("report") or {}
        if r.get("problem"):
            return f"Could not test the site: {r['problem']}"
        look = f", look scored {r['judge_score']}/5" if r.get("judge_score") is not None else ""
        serious = sum(1 for v in r.get("axe") or [] if v.get("impact") in ("serious", "critical"))
        return (f"Test round {p.get('round', 0) + 1}: {r.get('steps_passed', 0)} of {r.get('steps_total', 0)} test steps "
                f"passed{look}, {serious} serious accessibility problem(s)")
    if kind == "data_check":
        if name == "start":
            return "Trying everything the site saves, in a test database"
        if len(p.get("untested") or []) == 1 and p["untested"][0].startswith("everything"):
            return "The saved data could not be tested"
        return "Tried everything the site saves: it works" if event["ok"] else f"Tried what the site saves: {len(p.get('tickets') or [])} thing(s) do not work"
    if kind == "keep_best":
        return f"Kept the best version (from test round {p.get('round', 0) + 1})"
    if kind == "review":
        blocking = sum(1 for f in p.get("findings") or [] if f.get("blocking"))
        return "Review found nothing to fix" if not blocking else f"Review found {blocking} thing(s) to fix"
    if kind == "restored":
        return "A fix broke the site, so the last working version was put back"
    if kind == "backend_overlay":
        return "Added the database files"
    if kind == "went_back":
        return "Brought back the earlier version"
    if kind == "preview_database":
        return "The preview can save data" if event["ok"] else "The preview's database could not be brought up to date"
    if kind == "preview_build":
        return "Preview is ready" if event["ok"] else "The preview could not be built"
    if kind == "waiting":
        return "Waiting for your answers" if name == "questions" else "Waiting for you to approve the plan"
    if kind == "cancelled":
        return "Stopped"
    if kind == "failed":
        return f"Stopped: {p.get('reason', '')}"
    if kind == "finished":
        return "Done" if event["ok"] else "Finished without a working site"
    return ""


def feed(events: list[dict]) -> list[dict]:
    out = []
    for e in events:
        text = describe(e)
        if text:
            out.append({"seq": e["seq"], "role": e["role"], "stage": stage_of(e), "kind": e["kind"], "ok": e["ok"],
                        "text": text, "elapsed_s": e["elapsed_s"]})
    return out
