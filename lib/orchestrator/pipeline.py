"""
One run of the agentic pipeline, as a small state machine of our own (the plan's flow):

    route -> look -> questions -> answers -> plan -> approve -> build -> qa <-> fix (at most qa_rounds) -> keep the best round -> review -> finish
    a change to a site with data: build -> data <-> fix (once) -> review -> finish

Only the Builder writes code; the Gate, QA and the Reviewer check it. Small edits skip the Planner and QA. Every
role's switch and model comes from the run's AgenticConfig, so an evaluation arm is only a different config.

The state holds small facts only, and is plain JSON: `advance` hands it to `save` after every step, so a server that
restarts carries on from the step it was at. The work itself is on disk in the project's git repository (the spec,
the site, qa/report.json): the roles talk through files. The live objects (sandbox, run log, config) travel in a
Context and are never saved. The two pauses (the Planner's questions, plan approval) are steps that return Wait: the
run stops with `waiting` set, and goes on when the owner's `reply` is put in the state.
"""
import json
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, TypedDict

from pydantic import BaseModel, Field

from lib import capture, settings
from lib.agents import builder, codemap, datatest, guide, planner, prompts, qa
from lib.backend.access_matrix import OPS, can_move, content_tables, dump_matrix, of_site
from lib.backend.prompts import ADMIN_PAGE_RULES, BUILDER_BACKEND_RULES, BUILDER_CONTENT_RULES, CONTENT_CHANGE_RULES, CONTENT_PAGE_RULES, MOVE_TASK
from lib.models import gateway
from lib.models.config import TASKS, AgenticConfig
from lib.orchestrator.runlog import RunLog
from lib.sandbox.sandbox import TEMPLATE, Sandbox


@dataclass
class Wait:
    """A step's answer when the run must stop for the owner."""
    kind: str                          # questions | plan


@dataclass
class Context:
    sandbox: Sandbox
    runlog: RunLog
    config: AgenticConfig
    has_site: bool = False             # the project already had a built site before this run
    history: str = ""                  # the project's conversation before this run (lib/agents/memory.py)
    facts: Callable[[], str] = lambda: ""                  # what the site's files cannot show; looked up only for a question
    now: Callable[[], guide.Now] = guide.Now               # the person who asks and their site, for the guide to FORGE
    builds_left: Callable[[], int | None] = lambda: None   # before this request; None: no limit

    def left(self) -> float:
        """What the run may still spend."""
        return self.config.limits.max_cost_usd - self.runlog.cost()


class RunState(TypedDict, total=False):
    message: str                       # the owner's message, without pasted keys
    meaning: str                       # the same request made clear from the conversation; "" when it was clear alone
    rules: list[str]                   # what the owner said earlier that applies to this request, in their words
    kind: str                          # new_site | edit | question
    do: bool                           # a question that asks for something to be done in FORGE
    controls: list[str]                # the FORGE buttons that do what the owner wants (guide.real)
    needs_backend: bool
    move: bool                         # the owner wants an older site's content moved into its database (move_content)
    link: str                          # the website the new site should follow, or ""
    look: dict                         # what FORGE learned about it (lib/capture/reader.py)
    look_problem: str                  # or why it could not, in one sentence
    questions: list[dict]
    answers: str
    plan: str                          # the plan card, in plain words
    plan_view: dict                    # the same plan as data, for the studio's plan card
    plans: int                         # plans written (the owner may ask for one change)
    change: str                        # the change the owner asked for when refusing the plan
    good: str                          # the last commit whose check passed
    routes: list[str]
    base: str                          # the commit the run started from
    build: dict                        # the last Builder turn's outcome
    round: int                         # QA rounds done
    best: dict                         # {"sha", "rank", "round"} of the best QA round so far
    tickets: list[str]
    qa: dict                           # the last QA report
    data: dict                         # {"failed", "untested"}: what the site does with its database (lib/agents/datatest.py)
    data_rounds: int                   # times the data was tried after a change
    review: dict
    review_rounds: int
    status: str                        # done | failed | answered | cancelled
    next: str                          # the step to run next ("end" when the run is over)
    waiting: str                       # "" | questions | plan: the run waits for the owner
    reply: object                      # the owner's answer to that wait, until the step has used it
    summary: str
    buttons: list[str]                 # the FORGE buttons to show under an answer
    failure: str


