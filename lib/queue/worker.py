"""
The build queue (plan: "one build at a time per server, queued in the builder's database"). Runs wait in the `runs`
table with status `queued`; one worker thread takes the oldest, runs it until it ends or must wait for the owner, and
saves its state after every step. A run that was `running` when the server stopped is queued again on start and
carries on from the step it had reached.

Run status: queued -> running -> (waiting -> queued -> running)* -> done | failed | answered | cancelled
"""
import json
import threading
import time
import traceback
from dataclasses import replace
from functools import cache

from lib import capture, db, settings
from lib.agents import guide, memory
from lib.auth import accounts
from lib.backend import admin, connect, previews
from lib.backend.access_matrix import has_content
from lib.models.config import AgenticConfig
from lib.orchestrator.pipeline import Context, advance
from lib.orchestrator.runlog import RunLog, jsonl_sink
from lib.sandbox.sandbox import open_sandbox

ENDED = ("done", "failed", "answered", "cancelled")
_wake = threading.Event()
_thread: threading.Thread | None = None


class Cancelled(Exception):
    pass


def enqueue(run_id: str) -> None:
    db.run("UPDATE runs SET status = 'queued', waiting = '', queued_at = ? WHERE id = ?", db.now(), run_id)
    _wake.set()


def position(run_id: str) -> int:
    """How many runs are ahead of this one (0: it is next, or already running)."""
    mine = db.one("SELECT queued_at, status FROM runs WHERE id = ?", run_id)
    if not mine or mine["status"] != "queued":
        return 0
    return db.one("SELECT COUNT(*) AS n FROM runs WHERE status = 'running' OR (status = 'queued' AND queued_at < ?)",
                  mine["queued_at"])["n"]


def _history(run: dict) -> str:
    """The conversation before this request. Only this project's: the API checked that the user owns it."""
    before = db.rows("SELECT * FROM runs WHERE project_id = ? AND rowid < (SELECT rowid FROM runs WHERE id = ?) "
                     "ORDER BY created_at, rowid", run["project_id"], run["id"])
    asked: dict[str, list[str]] = {}
    for e in db.rows("SELECT e.run_id, e.payload FROM events e JOIN runs r ON r.id = e.run_id "
                     "WHERE r.project_id = ? AND e.kind = 'change_asked' ORDER BY e.run_id, e.seq", run["project_id"]):
        asked.setdefault(e["run_id"], []).append(json.loads(e["payload"]).get("change", ""))
    return memory.conversation(before, asked)


def _database(run: dict) -> dict | None:
    """The state of the site's database and of the person's Supabase account. None: it could not be read."""
    try:
        return connect.overview(run["project_id"], _user(run), wait=8)
    except Exception:
        traceback.print_exc()
        return None


def now_of(project: dict, user: dict, data: dict | None) -> guide.Now:
    """What the guide needs to know about a person and their site. test/test_guide.py draws the screens from the same three."""
    now = guide.Now(team=bool(user["is_team"]), builds_left=accounts.builds_left(user), built=bool(project["built"]),
                    published=bool(project["published_url"]), known=data is not None)
    if data:
        account = data["supabase"]
        now = replace(now, has_database=data["has_database"], supabase=account["available"], linked=account["linked"], project=bool(account["dashboard"]),
                      joined=data["connected"], login=data["login"], waiting=len(data["pending"]), can_push=data["can_push"], problem=bool(data["problem"]), admin=data["admin"],
                      can_move=data["can_move"])
    return now


def _user(run: dict) -> dict:
    return db.one("SELECT * FROM users WHERE id = ?", run["user_id"])


