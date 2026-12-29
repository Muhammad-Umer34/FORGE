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

from lib import capture, db, settings
from lib.agents import memory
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


def run_one(run: dict) -> None:
    """Take a queued run as far as it goes."""
    run_id, config = run["id"], AgenticConfig.model_validate_json(run["config"])
    state = json.loads(run["state"]) or {"message": run["message"]}
    earlier = db.events_of(run_id)
    log = RunLog(run_id, db.event_sink(run_id, run["user_id"]), jsonl_sink(settings.RUNS / f"{run_id}.jsonl"), events=earlier)
    has_site = (settings.PROJECTS / run["project_id"] / "src").is_dir() and bool(
        db.one("SELECT built FROM projects WHERE id = ?", run["project_id"])["built"])
    sandbox = None

    def save(current: dict) -> None:
        db.run("UPDATE runs SET state = ? WHERE id = ?", json.dumps(current, ensure_ascii=False, default=str), run_id)
        if db.one("SELECT cancel FROM runs WHERE id = ?", run_id)["cancel"]:
            raise Cancelled

    try:
        sandbox = open_sandbox(config.sandbox, run["project_id"])
        if not earlier:
            log.add("run_start", role="run", message=run["message"], config=config.model_dump())
        if state.get("restore"):                   # undo (plan: "undo = checkout"): no agents, only the files
            sandbox.restore(state["restore"], "Back to an earlier version")
            log.add("went_back", role="run", ok=True)
            state = {**state, "status": "done", "summary": "Your site is back to how it was after that request. "
                     "Nothing was deleted: you can go to any other version in the same way."}
        else:
            state = advance(state, Context(sandbox, log, config, has_site, _history(run)), save)
        status = "waiting" if state.get("waiting") else state.get("status") or "failed"
        if status == "done":                       # the folder served as the preview must match the final files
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
