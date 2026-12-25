"""
One run of the agentic pipeline, as a LangGraph graph (the plan's flow):

    route -> questions -> answers -> plan -> approve -> build -> qa <-> fix (at most qa_rounds) -> keep the best round -> review -> finish

Only the Builder writes code; the Gate, QA and the Reviewer check it. Small edits skip the Planner and QA. Every
role's switch and model comes from the run's AgenticConfig, so an evaluation arm is only a different config.

The graph's state holds small facts only. The work itself is on disk in the project's git repository (the spec, the
site, qa/report.json): the roles talk through files. The live objects (sandbox, run log, config) travel in
`config["configurable"]["ctx"]` and are never saved. The two pauses (the Planner's questions, plan approval) are
LangGraph interrupts, so a run compiled with a checkpointer can wait for the owner.
"""
from dataclasses import dataclass
from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from agents.agentic.backend.prompts import BUILDER_BACKEND_RULES
from agents.agentic.sandbox import TEMPLATE
from agents import gateway
from agents.agentic import builder, planner, prompts, qa
from agents.agentic.config import TASKS, AgenticConfig
from agents.agentic.runlog import RunLog
from agents.agentic.sandbox import Sandbox


@dataclass
class Context:
    sandbox: Sandbox
    runlog: RunLog
    config: AgenticConfig
    has_site: bool = False             # the project already had a built site before this run

    def left(self) -> float:
        """What the run may still spend."""
        return self.config.limits.max_cost_usd - self.runlog.cost()


class RunState(TypedDict, total=False):
    message: str                       # the owner's message, without pasted keys
    kind: str                          # new_site | edit | question
    needs_backend: bool
    questions: list[dict]
    answers: str
    plan: str                          # the plan card, in plain words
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
    review: dict
    review_rounds: int
    status: str                        # done | failed | answered | cancelled
    summary: str
    failure: str


def _ctx(config: RunnableConfig) -> Context:
    return config["configurable"]["ctx"]


def _fail(ctx: Context, why: str) -> dict:
    ctx.runlog.add("failed", role="run", ok=False, reason=why)
    return {"status": "failed", "failure": why}


# ---------------------------------------------------------------- the steps
def route(state: RunState, config: RunnableConfig) -> dict:
    ctx = _ctx(config)
    with ctx.runlog.role("router"):
        try:
            found, clean, removed = planner.route_message(state["message"], ctx.has_site, ctx.config.agents.router, ctx.left())
        except gateway.ModelCallError as error:
            return _fail(ctx, f"The request could not be read: {str(error)[:200]}")
        ctx.runlog.add("route", found.kind, ok=True, needs_backend=found.needs_backend, reason=found.reason,
                       keys_removed=removed)
    return {"message": clean, "kind": found.kind, "needs_backend": found.needs_backend, "base": ctx.sandbox.head(),
            "round": 0, "review_rounds": 0}


def answer(state: RunState, config: RunnableConfig) -> dict:
    """A question gets an answer, not a build."""
    ctx = _ctx(config)
    with ctx.runlog.role("router"):
        try:
            text, _ = gateway.call_text(TASKS["router"], "Answer the owner's question about their website in a few "
                                        "plain sentences. You cannot change the site in this answer.",
                                        f"{builder.site_overview(ctx.sandbox)}\n\nThe question:\n{state['message']}", ctx.left())
        except gateway.ModelCallError as error:
            return _fail(ctx, f"The question could not be answered: {str(error)[:200]}")
    return {"status": "answered", "summary": text.strip()}


def questions(state: RunState, config: RunnableConfig) -> dict:
    ctx = _ctx(config)
    if not (ctx.config.agents.planner and ctx.config.agents.questions):
        return {}
    with ctx.runlog.role("planner"):
        try:
            asked = [q.model_dump() for q in planner.ask_questions(state["message"], ctx.left())]
        except gateway.ModelCallError:
            asked = []                                    # questions are a help, never a reason to stop
        if asked:
            ctx.runlog.add("questions", ok=True, questions=asked)
    return {"questions": asked}