def _request(state: RunState) -> str:
    """What the agents work from. Never the whole conversation: an old request the Builder does not see cannot be
    built again, and its prompt is sent again at every step."""
    parts = [state["message"]]
    if state.get("meaning"):
        parts.append(f"What this means, from the conversation so far (the owner's words above win if the two disagree):\n{state['meaning']}")
    if state.get("rules"):
        parts.append("The owner said earlier. Follow it in what you change now, and change nothing else because of it:\n" + "\n".join(f"- {rule}" for rule in state["rules"]))
    if state.get("controls"):
        parts.append(f"Not your work, and nothing to add to the site for it: the owner does this with FORGE's own buttons: {', '.join(state['controls'])}.")
    return "\n\n".join(parts)


def _said(state: RunState, ctx: Context) -> str:
    """The owner's own words so far, one text per line, as proof for what they asked for."""
    texts = [state["message"], state.get("answers", ""), state.get("change", ""), *state.get("rules", [])]
    return "\n".join([ctx.history, *(f"Owner: {' '.join(text.split())}" for text in texts if text)])


def _fail(ctx: Context, why: str) -> dict:
    ctx.runlog.add("failed", role="run", ok=False, reason=why)
    return {"status": "failed", "failure": why}


# ---------------------------------------------------------------- the steps
def route(state: RunState, ctx: Context) -> dict:
    links_on = settings.LINKS and ctx.config.agents.links and ctx.config.agents.planner
    field = capture.link_field(state["message"]) if links_on else ""
    links = capture.links_in(state["message"]) if links_on and not field else []
    with ctx.runlog.role("router"):
        try:
            found, clean, removed = planner.route_message(state["message"], ctx.has_site, ctx.config.agents.router, ctx.left(),
                                                             **({"has_link": True} if links else {}), **({"history": ctx.history} if ctx.history else {}))
        except gateway.ModelCallError as error:
            return _fail(ctx, f"The request could not be read: {str(error)[:200]}")
        meaning = getattr(found, "full_request", "").strip()
        meaning = "" if meaning == clean.strip() else meaning
        rules, ask = getattr(found, "rules", []), getattr(found, "ask", "").strip()
        ctx.runlog.add("route", found.kind, ok=True, needs_backend=found.needs_backend, reason=found.reason, controls=found.controls,
                       keys_removed=removed, **({"meaning": meaning, "rules": rules, "ask": ask} if ctx.history else {}))
        if found.kind in ("edit", "new_site") and ctx.builds_left() == 0:
            return {"message": clean, "kind": "question", "status": "answered", "summary": prompts.NO_BUILDS.format(builds=settings.BUILDS_PER_DAY)}
        if ask and found.kind != "question":               # a wrong guess costs a whole build, a question costs seconds
            return {"message": clean, "kind": "question", "status": "answered", "summary": ask}
        link = field or (links[0] if links and getattr(found, "follow_link", False) else "")
        if link and found.kind != "new_site":
            ctx.runlog.add("link_skipped", ok=True)
            link = ""
    wants = {"kind": "question", "do": True} if found.kind == "forge" else {"kind": found.kind}      # both get an answer and cost no build
    return {**wants, "controls": found.controls, "link": link, "message": clean, "meaning": meaning, "rules": rules, "needs_backend": found.needs_backend, "base": ctx.sandbox.head(),
            "round": 0, "review_rounds": 0}


class Picked(BaseModel):
    about: Literal["site", "forge", "both"] = "both"
    read: list[str] = Field(default_factory=list, description="file names, or file#part, from the map")


def _site_code(ctx: Context, question: str, only_map: bool = False) -> str:
    """The map of the site and the code that belongs to the question, read now. When the model cannot pick, all of the
    code; when that is too much, the plan."""
    site = codemap.read(ctx.sandbox)
    if not site.text:
        return "There are no site files yet."
    if only_map:
        return f"The map of the site:\n{site.text}\n\n[The site's code was not read: the owner wants something done in FORGE.]"
    try:
        found, _ = gateway.call_structured(TASKS["router"], Picked, prompts.PICK, f"{question}\n\nThe map:\n{site.text}", ctx.left(), quick=True)
        if found.about == "forge":
            ctx.runlog.add("picked", ok=True, read=[], about="forge")
            return f"The map of the site:\n{site.text}\n\n[The site's code was not read: the question is about FORGE.]"
        known = [name for name in found.read if name.strip().partition("#")[0] in site.files]
        code = codemap.gather(site, known) if known or not found.read else codemap.whole(site)
        ctx.runlog.add("picked", ok=bool(known) or not found.read, read=known, dropped=len(found.read) - len(known), characters=len(code))
    except gateway.BudgetExceededError:
        raise
    except gateway.ModelCallError as error:
        known, code = [], codemap.whole(site)
        ctx.runlog.add("picked", ok=False, read=[], error=str(error)[:200], characters=len(code))
    if not code and not known:
        code = codemap.gather(site, [f for f in site.files if f.startswith("spec/")]) + "\n\n[No other code was read for this question.]"
    return f"The map of the site:\n{site.text}\n\nThe code for this question:\n{code}"


