"""
The Builder (plan components 4, 5 and 12): the only role that writes code. A tool loop that code keeps in hand,
after bolt.diy's agent loop (app/lib/.server/llm/agent-loop.ts, MIT; the idea, our code):

* no plan yet: only the reading tools and `plan` are offered;
* `complete` is refused unless a check passed after the last edit (finish only with evidence);
* after `check_failures` failed checks in a row the circuit breaker takes the tools away and the model must explain;
* the loop guard stops repeated and alternating steps; the run's budget and a step limit stop the rest.

The tools are our own, written against the sandbox: view (numbered lines), search, edit (search/replace through the
edit engine), write, install, check (the Gate). Every step and tool call goes to the run log.
"""
import json
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from lib import photos
from lib.models import gateway
from lib.agents import prompts
from lib.verify import gate
from lib.verify.names import unknown_names
from lib.models.config import TASKS, AgenticConfig
from lib.edits.engine import apply_edit
from lib.orchestrator.loop_detect import CircuitBreaker, LoopGuard
from lib.orchestrator.runlog import RunLog
from lib.sandbox.sandbox import IMAGES, Sandbox, SandboxError
from lib.models.gateway import AgentMessage, ToolResult, ToolSpec

MAX_VIEW_LINES = 400
MAX_SEARCH_HITS = 40
MAX_PHOTOS, MAX_PHOTO_SEARCHES, PHOTO_OPTIONS = 12, 20, 5       # per turn (enough for a small menu), per turn, per search
RESCUE_STEPS = 8                         # after the last step, only for a site whose check still fails
PHOTO_STEPS = 8                          # extra steps in a turn that may add photos: searching and saving takes several
PHOTO_LIST = "src/photos.json"           # every stock photo of the site: file, description, photographer, page
_TEXT_FILES = (".ts", ".tsx", ".js", ".jsx", ".css", ".html", ".json", ".md", ".yaml", ".yml", ".svg", ".txt", ".sql", ".toml")


# ---------------------------------------------------------------- tool arguments
class Criterion(BaseModel):
    id: str = Field(description="short id, e.g. c1")
    text: str = Field(description="what must be true when the work is done")


class PlanArgs(BaseModel):
    steps: list[str] = Field(description="what you will do, in order", min_length=1)
    criteria: list[Criterion] = Field(description="success criteria, each with a unique id", min_length=1)


class NoArgs(BaseModel):
    pass


class ViewArgs(BaseModel):
    path: str
    start: int | None = Field(None, description="first line, from 1")
    end: int | None = Field(None, description="last line")


class SearchArgs(BaseModel):
    query: str = Field(description="text to find in the site's files (not a regular expression)")


class EditArgs(BaseModel):
    path: str
    search: str = Field(description="lines copied exactly from the file; a line with only ... stands for lines left out")
    replace: str = Field(description="what those lines become")


class WriteArgs(BaseModel):
    path: str
    content: str = Field(description="the whole file")


class InstallArgs(BaseModel):
    packages: list[str] = Field(description="npm package names", min_length=1, max_length=5)


class CompleteArgs(BaseModel):
    summary: str = Field(description="what was built, in two or three sentences for the owner")
    criteria_met: list[str] = Field(description="ids of the success criteria that are now true")


class QueryArgs(BaseModel):
    query: str = Field(description="one SELECT statement, with no ';' inside it")


class FindPhotoArgs(BaseModel):
    query: str = Field(description="what the photo shows, in English, 2 to 5 words, e.g. fresh bread bakery", min_length=2)
    shape: Literal["wide", "tall"] = "wide"


class UsePhotoArgs(BaseModel):
    id: int = Field(description="the number of a photo that find_photo listed")


class ExplainArgs(BaseModel):
    explanation: str