def answers(state: RunState, config: RunnableConfig) -> dict:
    """The pause for the owner's answers. A step of its own: a resumed step runs again from its top, and the
    questions must not be asked of the model twice."""
    if not state.get("questions"):
        return {}
    given = interrupt({"kind": "questions", "questions": state["questions"]})      # the answers, in order
    text = planner.answers_text(state["questions"], list(given or []))
    _ctx(config).runlog.add("answers", role="planner", ok=True, answers=text)
    return {"answers": text}


def plan(state: RunState, config: RunnableConfig) -> dict:
    ctx = _ctx(config)
    if not ctx.config.agents.planner:
        return {}
    with ctx.runlog.role("planner"):
        try:
            spec = planner.write_plan(state["message"], state.get("answers", ""), state.get("change", ""), ctx.left())
        except (gateway.ModelCallError, ValueError) as error:
            return _fail(ctx, f"The site could not be planned: {str(error)[:300]}")
        card = planner.plan_card(spec)
        ctx.runlog.add("plan", ok=True, pages=len(spec.sitemap), tests=len(spec.acceptance), card=card)
        planner.save_spec(ctx.sandbox, spec)
        ctx.sandbox.commit("Planner: spec")
    return {"plan": card, "routes": [p.route for p in spec.sitemap], "plans": state.get("plans", 0) + 1}


def approve(state: RunState, config: RunnableConfig) -> dict:
    """The pause for plan approval (its own step, so the approved plan is the one on disk). The owner may ask for
    one change; a second refusal cancels the run."""
    ctx = _ctx(config)
    if ctx.config.approve != "ask" or not state.get("plan"):
        return {"change": ""}
    decision = interrupt({"kind": "plan", "plan": state["plan"]}) or {}
    if decision.get("approved", True):
        return {"change": ""}
    change = str(decision.get("change") or "").strip()
    if not change or state.get("plans", 0) >= 2:
        ctx.runlog.add("cancelled", role="planner", ok=False)
        return {"status": "cancelled", "summary": "The plan was not approved.", "change": ""}
    return {"change": change}


def build(state: RunState, config: RunnableConfig) -> dict:
    ctx = _ctx(config)
    overview = builder.site_overview(ctx.sandbox)
    if state["kind"] == "edit":
        targets = builder.edit_targets(ctx.sandbox, state["message"])
        where = "\n\nPlaces that mention what the owner named:\n" + "\n".join(targets) if targets else ""
        task = f"The owner wants this change to the existing site:\n{state['message']}{where}\n\n{overview}"
    else:
        spec_written = (ctx.sandbox.root / "spec" / "sitemap.json").is_file()
        task = planner.builder_task(state["message"], state.get("answers", ""), spec_written or None, overview)
    if state.get("needs_backend") and ctx.config.backend:              # Phase 2: the Supabase files and the rules
        added = ctx.sandbox.overlay(TEMPLATE.with_name(TEMPLATE.name + "-supabase"))
        ctx.runlog.add("backend_overlay", role="run", ok=True, files=added)
        task += "\n\n" + BUILDER_BACKEND_RULES
    elif state.get("needs_backend"):
        task += ("\n\nThere is no database in this build. Keep any data in the browser (localStorage), make the site "
                 "work fully with that, and say in your summary that data stays on the visitor's device.")
    outcome = builder.run_builder(ctx.sandbox, task, ctx.config, ctx.runlog)
    sha = ctx.sandbox.commit(f"Builder: {outcome.status}")
    return {"build": outcome.__dict__, "summary": outcome.summary, **({"good": sha} if outcome.gate_ok else {})}


def check_qa(state: RunState, config: RunnableConfig) -> dict:
    ctx = _ctx(config)
    with ctx.runlog.role("qa"):
        report = qa.run_qa(ctx.sandbox, planner.load_tests(ctx.sandbox), state.get("routes") or ["/"], state["message"],
                           ctx.config.agents.judge, ctx.config.agents.axe, ctx.left())
        sha = ctx.sandbox.commit(f"QA round {state['round']}")
        rank = list(report.rank())
        ctx.runlog.add("qa_round", ok=not report.tickets() and not report.problem, round=state["round"], sha=sha,
                       report=report.as_dict())
    best = state.get("best")
    reviewed = state.get("review") is not None            # a review fix stays unless it broke a test (the judge is noisy)
    if state["build"]["gate_ok"] and (not best or rank > best["rank"] or (reviewed and rank[0] >= best["rank"][0])):
        best = {"sha": sha, "rank": rank, "round": state["round"]}
    return {"qa": report.as_dict(), "best": best, "tickets": report.tickets(), "round": state["round"] + 1}