def answer(state: RunState, ctx: Context) -> dict:
    """A question gets an answer, not a build."""
    with ctx.runlog.role("router"):
        try:
            before = f"The conversation so far:\n{ctx.history}\n\n" if ctx.history else ""
            question = f"The question:\n{state['message']}" + (f"\nWhat this means:\n{state['meaning']}" if state.get("meaning") else "")
            controls, do = state.get("controls", []), state.get("do", False)
            code = _site_code(ctx, before + question, only_map=do)
            now = ctx.now()
            system = f"{prompts.ANSWER}{prompts.ANSWER_MEMORY if ctx.history else ''}{prompts.ANSWER_GUIDE}\n\n{guide.text(now)}"
            if do:
                system += prompts.FORGE_DONE.format(how=f"In FORGE it is done with {' or '.join(f'[[{c}]]' for c in controls)}." if controls else "No control of FORGE was found for it.")
            asked = f"{before}Facts about the site, checked just now:\n{ctx.facts() or 'none'}\n\n{code}\n\n{question}"
            if all("LATIN" in unicodedata.name(c, "") for c in state["message"] if c.isalpha()):      # Roman Urdu stays Roman Urdu
                asked += "\n\nThe question is written in Latin letters. If it is in English, answer in English. If it is in another language, such as Urdu, answer in that language, in Latin letters only."
            text, _ = gateway.call_text(TASKS["router"], system, asked, ctx.left())
            wrong = guide.invented(text, code)
            if wrong or not text.strip():                 # one more try; after that no answer is better than an invented button
                again = f"\n\nYour first answer named {', '.join(wrong)}. FORGE has no such button or screen. Answer again with names from the guide only."
                text, _ = gateway.call_text(TASKS["router"], system, asked + (again if wrong else ""), ctx.left())
                still = guide.invented(text, code)
                ctx.runlog.add("invented" if wrong else "empty", ok=bool(text.strip()) and not still, names=wrong, again=still)
                if still or not text.strip():
                    text = prompts.NOT_SURE
        except gateway.ModelCallError as error:
            return _fail(ctx, f"The question could not be answered: {str(error)[:200]}")
    return {"status": "answered", "summary": guide.unmarked(text.strip()), "buttons": guide.buttons(text, now, controls)}


def look(state: RunState, ctx: Context) -> dict:
    """See how the website looks that the owner wants to follow. A failure never ends the run: the owner is asked instead."""
    if not state.get("link"):
        return {}
    from lib.capture import reader                        # brings the browser with it
    from lib.capture.filter import LinkProblem
    with ctx.runlog.role("reader"):
        try:
            found = reader.look(state["link"], capture.folder(ctx.runlog.run_id), ctx.left(), ctx.runlog.add)
        except Exception as error:
            known = isinstance(error, LinkProblem)
            why = str(error) if known else "Something went wrong while opening it."
            ctx.runlog.add("look", state["link"], ok=False, reason=why, error="" if known else repr(error)[:300])
            return {"look_problem": why}
        ctx.runlog.add("look", found["host"], ok=True, address=found["address"], found=found)
    return {"look": found}


def questions(state: RunState, ctx: Context) -> dict:
    first = []
    if state.get("look_problem"):                         # asked also with questions off: a guess would be worse
        first = [planner.look_question(state["link"], state["look_problem"]).model_dump()]
    if not (ctx.config.agents.planner and ctx.config.agents.questions):
        return {"questions": first} if first else {}
    seen = state.get("look")
    if seen and (about := planner.features_question(seen)):
        first = [about.model_dump()]
    with ctx.runlog.role("planner"):
        try:
            asked = [q.model_dump() for q in planner.ask_questions(_request(state), ctx.left(), **({"look": seen} if seen else {}))]
        except gateway.ModelCallError:
            asked = []                                    # questions are a help, never a reason to stop
        asked = (first + asked)[:5]
        if asked:
            ctx.runlog.add("questions", ok=True, questions=asked)
    return {"questions": asked}