PLAN = ToolSpec("plan", "Write your plan and its success criteria. Must be called before any change.", PlanArgs)
LIST = ToolSpec("list_files", "List every file of the site.", NoArgs)
VIEW = ToolSpec("view", "Read a file with line numbers.", ViewArgs)
SEARCH = ToolSpec("search", "Find text in the site's files; answers file:line: text.", SearchArgs)
EDIT = ToolSpec("edit", "Change part of a file: `search` is replaced by `replace`. It must fit exactly one place.", EditArgs)
WRITE = ToolSpec("write", "Create a file or replace a whole file.", WriteArgs)
INSTALL = ToolSpec("install", "Install npm packages the site needs.", InstallArgs)
CHECK = ToolSpec("check", "Run the type checker and the build on the site as it is now.", NoArgs)
COMPLETE = ToolSpec("complete", "Finish. Accepted only when check passed after your last edit.", CompleteArgs)
EXPLAIN = ToolSpec("explain", "Say what is going wrong and what you tried.", ExplainArgs)
BROWSER = ToolSpec("browser_logs", "Open the site in a real browser and get the errors that only show there: a crash, "
                   "console errors, a blank page. The database is switched off there on purpose, so "
                   "\"not connected\" is right, unless the site has starting rows in supabase/content/: then it runs with those.", NoArgs)
DB_QUERY = ToolSpec("db_query", "Run one read-only SELECT on the site's database, built fresh from your migrations "
                    "and seed.sql. Shows up to 20 rows.", QueryArgs)
FIND_PHOTO = ToolSpec("find_photo", "Search free stock photos. Lists up to 5 with a number and a description; saves "
                      "nothing.", FindPhotoArgs)
USE_PHOTO = ToolSpec("use_photo", "Save one photo that find_photo listed into the site. Answers with the path and size "
                     "for the <img>.", UsePhotoArgs)
READ_TOOLS = [LIST, VIEW, SEARCH]
ALL_TOOLS = [PLAN, *READ_TOOLS, EDIT, WRITE, INSTALL, CHECK, COMPLETE]


@dataclass
class BuildOutcome:
    status: str                    # done | stuck | step_limit | budget | failed
    summary: str = ""
    steps: int = 0
    checks: int = 0                # how many times the Gate ran (1 / checks rewards first-try success)
    gate_ok: bool = False
    criteria: list[dict] = field(default_factory=list)
    reason: str = ""               # why it stopped, when not done