def fix(state: RunState, config: RunnableConfig) -> dict:
    """A Builder turn on a ticket list (from QA or from the Reviewer)."""
    ctx = _ctx(config)
    tickets = "\n".join(f"{n}. {t}" for n, t in enumerate(state["tickets"], 1))
    task = f"The owner's request, for context:\n{state['message']}\n\nTickets:\n{tickets}\n\n{builder.site_overview(ctx.sandbox)}"
    outcome = builder.run_builder(ctx.sandbox, task, ctx.config, ctx.runlog, prompts.BUILDER + "\n\n" + prompts.BUILDER_FIX,
                                  ctx.config.limits.fix_steps, planned=True)
    sha = ctx.sandbox.commit(f"Builder fix: {outcome.status}")
    return {"build": {**outcome.__dict__, "summary": state["build"].get("summary", "")},
            **({"good": sha} if outcome.gate_ok else {})}


def keep_best(state: RunState, config: RunnableConfig) -> dict:
    """After the QA rounds, the site is the best round, not the last one."""
    ctx, best = _ctx(config), state.get("best")
    if best and best["sha"] != ctx.sandbox.head():
        sha = ctx.sandbox.restore(best["sha"], f"Keep the best QA round ({best['round']})")
        ctx.runlog.add("keep_best", role="qa", ok=True, round=best["round"], sha=best["sha"])
        return {"build": {**state["build"], "gate_ok": True}, "good": sha}
    return {}


def check_review(state: RunState, config: RunnableConfig) -> dict:
    ctx = _ctx(config)
    with ctx.runlog.role("reviewer"):
        try:
            result = qa.review(ctx.sandbox, state["base"], state["message"], True, ctx.left())
        except gateway.ModelCallError:
            result = qa.Review(findings=qa.program_findings(ctx.sandbox, state["base"]))   # the program checks still count
        tickets = qa.review_tickets(result)
        ctx.runlog.add("review", ok=not tickets, findings=[f.model_dump() for f in result.findings])
    return {"review": result.model_dump(), "tickets": tickets, "review_rounds": state["review_rounds"] + 1}


def finish(state: RunState, config: RunnableConfig) -> dict:
    ctx = _ctx(config)
    built = state.get("build") or {}
    if not built.get("gate_ok") and state.get("good"):    # a fix broke a site that built: the owner gets the good one
        ctx.sandbox.commit("Fix that did not build")
        ctx.sandbox.restore(state["good"], "Back to the last version that builds")
        ctx.runlog.add("restored", role="run", ok=True, sha=state["good"])
        built = {**built, "gate_ok": True}
    ctx.sandbox.commit("Run finished")
    if built.get("gate_ok"):
        result = {"status": "done", "summary": state.get("summary") or "The site was built."}
    else:
        result = {"status": "failed", "failure": "The site does not build: " + (built.get("reason") or "the check did not pass")}
    ctx.runlog.add("finished", role="run", ok=result["status"] == "done", **result, totals=ctx.runlog.totals())
    return result


# ---------------------------------------------------------------- the edges
def _after_route(state: RunState) -> str:
    if state.get("status"):
        return END
    return {"question": "answer", "edit": "build"}.get(state["kind"], "questions")


def _after_plan(state: RunState) -> str:
    return END if state.get("status") else "approve"


def _after_approve(state: RunState) -> str:
    if state.get("status"):
        return END
    return "plan" if state.get("change") else "build"


def _after_build(state: RunState, config: RunnableConfig) -> str:
    cfg = _ctx(config).config
    if state["kind"] == "new_site" and cfg.agents.qa and state["build"]["gate_ok"]:
        return "check_qa"
    return "check_review" if cfg.agents.reviewer and state["build"]["gate_ok"] else "finish"


def _after_qa(state: RunState, config: RunnableConfig) -> str:
    cfg = _ctx(config).config
    if state.get("review") is None and state["tickets"] and state["round"] < cfg.limits.qa_rounds and not state["qa"].get("problem") and _ctx(config).left() > 0:
        return "fix"
    return "keep_best"