def answers(state: RunState, ctx: Context) -> dict:
    """The pause for the owner's answers. A step of its own: a resumed step runs again from its top, and the
    questions must not be asked of the model twice."""
    if not state.get("questions"):
        return {}
    if state.get("reply") is None:
        return Wait("questions")
    replies = list(state["reply"] or [])
    text = planner.answers_text(state["questions"], replies)
    ctx.runlog.add("answers", role="planner", ok=True, answers=text)
    more = {"needs_backend": True} if state.get("look") and planner.wants_saved_data(state["look"], state["questions"], replies) else {}
    return {"answers": text, "reply": None, **more}


def plan(state: RunState, ctx: Context) -> dict:
    if not ctx.config.agents.planner:
        return {}
    seen = state.get("look")
    with ctx.runlog.role("planner"):
        has_database = bool(state.get("needs_backend")) and ctx.config.backend
        try:
            spec = planner.write_plan(_request(state), state.get("answers", ""), state.get("change", ""), ctx.left(),
                                      has_database=has_database, said=_said(state, ctx), admin_page=has_database and ctx.config.content,
                                      **({"look": seen} if seen else {}))
        except (gateway.ModelCallError, ValueError) as error:
            return _fail(ctx, f"The site could not be planned: {str(error)[:300]}")
        card = planner.plan_card(spec)
        ctx.runlog.add("plan", ok=True, pages=len(spec.sitemap), tests=len(spec.acceptance), card=card)
        planner.save_spec(ctx.sandbox, spec)
        view = planner.plan_view(spec)
        if seen:
            planner.save_reference(ctx.sandbox, seen, f"{state['message']}\n{state.get('answers', '')}\n{state.get('change', '')}")
            view["reference"] = planner.reference_view(seen)
            card += f"\nIt follows the structure and style of {seen['host']}, with your own words, photos, name and logo."
        if state.get("needs_backend") and ctx.config.backend:           # Phase 2: who may see and change what
            try:
                view["data"] = planner.write_backend_plan(ctx.sandbox, _request(state), state.get("answers", ""), ctx.left(),
                                                           _said(state, ctx), bool(seen), ctx.config.content)
            except (gateway.ModelCallError, ValueError) as error:
                return _fail(ctx, f"The site's data could not be planned: {str(error)[:300]}")
            card += "\nData:\n" + "\n".join(f"- {line}" for line in view["data"])
        ctx.sandbox.commit("Planner: spec")
    return {"plan": card, "plan_view": view, "routes": [p.route for p in spec.sitemap],
            "plans": state.get("plans", 0) + 1}


def approve(state: RunState, ctx: Context) -> dict:
    """The pause for plan approval (its own step, so the approved plan is the one on disk). The owner may ask for
    one change; a second refusal cancels the run."""
    if ctx.config.approve != "ask" or not state.get("plan"):
        return {"change": ""}
    if state.get("reply") is None:
        return Wait("plan")
    decision = state["reply"]
    if decision.get("approved", True):
        ctx.runlog.add("approved", role="planner", ok=True)
        return {"change": "", "reply": None}
    change = str(decision.get("change") or "").strip()
    if not change or state.get("plans", 0) >= 2:
        ctx.runlog.add("cancelled", role="planner", ok=False)
        return {"status": "cancelled", "summary": "The plan was not approved.", "change": "", "reply": None}
    ctx.runlog.add("change_asked", role="planner", ok=True, change=change)
    return {"change": change, "reply": None}


def _overview(ctx: Context, content: bool) -> str:
    """The site as it is, and for a site that starts with rows (`content`) the rules for its pages: also when a change does not touch the database."""
    return builder.site_overview(ctx.sandbox) + (f"\n\n{CONTENT_CHANGE_RULES}\n{CONTENT_PAGE_RULES}\n{ADMIN_PAGE_RULES}" if content else "")


def _has_rows(ctx: Context) -> bool:
    model = of_site(ctx.sandbox.root)[1]
    return bool(model and model.content)