class Toolbox:
    """The tools' code and the loop's state for one Builder turn."""

    def __init__(self, sandbox: Sandbox, runlog: RunLog, check_failures: int = 3, planned: bool = False,
                 browser: bool = False, database: bool = False, stock_photos: bool = False):
        self.sandbox, self.runlog = sandbox, runlog
        self.extra = [*([BROWSER] if browser else []), *([DB_QUERY] if database else []),
                      *([FIND_PHOTO, USE_PHOTO] if stock_photos else [])]
        self.found: dict[int, tuple[str, dict]] = {}      # photo number -> the search and the photo
        self.photo_searches = self.photos_saved = 0
        self.browser, self.browser_refusals = browser, 0
        self.planned = planned
        self.criteria: list[dict] = []
        self.edit_seq = 0                      # counts changes
        self.passed_at = -1                    # edit_seq at the last passing check
        self.checked_at = -1                   # edit_seq at the last check, passed or not
        self.checks = 0
        self.breaker = CircuitBreaker(check_failures)
        self.done: CompleteArgs | None = None
        self.explained = ""
        self.edit_misses: dict[str, int] = {}
        self.known_names: dict[str, list[str]] = {}       # package -> what it exports, read once
        self.last_report = ""

    @property
    def gate_ok(self) -> bool:
        return self.passed_at == self.edit_seq

    def offered(self) -> list[ToolSpec]:
        if self.breaker.open:
            return [EXPLAIN]
        if self.planned:
            return [*ALL_TOOLS, *self.extra]
        # Both photo tools from the first step: a Builder that did not see them there never used them later.
        return [PLAN, *READ_TOOLS, *(t for t in self.extra if t in (FIND_PHOTO, USE_PHOTO))]

    def run(self, name: str, args: BaseModel) -> ToolResult:
        try:
            return getattr(self, f"_{name}")(args)
        except SandboxError as error:
            return ToolResult(f"Not done: {error}.")

    # ------------------------------------------------------------ the tools
    def _plan(self, args: PlanArgs) -> ToolResult:
        ids = [c.id for c in args.criteria]
        if len(set(ids)) != len(ids):
            return ToolResult("Not saved: every criterion needs its own id.")
        self.planned, self.criteria = True, [c.model_dump() for c in args.criteria]
        return ToolResult("Plan saved. You can now edit files.")

    def _list_files(self, _: NoArgs) -> ToolResult:
        return ToolResult("\n".join(self.sandbox.list_files()))

    def _view(self, args: ViewArgs) -> ToolResult:
        if args.path.lower().endswith(IMAGES):
            return ToolResult("Not shown: this is an image, not text.")
        lines = self.sandbox.read_file(args.path).split("\n")
        start = max(1, args.start or 1)
        end = min(len(lines), args.end or len(lines), start + MAX_VIEW_LINES - 1)
        body = "\n".join(f"{n:>4}| {lines[n - 1]}" for n in range(start, end + 1))
        more = f"\n(lines {end + 1} to {len(lines)} not shown: view them with start and end)" if end < len(lines) else ""
        return ToolResult(f"{args.path} ({len(lines)} lines)\n{body}{more}")

    def _search(self, args: SearchArgs) -> ToolResult:
        return ToolResult("\n".join(search_files(self.sandbox, args.query)) or "No match.")

    def _edit(self, args: EditArgs) -> ToolResult:
        result = apply_edit(self.sandbox.read_file(args.path), args.search, args.replace)
        if not result.ok:
            misses = self.edit_misses[args.path] = self.edit_misses.get(args.path, 0) + 1
            again = " This file has now refused several edits: view it and use write for the whole file." if misses >= 2 else ""
            return ToolResult(f"Not changed. {result.problem}{again}")
        self.sandbox.write_file(args.path, result.content)
        self.edit_misses.pop(args.path, None)
        self.edit_seq += 1
        return ToolResult(f"Changed {args.path}.{self._unknown(args.path, args.replace)}")

    def _write(self, args: WriteArgs) -> ToolResult:
        if not args.path.endswith(_TEXT_FILES):
            return ToolResult("Not written: only text files (code, styles, JSON, SVG) can be written.")
        self.sandbox.write_file(args.path, args.content)
        self.edit_seq += 1
        return ToolResult(f"Wrote {args.path} ({len(args.content.splitlines())} lines).{self._unknown(args.path, args.content)}")

    def _unknown(self, path: str, changed: str) -> str:
        """Told at once, not at the next check: names the file imports that their packages do not have."""
        if not path.endswith((".ts", ".tsx")) or "import" not in changed:
            return ""
        wrong = unknown_names(self.sandbox, changed, self.known_names)
        return f"\nFix this now:\n{wrong}" if wrong else ""

    def _install(self, args: InstallArgs) -> ToolResult:
        bad = [p for p in args.packages if not gate._PACKAGE.match(p)]
        if bad:
            return ToolResult(f"Not installed: not a package name: {', '.join(bad)}.")
        done = self.sandbox.install(args.packages)
        self.known_names.clear()
        self.edit_seq += 1
        tail = (done.output.strip().splitlines() or [""])[-1][:300]
        return ToolResult(f"Installed {', '.join(args.packages)}." if done.ok else f"Install failed: {tail}")

    def _check(self, _: NoArgs) -> ToolResult:
        with self.runlog.role("gate"):
            result = gate.run_gate(self.sandbox)
            self.checks += 1
            self.runlog.add("gate", result.failed_step or "passed", ok=result.ok, installed=result.installed,
                            steps=[{"name": s.name, "ok": s.ok, "seconds": s.seconds, "issues": len(s.issues)}
                                   for s in result.steps],
                            issues=[f"{i.file}:{i.line} {i.message}" for i in result.issues[:gate.MAX_ISSUES_SHOWN]])
        self.breaker.record(result.ok)
        self.checked_at = self.edit_seq
        if result.ok:
            self.passed_at = self.edit_seq
        self.last_report = gate.report(result)
        return ToolResult(self.last_report)

    def _complete(self, args: CompleteArgs) -> ToolResult:
        if not self.gate_ok:
            return ToolResult("Refused: check has not passed since your last change. Call check, fix what it "
                              "reports, then call complete.")
        known = {c["id"] for c in self.criteria}
        missing = sorted(known - set(args.criteria_met))
        if missing:
            return ToolResult(f"Refused: these success criteria are not marked as met: {', '.join(missing)}. "
                              "Finish them, or say they are met if they are.")
        if self.browser and self.browser_refusals < 2 and (errors := self._runtime()):
            self.browser_refusals += 1                     # at most twice: a browser quirk must not trap the turn
            return ToolResult("Refused: the site builds, but a real browser shows these errors:\n- " + "\n- ".join(errors)
                              + "\nFix them, call check, then call complete.")
        self.done = args
        return ToolResult("Done.", ends_turn=True)

    def _runtime(self) -> list[str]:
        """Errors the build cannot show, from the running site. Empty when the preview or the browser cannot start."""
        from lib.agents import qa
        from lib.backend.testdb import site_running
        try:
            routes = [p["route"] for p in json.loads(self.sandbox.read_file("spec/sitemap.json"))]
        except Exception:
            routes = []
        try:
            with site_running(self.sandbox) as (base, database):
                found = qa.runtime_errors(base, routes or ["/"], database=database)
        except Exception:
            found = []
        self.runlog.add("browser", role="builder", ok=not found, errors=found)
        return found

    def _browser_logs(self, _: NoArgs) -> ToolResult:
        errors = self._runtime()
        return ToolResult("The browser shows these errors:\n- " + "\n- ".join(errors) if errors else "No errors in the browser.")

    def _db_query(self, args: QueryArgs) -> ToolResult:
        from lib.backend import provider
        try:
            return ToolResult(provider.query_project(self.sandbox.root, self.sandbox.project_id, args.query))
        except Exception as error:
            return ToolResult(f"Not run: the database could not be reached ({str(error)[:160]}).")

    def _photo_list(self) -> list[dict]:
        try:
            listed = json.loads(self.sandbox.read_file(PHOTO_LIST))
        except (SandboxError, ValueError):
            return []
        return [p for p in listed if isinstance(p, dict)] if isinstance(listed, list) else []

    def _find_photo(self, args: FindPhotoArgs) -> ToolResult:
        if self.photo_searches >= MAX_PHOTO_SEARCHES:
            return ToolResult("Not searched: no photo searches are left in this turn. Use icons, gradients and the design tokens.")
        self.photo_searches += 1
        used = {p.get("id") for p in self._photo_list()}
        try:
            options = [p for p in photos.search(args.query, args.shape) if p["id"] not in used][:PHOTO_OPTIONS]
        except photos.PhotoError as error:
            return ToolResult(f"Not found: {error}. Use icons, gradients and the design tokens instead.")
        if not options:
            return ToolResult("Not found: no photo fits. Try fewer or simpler English words, or do without a photo.")
        self.found.update({p["id"]: (args.query, p) for p in options})
        return ToolResult("\n".join(f"{p['id']}: {p['description']} ({p['width']}x{p['height']})" for p in options))

    def _use_photo(self, args: UsePhotoArgs) -> ToolResult:
        if not self.planned:
            return ToolResult("Not saved yet: call plan first, then use_photo with this number.")
        if args.id not in self.found:
            return ToolResult("Not saved: find_photo did not list that number in this turn.")
        listed = self._photo_list()
        if any(p.get("id") == args.id for p in listed):
            return ToolResult("Not saved: the site already has this photo.")
        if self.photos_saved >= MAX_PHOTOS:
            return ToolResult(f"Not saved: at most {MAX_PHOTOS} new photos in one turn.")
        query, photo = self.found[args.id]
        try:
            data = photos.download(photo["url"])
        except photos.PhotoError as error:
            return ToolResult(f"Not saved: {error}. Choose another photo or do without.")
        path = "/images/" + photos.file_name(query, args.id)
        # shortcut: a photo the site stops using stays in its files, so "another photo" never brings it back; clean up
        # when sites grow large
        self.sandbox.write_file("public" + path, data)
        listed.append({"id": args.id, "file": path, **{k: photo[k] for k in ("description", "photographer", "page")}})
        self.sandbox.write_file(PHOTO_LIST, json.dumps(listed, indent=2, ensure_ascii=False) + "\n")
        self.photos_saved += 1
        self.edit_seq += 1
        credit = "" if any(h.startswith("src/") and not h.startswith(PHOTO_LIST) for h in search_files(self.sandbox, "pixabay.com")) \
            else ' The site has no photo credit yet: add the footer link "Photos from Pixabay" to https://pixabay.com/.'
        return ToolResult(f'Saved. Use src="{path}" width={{{photo["width"]}}} height={{{photo["height"]}}}. '
                          f'It shows: {photo["description"]}.{credit}')

    def _explain(self, args: ExplainArgs) -> ToolResult:
        self.explained = args.explanation
        return ToolResult("Noted.", ends_turn=True)