def _facts(run: dict, data: dict | None) -> str:
    """What the chat must know about the site that is not in its files. What cannot be checked is called unknown."""
    project = db.one("SELECT * FROM projects WHERE id = ?", run["project_id"])
    lines = [] if project["built"] else ["The site has not been built successfully yet; any files are an unfinished start."]
    if data is None:
        lines.append("The state of the database is unknown: it could not be checked just now.")
    else:
        if data["supabase"]["available"]:
            lines.append("This person's Supabase account is connected to FORGE." if data["supabase"]["linked"] else
                         "This person's Supabase account is not connected to FORGE.")
        if not data["has_database"]:
            lines.append("The site has no database.")
        else:
            lines.append("The site's pages, also in the preview, are connected to its live database: what is saved there is real." if data["connected"] else
                         "The preview saves what people enter in a trial database of its own at FORGE, so orders and sign-up can be tried there. "
                         "The site is not joined to the owner's live database yet." if previews.uses(project["id"]) else
                         "The site has a planned database, but the site is not joined to a live one yet: nothing is saved in it.")
            if admin.has_page(settings.PROJECTS / project["id"]):
                lines.append("The site has an admin page at its address /admin, made by FORGE, with a list for each kind of data that an admin may see: look, search, "
                             "add, change, delete. No menu links to it. " + ("In the preview \"Open admin panel\" opens it without a password." if data["admin"] else
                             "It asks for the email and password of an admin." + (" Nobody has such a login yet." if data["login"] == "needed" else "")))
            if data["problem"] and (data["connected"] or data["supabase"]["linked"]):
                lines.append(f"Which database tables are live is unknown: {data['problem']}")
            elif data["pending"]:
                lines.append(f"{len(data['pending'])} database change(s) are not live yet; they wait for the owner.")
    before = db.rows("SELECT * FROM runs WHERE project_id = ? AND rowid < (SELECT rowid FROM runs WHERE id = ?) "
                     "AND status IN ('done', 'failed', 'cancelled') ORDER BY rowid DESC LIMIT 1", project["id"], run["id"])
    if before:
        state, status = json.loads(before[0]["state"] or "{}"), before[0]["status"]
        if state.get("restore"):
            lines.append("The last thing done was going back to an earlier version of the site.")
        else:
            lines.append("The last build or change " + {"done": "finished and the site builds.", "failed": "failed.",
                                                       "cancelled": "was stopped by the owner."}[status])
            tests = (state.get("qa") or {}) if status == "done" else {}
            if tests.get("steps_total"):
                lines.append(f"Its browser tests passed {tests['steps_passed']} of {tests['steps_total']} steps.")
            elif status == "done":
                lines.append("It was not tested in a browser by FORGE's tests.")
    lines.append(f"The site is published at {project['published_url']}; later changes show there only after publishing again."
                 if project["published_url"] else "The site is not published. Its preview opens for whoever has the preview address.")
    return "\n".join(f"- {line}" for line in lines)


def _preview_database(project_id: str, log: RunLog) -> str:
    """Give the preview's database the new tables and rows. What to tell the owner when that did not work, or empty."""
    try:
        if added := previews.update(project_id):
            log.add("preview_database", role="run", ok=True, files=added)
        return ""
    except Exception as error:                     # the site itself is fine: only the preview's data is behind
        traceback.print_exc()
        log.add("preview_database", role="run", ok=False, reason=str(error)[:300])
        return "The preview's trial database could not be brought up to date, so new parts of the site may not load or save there yet."


def _what_next(state: dict, sandbox) -> dict:
    """After a change to what the site's database holds: where the owner sees it, or what they must still do."""
    changed = sandbox.git("diff", "--name-only", state["base"], "HEAD", "--", "supabase/migrations", "supabase/content").output if state.get("base") else ""
    if state.get("kind") != "edit" or not changed.strip() or not has_content(sandbox.root):
        return state
    if previews.uses(sandbox.project_id):
        more, button = "", "open_admin" if "supabase/content/" in changed and previews.has_admin(sandbox.project_id) else ""
    else:
        more, button = ("\n\nThis changes the database, so it waits for you: open \"Details\" and press \"Put the database live\". "
                        "Until then the site shows what the live database has, and new parts may say that they could not load."), "open_details"
    return {**state, "summary": f"{state.get('summary') or ''}{more}".strip(),
            "buttons": list(dict.fromkeys([*state.get("buttons", []), *([button] if button else [])]))}