def move_content(state: RunState, ctx: Context) -> dict:
    """The first step when the owner presses "Move the content into the database" on a site from before supabase/content. The plan of its data gets
    the new form here, by program; the Builder then writes the rows and takes the copies out of the pages. worker.run_one puts all back if that fails."""
    root, base = ctx.sandbox.root, ctx.sandbox.head()
    if not can_move(root):
        return {**_fail(ctx, "This site's content is in its database already."), "next": "end"}
    matrix, model = of_site(root)
    model.content = True
    for entry in matrix.tables:
        if entry.table in content_tables(matrix):
            entry.admin = {op: "allow" for op in OPS}
    ctx.sandbox.write_file("spec/data-model.json", json.dumps(model.model_dump(), indent=2, ensure_ascii=False) + "\n")
    ctx.sandbox.write_file("spec/access-matrix.yaml", dump_matrix(matrix))
    ctx.sandbox.commit("The plan for content in the database")
    return {"kind": "edit", "needs_backend": True, "base": base, "round": 0, "review_rounds": 0}


def build(state: RunState, ctx: Context) -> dict:
    content = _has_rows(ctx)
    overview = _overview(ctx, content)
    if state["kind"] == "edit":
        targets = builder.edit_targets(ctx.sandbox, f"{state['message']}\n{state.get('meaning', '')}")
        where = "\n\nPlaces that mention what the owner named:\n" + "\n".join(targets) if targets else ""
        more = f"\n\n{MOVE_TASK}" if state.get("move") else ""
        task = f"The owner wants this change to the existing site:\n{_request(state)}{more}{where}\n\n{overview}"
    else:
        spec_written = (ctx.sandbox.root / "spec" / "sitemap.json").is_file()
        task = planner.builder_task(_request(state), state.get("answers", ""), spec_written or None, overview, bool(state.get("look")))
    if state.get("needs_backend") and ctx.config.backend:              # Phase 2: the Supabase files and the rules
        added = ctx.sandbox.overlay(TEMPLATE.with_name("supabase"))
        ctx.runlog.add("backend_overlay", role="run", ok=True, files=added)
        rules = BUILDER_BACKEND_RULES + (BUILDER_CONTENT_RULES if content else "")
        first = None
        if ctx.config.backend_split and state["kind"] != "edit":       # stint 1: the database, before any page
            first = builder.run_builder(
                ctx.sandbox, f"The owner's request:\n{_request(state)}\n\n{state.get('answers', '')}\n\n"
                f"{rules}\n{builder.site_overview(ctx.sandbox)}", ctx.config, ctx.runlog,
                system=prompts.BUILDER_DATABASE, max_steps=ctx.config.limits.fix_steps, browser=False)
            if first.gate_ok:                  # a saved migration may never be edited again: save only a passing one
                ctx.sandbox.commit(f"Builder, database: {first.status}")
            task += ("\n\nThe database is already written" + (" and passed its checks" if first.gate_ok else
                     f", but its check did not pass yet ({first.reason or 'see check'}): fix that first") +
                     ". Now build the pages. Read the tables' types from src/integrations/supabase/database.types.ts "
                     "(generated from the migrations; never edit it) and use the client in "
                     "src/integrations/supabase/client.ts. Change the database only with a new migration file.")
        task += ("\n\n" + rules + "\nThe data model is in spec/data-model.json and the access matrix in "
                 "spec/access-matrix.yaml: build exactly those tables and rules. The check runs your migrations and "
                 "seed.sql on a real Postgres and then tries every rule of the matrix as a visitor and as two users. "
                 "src/integrations/supabase/client.ts is ready: it exports `supabase` (null until the site is connected "
                 "to a Supabase project) and `isSupabaseConfigured`. "
                 + ("While `supabase` is null, a part that reads rows shows its \"could not load\" message." if content else
                    "While that is false the site must still open: show "
                    "its pages and one short notice in plain words that sign-in will work once the site is connected to "
                    "its database. Name no setting or file in that notice: visitors read it."))
    elif state.get("needs_backend"):
        task += ("\n\nThere is no database in this build. Keep any data in the browser (localStorage), make the site "
                 "work fully with that, and say in your summary that data stays on the visitor's device.")
    outcome = builder.run_builder(ctx.sandbox, task, ctx.config, ctx.runlog)
    sha = ctx.sandbox.commit(f"Builder: {outcome.status}")
    return {"build": outcome.__dict__, "summary": outcome.summary, **({"good": sha} if outcome.gate_ok else {})}


def _original(ctx: Context) -> list[bytes]:
    """The other site's first screen, the top of its page, and its phone view."""
    run = ctx.runlog.run_id
    return capture.pictures(run, "first", 1) + capture.pictures(run, "desktop", 2) + capture.pictures(run, "phone", 1)