def _after_fix(state: RunState, config: RunnableConfig) -> str:
    if state.get("review") is not None:                   # a fix after the review: QA once more, no more fixes
        tested = state["build"]["gate_ok"] and state.get("qa") and _ctx(config).left() > 0
        return "check_qa" if tested else "finish"
    return "check_qa" if state["build"]["gate_ok"] else "keep_best"


def _after_best(state: RunState, config: RunnableConfig) -> str:
    if state.get("review") is not None:
        return "finish"
    return "check_review" if _ctx(config).config.agents.reviewer and state["build"]["gate_ok"] else "finish"


def _after_review(state: RunState, config: RunnableConfig) -> str:
    cfg = _ctx(config).config
    return "fix" if state["tickets"] and state["review_rounds"] <= cfg.limits.review_rounds and _ctx(config).left() > 0 else "finish"


def build_agentic_graph() -> StateGraph:
    """Compile it with a checkpointer when a run may pause (questions on, or approve "ask")."""
    graph = StateGraph(RunState)
    for name, node in (("route", route), ("answer", answer), ("questions", questions), ("answers", answers), ("plan", plan), ("approve", approve),
                       ("build", build),
                       ("check_qa", check_qa), ("fix", fix), ("keep_best", keep_best), ("check_review", check_review),
                       ("finish", finish)):
        graph.add_node(name, node)
    graph.add_edge(START, "route")
    graph.add_conditional_edges("route", _after_route, ["answer", "build", "questions", END])
    graph.add_edge("answer", END)
    graph.add_edge("questions", "answers")
    graph.add_edge("answers", "plan")
    graph.add_conditional_edges("plan", _after_plan, ["approve", END])
    graph.add_conditional_edges("approve", _after_approve, ["plan", "build", END])
    graph.add_conditional_edges("build", _after_build, ["check_qa", "check_review", "finish"])
    graph.add_conditional_edges("check_qa", _after_qa, ["fix", "keep_best"])
    graph.add_conditional_edges("fix", _after_fix, ["check_qa", "keep_best", "finish"])
    graph.add_conditional_edges("keep_best", _after_best, ["check_review", "finish"])
    graph.add_conditional_edges("check_review", _after_review, ["fix", "finish"])
    graph.add_edge("finish", END)
    return graph


def run_once(message: str, ctx: Context, thread_id: str = "run") -> RunState:
    """Run to the end with no pauses (the CLI and the evaluation). Models are pinned as the config says."""
    graph = build_agentic_graph().compile()
    with gateway.pinned_models(ctx.config.pinned(), ctx.config.fallbacks), ctx.runlog.recording():
        ctx.runlog.add("run_start", role="run", message=message, config=ctx.config.model_dump())
        return graph.invoke({"message": message}, {"configurable": {"ctx": ctx, "thread_id": thread_id},
                                                    "recursion_limit": 60})


def run_project(prompt: str, config, project: str | None = None, run_id: str | None = None, *sinks,
                log_dir=None) -> dict:
    """Build `prompt` into `project` (a new one when not given) and stop its sandbox afterwards. The log goes to
    builds/agentic/_runs/<run>.jsonl and to every extra sink. Returns the result, the totals and where things are."""
    import uuid

    from agents.agentic.runlog import RunLog, jsonl_sink
    from agents.agentic.sandbox import PROJECTS, open_sandbox
    run_id = run_id or uuid.uuid4().hex[:12]
    project = project or f"p-{run_id}"
    has_site = (PROJECTS / project / "package.json").is_file()
    sandbox = open_sandbox(config.sandbox, project)
    log_path = (log_dir or PROJECTS / "_runs") / f"{run_id}.jsonl"
    log = RunLog(run_id, jsonl_sink(log_path), *sinks)
    try:
        state = run_once(prompt, Context(sandbox, log, config, has_site), run_id)
    finally:
        sandbox.stop()                      # nothing keeps running once the run is over (idle shutdown)
    return {"run_id": run_id, "project": project, "config": config.name, "status": state.get("status"),
            "summary": state.get("summary", ""), "failure": state.get("failure", ""),
            "checks": (state.get("build") or {}).get("checks", 0), "qa_rounds": state.get("round", 0),
            "site": str(sandbox.root), "log": str(log_path), **log.totals()}