def run_one(run: dict) -> None:
    """Take a queued run as far as it goes."""
    run_id, config = run["id"], AgenticConfig.model_validate_json(run["config"])
    state = json.loads(run["state"]) or {"message": run["message"]}
    earlier = db.events_of(run_id)
    log = RunLog(run_id, db.event_sink(run_id, run["user_id"]), jsonl_sink(settings.RUNS / f"{run_id}.jsonl"), events=earlier)
    has_site = (settings.PROJECTS / run["project_id"] / "src").is_dir() and bool(
        db.one("SELECT built FROM projects WHERE id = ?", run["project_id"])["built"])
    sandbox, database = None, cache(lambda: _database(run))

    def save(current: dict) -> None:
        db.run("UPDATE runs SET state = ? WHERE id = ?", json.dumps(current, ensure_ascii=False, default=str), run_id)
        if db.one("SELECT cancel FROM runs WHERE id = ?", run_id)["cancel"]:
            raise Cancelled

    try:
        sandbox = open_sandbox(config.sandbox, run["project_id"])
        sandbox.database = previews.values(run["project_id"])
        if not earlier:
            log.add("run_start", role="run", message=run["message"], config=config.model_dump())
        if state.get("restore"):                   # undo (plan: "undo = checkout"): no agents, only the files
            # The site's database does not go back, so what describes it and the connection to it stay too.
            sandbox.restore(state["restore"], "Back to an earlier version", (".env.local", *(previews.DATA_FILES if has_content(sandbox.root) else ())))
            log.add("went_back", role="run", ok=True)
            state = {**state, "status": "done", "summary": "Your site is back to how it was after that request. "
                     "Nothing was deleted: you can go to any other version in the same way."}
        else:
            state = advance(state, Context(sandbox, log, config, has_site, _history(run), lambda: _facts(run, database()),
                                           lambda: now_of(db.one("SELECT * FROM projects WHERE id = ?", run["project_id"]), _user(run), database()),
                                           lambda: accounts.builds_left(_user(run), before=run_id)), save)
        status = "waiting" if state.get("waiting") else state.get("status") or "failed"
        if status == "done":                       # the folder served as the preview must match the final files
            if problem := _preview_database(run["project_id"], log):
                state = {**state, "summary": f"{state.get('summary') or ''}\n\n{problem}".strip()}
            state = _what_next(state, sandbox)
            sandbox.database = previews.values(run["project_id"])
            built = sandbox.exec(["npm", "run", "build"], timeout=300)
            log.add("preview_build", role="run", ok=built.ok, seconds=built.seconds)
            if built.ok:
                db.run("UPDATE projects SET built = 1, updated_at = ? WHERE id = ?", db.now(), run["project_id"])
            # What "Go back to this version" restores. After going back it is the version gone back to, so the
            # studio can tell that the two are the same site and offer the button on neither.
            state = {**state, "version": state.get("restore") or sandbox.head()}
    except Cancelled:
        log.add("cancelled", role="run", ok=False)
        state, status = {**state, "summary": "You stopped this build."}, "cancelled"
    except Exception as error:                     # a crash in our own code: the owner still gets a plain ending
        traceback.print_exc()
        log.add("failed", role="run", ok=False, reason=f"{type(error).__name__}: {error}"[:300])
        state, status = {**state, "failure": f"The builder itself hit an error ({type(error).__name__}). Nothing was lost; try again."}, "failed"
    finally:
        if sandbox:
            if state.get("move") and state.get("base") and status in ("failed", "cancelled"):      # half moved, its pages would show nothing
                sandbox.restore(state["base"], "Back to before the content was moved")
                sandbox.database = previews.values(run["project_id"])
                sandbox.exec(["npm", "run", "build"], timeout=300)
            sandbox.stop()
    if status in ENDED:
        capture.forget(run_id)
    totals = log.totals()
    db.run("UPDATE runs SET status = ?, waiting = ?, state = ?, summary = ?, failure = ?, requests = ?, tokens = ?, "
           "cost_usd = ?, seconds = ?, finished_at = ? WHERE id = ?", status, state.get("waiting") or "",
           json.dumps(state, ensure_ascii=False, default=str), state.get("summary") or "", state.get("failure") or "",
           totals["total"]["requests"], totals["total"]["input_tokens"] + totals["total"]["output_tokens"],
           totals["total"]["cost_usd"], log.events[-1]["elapsed_s"] if log.events else 0,
           db.now() if status in ENDED else "", run_id)


def _loop() -> None:
    while True:
        run = db.one("SELECT * FROM runs WHERE status = 'queued' ORDER BY queued_at LIMIT 1")
        if not run:
            _wake.wait(2)
            _wake.clear()
            continue
        if run["cancel"]:
            db.run("UPDATE runs SET status = 'cancelled', summary = 'You stopped this build.', finished_at = ? WHERE id = ?", db.now(), run["id"])
            continue
        db.run("UPDATE runs SET status = 'running' WHERE id = ?", run["id"])
        try:
            run_one(run)
        except Exception:
            traceback.print_exc()
            db.run("UPDATE runs SET status = 'failed', failure = 'The builder could not run this build.', finished_at = ? WHERE id = ?", db.now(), run["id"])
            time.sleep(1)


def start() -> None:
    """Start the one worker (safe to call again). Runs cut off by a restart go back in the queue."""
    global _thread
    if _thread and _thread.is_alive():
        return
    db.run("UPDATE runs SET status = 'queued' WHERE status = 'running'")
    capture.forget_all_but({r["id"] for r in db.rows("SELECT id FROM runs WHERE status IN ('queued', 'waiting')")})
    _thread = threading.Thread(target=_loop, name="build-queue", daemon=True)
    _thread.start()