def check_qa(state: RunState, ctx: Context) -> dict:
    data: dict = {}
    with ctx.runlog.role("qa"):
        report = qa.run_qa(ctx.sandbox, planner.load_tests(ctx.sandbox), state.get("routes") or ["/"], _request(state),
                           ctx.config.agents.judge, ctx.config.agents.axe, ctx.left(),
                           **({"original": _original(ctx)} if state.get("look") else {}))
        if state.get("needs_backend") and ctx.config.backend and state["build"]["gate_ok"]:
            from lib.backend import provider
            try:
                report.access = provider.check_project(ctx.sandbox.root, ctx.sandbox.project_id).access
            except Exception as error:                    # the check database went away: say so, never pass silently
                report.access = [f"the access rules could not be checked: {str(error)[:200]}"]
            tried = datatest.check(ctx.sandbox, ctx.left)
            report.tests += tried.tests
            report.access, report.untested, data = report.access or tried.access, tried.untested, tried.for_owner()
            ctx.runlog.add("data_check", ok=not tried.tickets(), tickets=tried.tickets(), untested=tried.untested)
        sha = ctx.sandbox.commit(f"QA round {state['round']}")
        rank = list(report.rank())
        ctx.runlog.add("qa_round", ok=not report.tickets() and not report.problem, round=state["round"], sha=sha,
                       report=report.as_dict())
    best = state.get("best")
    reviewed = state.get("review") is not None            # a review fix stays unless it broke a test (the judge is noisy)
    if state["build"]["gate_ok"] and (not best or rank > best["rank"] or (reviewed and rank[0] >= best["rank"][0])):
        best = {"sha": sha, "rank": rank, "round": state["round"], "data": data}
    return {"data": data, "qa": report.as_dict(), "best": best, "tickets": report.tickets(), "round": state["round"] + 1}


def check_data(state: RunState, ctx: Context) -> dict:
    """After a change to a site with data: does all of it still save?"""
    with ctx.runlog.role("qa"):
        ctx.runlog.add("data_check", "start")
        tried = datatest.check(ctx.sandbox, ctx.left)
        ctx.sandbox.commit("Data tests")
        ctx.runlog.add("data_check", ok=not tried.tickets(), tickets=tried.tickets(), untested=tried.untested)
    return {"data": tried.for_owner(), "tickets": tried.tickets(), "data_rounds": state.get("data_rounds", 0) + 1}


def fix(state: RunState, ctx: Context) -> dict:
    """A Builder turn on a ticket list (from QA or from the Reviewer)."""
    tickets = "\n".join(f"{n}. {t}" for n, t in enumerate(state["tickets"], 1))
    task = f"The owner's request, for context:\n{_request(state)}\n\nTickets:\n{tickets}\n\n{_overview(ctx, _has_rows(ctx))}"
    outcome = builder.run_builder(ctx.sandbox, task, ctx.config, ctx.runlog, prompts.BUILDER + "\n\n" + prompts.BUILDER_FIX,
                                  ctx.config.limits.fix_steps, planned=True)
    sha = ctx.sandbox.commit(f"Builder fix: {outcome.status}")
    return {"build": {**outcome.__dict__, "summary": state["build"].get("summary", "")},
            **({"good": sha} if outcome.gate_ok else {})}


def keep_best(state: RunState, ctx: Context) -> dict:
    """After the QA rounds, the site is the best round, not the last one."""
    best = state.get("best")
    if best and best["sha"] != ctx.sandbox.head():
        sha = ctx.sandbox.restore(best["sha"], f"Keep the best QA round ({best['round']})")
        ctx.runlog.add("keep_best", role="qa", ok=True, round=best["round"], sha=best["sha"])
        return {"build": {**state["build"], "gate_ok": True}, "good": sha, "data": best.get("data", {})}
    return {}


def check_review(state: RunState, ctx: Context) -> dict:
    with ctx.runlog.role("reviewer"):
        try:
            result = qa.review(ctx.sandbox, state["base"], _request(state), True, ctx.left())
        except gateway.ModelCallError:
            result = qa.Review(findings=qa.program_findings(ctx.sandbox, state["base"]))   # the program checks still count
        tickets = qa.review_tickets(result)
        ctx.runlog.add("review", ok=not tickets, findings=[f.model_dump() for f in result.findings])
    return {"review": result.model_dump(), "tickets": tickets, "review_rounds": state["review_rounds"] + 1}