def search_files(sandbox: Sandbox, query: str, limit: int = MAX_SEARCH_HITS) -> list[str]:
    """`file:line: text` for every line of the site's text files that contains `query` (case ignored)."""
    needle, hits = query.lower(), []
    for rel in sandbox.list_files():
        if not rel.endswith(_TEXT_FILES) or rel == "package-lock.json":
            continue
        for number, line in enumerate(sandbox.read_file(rel).split("\n"), 1):
            if needle in line.lower():
                hits.append(f"{rel}:{number}: {line.strip()[:160]}")
                if len(hits) >= limit:
                    return hits
    return hits


# ---------------------------------------------------------------- the conversation cap (component 12)
def trim_history(messages: list[AgentMessage], cap_chars: int) -> list[AgentMessage]:
    """Keep the conversation under `cap_chars` by dropping the oldest whole steps. A cut is made only where an
    assistant message starts, so a tool call always stays with its results (VibeSDK's turn-boundary rule; a call
    without its result makes providers reject the request). The task (first message) always stays. Half the cap is
    dropped at once, so the cached prefix changes rarely."""
    size = lambda m: len(m.content) + sum(len(str(c.arguments)) for c in m.tool_calls)
    if sum(size(m) for m in messages) <= cap_chars or len(messages) < 4:
        return messages
    starts = [i for i, m in enumerate(messages) if m.role == "assistant" and i > 0]
    kept_from = len(messages)
    total = size(messages[0])
    for start in reversed(starts):                       # walk back from the newest step while it still fits
        step = sum(size(m) for m in messages[start:kept_from])
        if total + step > cap_chars // 2 and kept_from < len(messages):
            break
        total, kept_from = total + step, start
    if kept_from <= 1:
        return messages
    note = AgentMessage(role="user", content="[Earlier steps were removed to save space. The files are as you left "
                                             "them: view a file again if you need it.]")
    return [messages[0], note, *messages[kept_from:]]