def _about_data(data: dict) -> str:
    """What the owner must know about saving: what does not work, and what nobody tried."""
    lines = []
    if data.get("failed"):
        lines.append("This does not work with the database yet. Ask me to fix it before you use the site:\n"
                     + "\n".join(f"- {name}" for name in data["failed"][:8]))
    if data.get("untested"):
        lines.append(f"Not tested: {', '.join(data['untested'][:8])}.")
    return "".join(f"\n\n{line}" for line in lines)


def finish(state: RunState, ctx: Context) -> dict:
    built = state.get("build") or {}
    if not built.get("gate_ok") and state.get("good"):    # a fix broke a site that built: the owner gets the good one
        ctx.sandbox.commit("Fix that did not build")
        ctx.sandbox.restore(state["good"], "Back to the last version that builds")
        ctx.runlog.add("restored", role="run", ok=True, sha=state["good"])
        built = {**built, "gate_ok": True}
    ctx.sandbox.commit("Run finished")
    if built.get("gate_ok"):
        early = (f"The site builds, but the builder stopped early ({built['reason']}), so the request may be only "
                 "partly done. Check the preview and ask again for anything that is missing.")
        result = {"status": "done", "summary": state.get("summary") or (early if built.get("reason") else "The site was built.")}
        result["summary"] += _about_data(state.get("data") or {})
        if state.get("controls"):
            now = ctx.now()
            result |= {"summary": f"{result['summary']}\n\n{guide.next_step(state['controls'], now)}", "buttons": guide.buttons("", now, state["controls"])}
    else:
        result = {"status": "failed", "failure": "The site does not build: " + (built.get("reason") or "the check did not pass")}
    ctx.runlog.add("finished", role="run", ok=result["status"] == "done", **result, totals=ctx.runlog.totals())
    return result


# ---------------------------------------------------------------- what comes after each step
def _after_route(state: RunState, ctx: Context) -> str:
    if state.get("status"):
        return "end"
    return {"question": "answer", "edit": "build"}.get(state["kind"], "look")


def _after_plan(state: RunState, ctx: Context) -> str:
    return "end" if state.get("status") else "approve"


def _after_approve(state: RunState, ctx: Context) -> str:
    if state.get("status"):
        return "end"
    return "plan" if state.get("change") else "build"


def _has_data(ctx: Context) -> bool:
    return ctx.config.backend and any(rel.startswith("supabase/migrations/") for rel in ctx.sandbox.list_files())


def _after_build(state: RunState, ctx: Context) -> str:
    cfg = ctx.config
    if state["kind"] == "edit" and state["build"]["gate_ok"] and cfg.agents.qa and _has_data(ctx):
        return "check_data"
    if state["kind"] == "new_site" and cfg.agents.qa and state["build"]["gate_ok"]:
        return "check_qa"
    return "check_review" if cfg.agents.reviewer and state["build"]["gate_ok"] else "finish"


def _after_data(state: RunState, ctx: Context) -> str:
    if state.get("review") is not None:                   # this was the last look, after the review's fix
        return "finish"
    if state["tickets"] and state["data_rounds"] == 1 and ctx.left() > 0:
        return "fix"
    return "check_review" if ctx.config.agents.reviewer else "finish"


def _after_qa(state: RunState, ctx: Context) -> str:
    cfg = ctx.config
    if state.get("review") is None and state["tickets"] and state["round"] < cfg.limits.qa_rounds and not state["qa"].get("problem") and ctx.left() > 0:
        return "fix"
    return "keep_best"


def _after_fix(state: RunState, ctx: Context) -> str:
    if state.get("data_rounds"):                          # a change: its data is tried again
        return "check_data" if state["build"]["gate_ok"] else "finish"
    if state.get("review") is not None:                   # a fix after the review: QA once more, no more fixes
        tested = state["build"]["gate_ok"] and state.get("qa") and ctx.left() > 0
        return "check_qa" if tested else "finish"
    return "check_qa" if state["build"]["gate_ok"] else "keep_best"


def _after_best(state: RunState, ctx: Context) -> str:
    if state.get("review") is not None:
        return "finish"
    return "check_review" if ctx.config.agents.reviewer and state["build"]["gate_ok"] else "finish"


def _after_review(state: RunState, ctx: Context) -> str:
    cfg = ctx.config
    return "fix" if state["tickets"] and state["review_rounds"] <= cfg.limits.review_rounds and ctx.left() > 0 else "finish"


STEPS = {"route": (route, _after_route), "answer": (answer, lambda s, c: "end"),
         "move_content": (move_content, lambda s, c: "end" if s.get("status") else "build"),
         "look": (look, lambda s, c: "questions"), "questions": (questions, lambda s, c: "answers"), "answers": (answers, lambda s, c: "plan"),
         "plan": (plan, _after_plan), "approve": (approve, _after_approve), "build": (build, _after_build),
         "check_qa": (check_qa, _after_qa), "check_data": (check_data, _after_data), "fix": (fix, _after_fix), "keep_best": (keep_best, _after_best),
         "check_review": (check_review, _after_review), "finish": (finish, lambda s, c: "end")}
MAX_STEPS = 60                         # a guard only: the longest real path is about 20 steps


def advance(state: RunState, ctx: Context, save: Callable[[RunState], None] = lambda state: None) -> RunState:
    """Run steps from state["next"] until the run ends or waits for the owner. `save` gets the state after every
    step. Models are pinned as the config says, and every model call goes to the run log."""
    state.setdefault("next", "route")
    state["waiting"] = ""
    with gateway.pinned_models(ctx.config.pinned(), ctx.config.fallbacks), ctx.runlog.recording():
        for _ in range(MAX_STEPS):
            if state["next"] == "end":
                break
            step, after = STEPS[state["next"]]
            update = step(state, ctx)
            if isinstance(update, Wait):
                state["waiting"] = update.kind
                ctx.runlog.add("waiting", update.kind, role="run")
                save(state)
                return state
            state.update(update)
            state["next"] = after(state, ctx)
            save(state)
        else:
            state.update(_fail(ctx, "The run took too many steps and was stopped."), next="end")
            save(state)
    return state


KEPT = ("message", "meaning", "rules", "kind", "controls", "needs_backend", "link", "look", "look_problem", "answers", "plan", "plan_view", "plans", "routes", "base")
UNFINISHED = ("The site does not build yet. Call check to see why, and fix it. Then compare the site with the plan in spec/ and finish "
              "every page and section that is missing or only half there.")


def go_on(old: RunState) -> RunState:
    """The state of a new run that continues one that did not work, with the owner's answers and approved plan. Empty
    when that run stopped before its plan was approved: then the request starts again."""
    if old.get("move"):                                   # its site was put back, so it starts from the top
        return {"message": old["message"], "move": True, "next": "move_content"}
    built = old.get("build")
    if old.get("kind") != "new_site" or not (built or old.get("next") == "build"):
        return {}
    state: RunState = {**{k: old[k] for k in KEPT if k in old}, "round": 0, "review_rounds": 0, "next": "build"}
    if built and built["status"] in ("step_limit", "stuck"):
        state |= {"next": "fix", "tickets": [UNFINISHED], "build": built}
    return state


def run_once(message: str, ctx: Context, thread_id: str = "run") -> RunState:
    """Run to the end with nobody to ask (the CLI and the evaluation): questions get no answers and the plan is
    approved as written."""
    ctx.runlog.add("run_start", role="run", message=message, config=ctx.config.model_dump())
    state = advance({"message": message}, ctx)
    while state.get("waiting"):
        state["reply"] = [] if state["waiting"] == "questions" else {"approved": True}
        state = advance(state, ctx)
    return state


def run_project(prompt: str, config, project: str | None = None, run_id: str | None = None, *sinks,
                log_dir=None) -> dict:
    """Build `prompt` into `project` (a new one when not given) and stop its sandbox afterwards. The log goes to
    data/runs/<run>.jsonl and to every extra sink. Returns the result, the totals and where things are."""
    import uuid

    from lib import settings
    from lib.orchestrator.runlog import jsonl_sink
    from lib.sandbox.sandbox import PROJECTS, open_sandbox
    run_id = run_id or uuid.uuid4().hex[:12]
    project = project or f"p-{run_id}"
    has_site = (PROJECTS / project / "package.json").is_file()
    sandbox = open_sandbox(config.sandbox, project)
    log_path = (log_dir or settings.RUNS) / f"{run_id}.jsonl"
    log = RunLog(run_id, jsonl_sink(log_path), *sinks)
    try:
        state = run_once(prompt, Context(sandbox, log, config, has_site), run_id)
    finally:
        sandbox.stop()                      # nothing keeps running once the run is over (idle shutdown)
        capture.forget(run_id)
    return {"run_id": run_id, "project": project, "config": config.name, "status": state.get("status"),
            "summary": state.get("summary", ""), "failure": state.get("failure", ""),
            "checks": (state.get("build") or {}).get("checks", 0), "qa_rounds": state.get("round", 0),
            "site": str(sandbox.root), "log": str(log_path), **log.totals()}