# ---------------------------------------------------------------- the loop
def run_builder(sandbox: Sandbox, task: str, config: AgenticConfig, runlog: RunLog, system: str = prompts.BUILDER,
                max_steps: int | None = None, planned: bool = False, browser: bool | None = None) -> BuildOutcome:
    """One Builder turn on the project in `sandbox`. `planned`: a fix turn that needs no new plan.
    `browser`: False for a turn that writes no pages (the database stint)."""
    from lib import settings
    database = config.backend and bool(settings.CHECK_DB_URL) and (sandbox.root / "supabase").is_dir()
    stock = config.agents.photos and photos.ready() and system != prompts.BUILDER_DATABASE
    if stock:
        system = system.replace(prompts.NO_PHOTOS, prompts.PHOTOS)
    box = Toolbox(sandbox, runlog, config.limits.check_failures, planned, stock_photos=stock,
                  browser=config.agents.browser if browser is None else browser, database=database)
    guard, usage = LoopGuard(), gateway.CallUsage()
    messages = [AgentMessage(role="user", content=task)]
    max_steps = (max_steps or config.limits.builder_steps) + (PHOTO_STEPS if stock else 0)
    status, reason, step = "step_limit", f"it used all {max_steps} steps", 0
    by_name = {t.name: t for t in [*ALL_TOOLS, *box.extra, EXPLAIN]}
    explain_asked = False

    with runlog.role("builder"):
        runlog.add("turn_start", task=task, max_steps=max_steps)
        for step in range(1, max_steps + RESCUE_STEPS + 1):
            if runlog.cost() >= config.limits.max_cost_usd:
                status, reason = "budget", f"the run reached its spending limit of ${config.limits.max_cost_usd:.2f}"
                break
            if step > max_steps:
                if step == max_steps + 1 and box.checked_at != box.edit_seq:
                    box._check(NoArgs())
                if box.gate_ok or box.breaker.open:
                    step -= 1
                    break
                if step == max_steps + 1:
                    box.breaker = CircuitBreaker(config.limits.check_failures)
                    messages.append(AgentMessage(role="user", content=f"Your steps are used up, but the check does not pass yet. You have {RESCUE_STEPS} "
                                                                      f"more, only to make it pass: fix exactly this, then call check.\n{box.last_report}"))
            if box.breaker.open and not explain_asked:
                messages.append(AgentMessage(role="user", content=prompts.BUILDER_EXPLAIN))
                explain_asked = True
            offered = box.offered()
            try:
                reply = gateway._agent_step(system, trim_history(messages, config.limits.history_chars), offered,
                                            TASKS["builder"], usage)
            except gateway.ModelCallError as error:
                status, reason = "failed", str(error) if isinstance(error, gateway.BudgetExceededError) else f"the model could not be reached: {str(error)[:200]}"
                break
            messages.append(AgentMessage(role="assistant", content=reply.text, tool_calls=reply.tool_calls, raw=reply.raw))
            runlog.add("reply", step=step, text=reply.text, tools=[c.name for c in reply.tool_calls],
                       offered=[t.name for t in offered])
            if not reply.tool_calls:
                if box.breaker.open:
                    box.explained = reply.text
                    break
                guard.text_only()
                messages.append(AgentMessage(role="user", content="Use a tool. When the work is finished and check "
                                                                  "passes, call complete."))
            ended = False
            for call in reply.tool_calls:
                if ended or call.name not in {t.name for t in offered}:
                    answer = ToolResult("Not run: the turn had already ended." if ended else
                                        f"{call.name} is not available now. Available: {', '.join(t.name for t in offered)}.")
                else:
                    answer = gateway._run_tool(by_name, box.run, call)
                failed = answer.content.startswith(("Not ", "Refused", "FAILED", "Install failed", "The "))
                guard.tool(call.name, call.arguments, answer.content, failed)
                runlog.add("tool", call.name, ok=not failed, step=step, arguments=call.arguments, answer=answer.content)
                messages.append(AgentMessage(role="tool", content=answer.content, tool_call_id=call.id, name=call.name))
                ended = ended or answer.ends_turn
            if box.done or box.explained:
                break
            if stuck := guard.stuck():
                status, reason = "stuck", stuck
                break
        if box.done:
            status, reason = "done", ""
        elif box.explained:
            status, reason = "stuck", "the check kept failing: " + box.explained[:600]
        if box.checked_at != box.edit_seq and status != "done":        # unchecked edits: know what is left behind
            box._check(NoArgs())
        outcome = BuildOutcome(status, box.done.summary if box.done else "", step, box.checks, box.gate_ok,
                               box.criteria, reason)
        runlog.add("turn_end", status, ok=status == "done", steps=step, checks=box.checks, gate_ok=box.gate_ok,
                   reason=reason, summary=outcome.summary)
    return outcome


def site_overview(sandbox: Sandbox) -> str:
    """The file list the Builder starts from, so its first steps are not spent finding its way."""
    return "The project's files:\n" + "\n".join(sandbox.list_files())


_QUOTED = re.compile(r"""["'“”‘’]([^"'“”‘’]{3,80})["'“”‘’]""")


def edit_targets(sandbox: Sandbox, message: str, limit: int = 8) -> list[str]:
    """For an edit request: the places (file:line: text) that mention what the owner named, found by code before the
    Builder starts (Open Lovable's "File / Line / Reason" idea, per project). Quoted words first, then longer words."""
    words = _QUOTED.findall(message) or [w for w in re.findall(r"[A-Za-z][A-Za-z-]{4,}", message)
                                         if w.lower() not in {"change", "please", "make", "should", "would", "could",
                                                              "website", "section", "button", "colour", "color"}]
    hits: list[str] = []
    for word in words[:6]:
        for hit in search_files(sandbox, word, 4):
            if hit not in hits and hit.startswith("src/"):
                hits.append(hit)
    return hits[:limit]
