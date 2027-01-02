"""The whole agentic run on fakes: a scripted Builder, a scripted sandbox, a planner and a browser that answer what
the test says. What is checked is the flow: which roles run, the QA rounds, keeping the best round, the review fix,
the two pauses, and that an evaluation arm is only a config."""
import json
import pytest
from lib.models import gateway
from lib.agents import codemap, datatest, planner, prompts, qa
from lib.models.config import AgenticConfig, Agents, single_agent
from lib.orchestrator import pipeline
from lib.orchestrator.pipeline import Context, advance, run_once
from lib.orchestrator.runlog import RunLog
from fakes import ScriptedModel, say
from test_core import PLAN, ScriptedSandbox

SPEC = planner.Spec(
    sitemap=[planner.Page(route="/", title="Home", purpose="Welcome visitors.",
                          sections=[planner.Section(name="Hero", shows="The bakery's name")])],
    design_tokens=planner.Tokens(primary="#7c2d12", secondary="#fed7aa", accent="#ea580c", background="#fffbeb",
                                 foreground="#1c1917", muted="#f5f5f4", heading_font="Georgia, serif",
                                 body_font="system-ui, sans-serif", tone="warm"),
    acceptance=[planner.Test(id="t1", name="Home shows the name",
                             steps=[planner.Step(action="goto", path="/"),
                                    planner.Step(action="expect_text", text="Sweet Crumbs")])])


def write(n):
    return say("", ("write", {"path": "src/pages/Home.tsx",
                              "content": f"export default function Home() {{ return <main><h1>Sweet Crumbs {n}</h1></main> }}\n"}))


CHECK = say("", ("check", {}))
DONE = say("", ("complete", {"summary": "A bakery page.", "criteria_met": ["c1"]}))
TURN = [say("", PLAN), write(0), CHECK, DONE]


def fix_turn(n):
    return [write(n), CHECK, say("", ("complete", {"summary": "Fixed.", "criteria_met": []}))]


def report(passed: bool, score: int = 4) -> qa.QaReport:
    result = qa.TestResult("t1", "Home shows the name", passed, 2 if passed else 1, 2, "" if passed else "step 2: not found")
    return qa.QaReport(tests=[result], judge_score=score)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A context plus the knobs the tests turn."""
    class World:
        box = ScriptedSandbox(tmp_path / "site").create()
        log = RunLog("run1")
        reports: list = []
        reviews: list = []
        route = planner.Route(kind="new_site")
        structured: list = []
        pick: list | Exception = ["src/pages/Home.tsx", "src/pages/MadeUp.tsx"]

        def ctx(self, config=None, has_site=False):
            return Context(self.box, self.log, config or AgenticConfig(), has_site)

        def model(self, *script):
            scripted = ScriptedModel(*script)
            monkeypatch.setattr(gateway, "_agent_once", scripted)
            return scripted

    w = World()
    w.box.start_preview = lambda: "http://site"

    def structured(task, schema, system, user, budget_usd=None, quick=False):
        w.structured.append(schema.__name__)
        if issubclass(schema, planner.Route):
            return w.route, gateway.CallUsage()
        if schema is pipeline.Picked:
            if isinstance(w.pick, Exception):
                raise w.pick
            return pipeline.Picked(read=w.pick), gateway.CallUsage()
        if schema is planner.Spec:
            w.asked_for_plan = user
            return SPEC, gateway.CallUsage()
        if schema is planner.Questions:
            return planner.Questions(questions=[planner.Question(text="Which pages?", options=["Home", "Menu"])]), gateway.CallUsage()
        if schema is qa.Review:
            return (w.reviews.pop(0) if w.reviews else qa.Review()), gateway.CallUsage()
        raise AssertionError(schema)

    monkeypatch.setattr(gateway, "call_structured", structured)
    monkeypatch.setattr(qa, "browse", lambda base, tests, routes, axe="", database="": (w.reports.pop(0), [b"png"]))
    monkeypatch.setattr(qa, "judge", lambda request, shots, budget_usd=None, stock_photos=False, original=(): qa.Verdict(score=4))
    return w


def kinds(log):
    return [e["kind"] for e in log.events if e["role"] != "builder" and e["kind"] not in ("model_call", "gate")]


def test_trying_again_goes_on_with_the_answers_and_the_plan(world):
    old = {"message": "A shop", "kind": "new_site", "needs_backend": True, "answers": "All of them", "plan": "5 pages", "look": {"brand": "X"}, "next": "end",
           "status": "failed", "failure": "It does not build", "build": {"status": "step_limit", "gate_ok": False}, "round": 2}
    state = pipeline.go_on(old)
    assert state["next"] == "fix" and state["answers"] == "All of them" and state["needs_backend"] and state["round"] == 0
    assert "status" not in state and "failure" not in state and state["tickets"]
    assert pipeline.go_on({**old, "build": {"status": "failed", "gate_ok": False}})["next"] == "build"
    assert pipeline.go_on({**old, "build": None}) == {} and pipeline.go_on({**old, "kind": "edit"}) == {} and pipeline.go_on({}) == {}


def test_full_run_passes_first_time(world):
    world.model(*TURN)
    world.reports = [report(True)]
    state = run_once("A page for my bakery Sweet Crumbs", world.ctx())
    assert state["status"] == "done" and state["summary"] == "A bakery page."
    assert kinds(world.log) == ["run_start", "route", "plan", "qa_round", "review", "finished"]
    assert world.box.read_file("spec/acceptance.yaml").count("expect_text") == 1
    assert '"steps_passed": 2' in world.box.read_file("qa/report.json")
    messages = world.box.git("log", "--format=%s").output.split("\n")
    assert messages[:4] == ["Run finished", "QA round 0", "Builder: done", "Planner: spec"]


def test_qa_failures_go_back_to_the_builder_and_the_best_round_is_kept(world):
    model = world.model(*TURN, *fix_turn(1), *fix_turn(2))
    better = report(True)
    better.console_errors = ["Failed to load /logo.png"]                        # passes its tests, one ticket left
    world.reports = [report(False), better, report(False)]                      # round 1 is the best; round 2 got worse
    state = run_once("A page for my bakery", world.ctx())
    assert state["status"] == "done" and state["round"] == 3 and state["best"]["round"] == 1
    assert "Sweet Crumbs 1" in world.box.read_file("src/pages/Home.tsx")          # not round 2's "Sweet Crumbs 2"
    assert "keep_best" in kinds(world.log)
    ticket_turn = model.seen[4][0][1]
    assert 'Acceptance test "Home shows the name" failed: step 2: not found' in ticket_turn
    assert model.offered[4][0] == "plan" and "edit" in model.offered[4]           # a fix turn needs no new plan


def test_single_agent_config_runs_only_builder_and_gate(world):
    world.model(*TURN)
    state = run_once("A page for my bakery", world.ctx(single_agent()))
    assert state["status"] == "done" and world.structured == []
    assert kinds(world.log) == ["run_start", "route", "finished"]
    assert not (world.box.root / "spec").exists()


def test_a_blocking_review_gets_one_fix(world):
    world.model(*TURN, *fix_turn(1))
    world.reports = [report(True), report(True)]
    world.reviews = [qa.Review(findings=[qa.Finding(file="src/pages/Home.tsx", blocking=True, issue="An API key is in the code."),
                                         qa.Finding(blocking=False, issue="Could be prettier.")])]
    state = run_once("A page for my bakery", world.ctx())
    assert state["status"] == "done" and state["review_rounds"] == 1
    assert kinds(world.log).count("review") == 1 and kinds(world.log).count("qa_round") == 2   # the fix is tested too
    assert "Sweet Crumbs 1" in world.box.read_file("src/pages/Home.tsx")


def test_a_change_outside_src_is_a_change(world):
    """A new price lives in the database and the browser tab's title in index.html: neither touches src/."""
    def found(*files):
        base = world.box.head()
        for rel in files:
            world.box.write_file(rel, f"{rel} {base}")
        world.box.commit("x")
        return [f.issue for f in qa.program_findings(world.box, base)]
    assert "empty template" in found("supabase/content/1_menu.sql", "spec/sitemap.json")[0]       # nothing was ever built
    assert found("src/pages/Home.tsx") == found("supabase/content/2_price.sql") == found("index.html") == []
    assert found() == found("spec/sitemap.json", "qa/report.json") == ["Nothing was changed for this request."]


def test_a_review_fix_that_breaks_a_test_is_undone(world):
    world.model(*TURN, *fix_turn(1))
    world.reports = [report(True), report(False)]
    world.reviews = [qa.Review(findings=[qa.Finding(blocking=True, issue="An API key is in the code.")])]
    state = run_once("A page for my bakery", world.ctx())
    assert state["status"] == "done" and kinds(world.log).count("review") == 1
    assert "Sweet Crumbs 1" not in world.box.read_file("src/pages/Home.tsx") and "keep_best" in kinds(world.log)


def test_a_fix_that_breaks_the_build_is_undone(tmp_path, world):
    world.box.checks = [True, "src/pages/Home.tsx(1,1): error TS1005: broken", "x(1,1): error TS1: still", "x(1,1): error TS1: still"]
    broken = [write(9), CHECK, write(8), CHECK, write(7), CHECK, say("", ("explain", {"explanation": "It will not compile."}))]
    world.model(*TURN, *broken)
    world.reports = [report(True)]
    world.reviews = [qa.Review(findings=[qa.Finding(blocking=True, issue="Unfinished.")])]
    state = run_once("A page for my bakery", world.ctx())
    assert state["status"] == "done" and "restored" in kinds(world.log)
    assert "Sweet Crumbs 0" in world.box.read_file("src/pages/Home.tsx")


def test_a_site_that_never_builds_fails_plainly(world):
    world.box.checks = ["src/a.ts(1,1): error TS1: no"] * 4
    world.model(say("", PLAN), write(0), CHECK, write(1), CHECK, write(2), CHECK, say("It will not compile."))
    state = run_once("A page", world.ctx(single_agent()))
    assert state["status"] == "failed" and "does not build" in state["failure"]


def test_edit_skips_planner_and_qa_and_question_gets_an_answer(world, monkeypatch):
    world.route = planner.Route(kind="edit")
    world.model(*TURN)
    state = run_once('Change "Home" to say hello', world.ctx(has_site=True))
    assert state["status"] == "done" and "Spec" not in world.structured and "qa_round" not in kinds(world.log)
    world.route = planner.Route(kind="question")
    asked = []
    monkeypatch.setattr(gateway, "call_text", lambda task, system, user, budget_usd=None: (asked.append(user), ("It has one page.", gateway.CallUsage()))[1])
    assert run_once("How many pages?", world.ctx(has_site=True)) ["summary"] == "It has one page."
    assert "--- src/pages/Home.tsx ---" in asked[0]          # answered from the page code, not the file list alone
    assert "The map of the site:" in asked[0] and "MadeUp" not in asked[0] and "--- src/main.tsx ---" not in asked[0]
    picked = next(e for e in world.log.events if e["kind"] == "picked")["payload"]
    assert picked["read"] == ["src/pages/Home.tsx"] and picked["dropped"] == 1
    for nothing_picked in (gateway.ModelCallError("no"), ["src/pages/MadeUp.tsx"]):        # then the whole code is read
        world.pick = nothing_picked
        run_once("How many pages?", world.ctx(has_site=True))
        assert "--- src/main.tsx ---" in asked[-1] and "--- src/pages/Home.tsx ---" in asked[-1]
    monkeypatch.setattr(codemap, "MAX_CODE", 10)             # too large for that: say it, do not guess
    run_once("How many pages?", world.ctx(has_site=True))
    assert "No other code was read" in asked[-1]


def test_without_builds_left_only_a_question_goes_on(world, monkeypatch):
    context = world.ctx(has_site=True)
    context.builds_left = lambda: 0
    world.route = planner.Route(kind="edit", ask="Which button?")
    state = run_once("Make the button blue", context)              # no builder model is set up: a build would fail here
    assert state["status"] == "answered" and state["kind"] == "question" and "Nothing was changed" in state["summary"]
    world.route = planner.Route(kind="question")
    monkeypatch.setattr(gateway, "call_text", lambda *a, **k: ("Use [[Download zip]].", gateway.CallUsage()))
    context.now = lambda: pipeline.guide.Now(built=True)
    state = run_once("How do I get the code?", context)
    assert state["summary"] == 'Use "Download zip".' and state["buttons"] == ["download"]


def test_something_done_in_forge_gets_its_button_and_never_starts_a_build(world, monkeypatch):
    context, asked = world.ctx(has_site=True), []
    context.builds_left = lambda: 0                                 # and it needs no build
    context.now = lambda: pipeline.guide.Now(built=True, has_database=True, supabase=True)
    monkeypatch.setattr(gateway, "call_text", lambda task, system, user, budget_usd=None: (asked.append((system, user)), ("You do that yourself.", gateway.CallUsage()))[1])
    world.route = planner.Route(kind="forge", controls=["Connect Supabase"])
    state = run_once("link it to my database", context)             # no builder model is set up: a build would fail here
    assert (state["status"], state["kind"], state["buttons"]) == ("answered", "question", ["connect_supabase"])
    assert "it is done with [[Connect Supabase]]" in asked[0][0] and "Picked" not in world.structured
    world.route = planner.Route(kind="forge")
    assert run_once("put it on my own domain", context)["buttons"] == [] and "No control of FORGE was found" in asked[1][0]


def test_a_change_that_also_asks_for_something_in_forge_does_both(world):
    world.route = planner.Route(kind="edit", controls=["Download zip", "Publish"])
    context = world.ctx(has_site=True)
    context.now = lambda: pipeline.guide.Now(built=True)
    model = world.model(*TURN)
    state = run_once('Change "Home" to say hello, then publish and download it', context)
    assert state["status"] == "done" and state["buttons"] == ["download"]
    assert 'You also asked for "Download zip", which you do yourself' in state["summary"] and "Right now only team accounts can publish" in state["summary"]
    assert "Not your work" in str(model.__dict__) or "Not your work" in pipeline._request(state)


def test_a_question_about_forge_reads_the_guide_and_never_shows_an_invented_button(world, monkeypatch):
    world.route, replies, asked = planner.Route(kind="question"), [], []
    monkeypatch.setattr(gateway, "call_text", lambda task, system, user, budget_usd=None: (asked.append((system, user)), (replies.pop(0), gateway.CallUsage()))[1])
    monkeypatch.setattr(pipeline, "_site_code", lambda ctx, question, only_map=False: "[code] <button>Order now</button>")

    def ask(question, *answers):
        replies[:], asked[:] = answers, []
        return run_once(question, world.ctx(has_site=True))["summary"]
    assert ask("Where is it?", "Press [[Publish]].") == 'Press "Publish".' and "[[Connect Supabase]]" in asked[0][0]
    assert ask("Where is it?", "Press [[Report a problem]].", "Press [[Download full log]].") == 'Press "Download full log".'
    assert "named Report a problem" in asked[1][1]
    assert ask("Where is it?", "Press [[A]].", "Press [[B]].") == ask("Where is it?", "", " ") == prompts.NOT_SURE
    assert ask("Where is it?", "", "Here.") == "Here."
    ask("button kahan hai?", "x")
    assert "Latin letters" in asked[0][1]
    ask("بٹن کہاں ہے؟", "x")
    assert "Latin letters" not in asked[0][1]


def test_the_plan_says_what_forge_added(world):
    asked, added = SPEC.sitemap[0].model_copy(deep=True), SPEC.sitemap[0].model_copy(deep=True)
    asked.route, asked.why = "/menu", planner.Why(source="owner", asked="a menu", reason="You asked for it.")
    added.route, added.why = "/blog", planner.Why(source="FORGE", reason="Visitors like news.")
    spec = SPEC.model_copy(update={"sitemap": [SPEC.sitemap[0], asked, added]})
    assert [p["added"] for p in planner.plan_view(spec)["pages"]] == [False, False, True]
    card = planner.plan_card(spec).splitlines()
    assert card[3].endswith("Added by FORGE. Visitors like news.") and sum("Added by" in line for line in card) == 1
    planner.save_spec(world.box, spec)
    assert json.loads(world.box.read_file("spec/sitemap.json"))[1]["why"] == {"source": "owner", "reason": "You asked for it.", "asked": "a menu"}


def test_pasted_keys_never_reach_a_model(world):
    model = world.model(*TURN)
    world.reports = [report(True)]
    state = run_once("A bakery page. My key is sk-" + "a" * 40, world.ctx())
    assert "sk-aaa" not in state["message"] and "sk-aaa" not in str(model.seen)
    assert next(e for e in world.log.events if e["kind"] == "route")["payload"]["keys_removed"] == ["openai_key"]


def test_run_pauses_for_answers_and_plan_approval(world):
    world.model(*TURN)
    world.reports = [report(True)]
    config = AgenticConfig(agents=Agents(questions=True, reviewer=False), approve="ask")
    saved = []
    ctx = world.ctx(config)
    state = advance({"message": "A bakery page"}, ctx, lambda s: saved.append(json.loads(json.dumps(s))))
    assert state["waiting"] == "questions" and state["questions"][0]["text"] == "Which pages?"
    state = advance({**saved[-1], "reply": ["Home only"]}, ctx)            # from the saved copy, as after a restart
    assert state["waiting"] == "plan" and "1 page(s)" in state["plan"]
    state = advance({**state, "reply": {"approved": False, "change": "Make it green"}}, ctx)
    assert state["waiting"] == "plan"
    final = advance({**state, "reply": {"approved": True}}, ctx)
    assert final["next"] == "end" and not final["waiting"]
    assert final["status"] == "done" and final["answers"].endswith("Which pages? Home only")
    assert world.structured.count("Questions") == 1 and world.structured.count("Spec") == 2


def test_spec_problems_are_plain_sentences():
    bad = SPEC.model_copy(deep=True)
    bad.sitemap[0].route = "/home"
    bad.acceptance[0].steps = [planner.Step(action="click", role="button"), planner.Step(action="goto", path="/nope")]
    problems = planner.spec_problems(bad)
    assert any("no home page" in p for p in problems) and any("needs: name" in p for p in problems)
    assert any("must start with a goto" in p for p in problems) and any('"/nope", which is not a page' in p for p in problems)
    assert planner.spec_problems(SPEC) == []


def test_qa_rank_and_tickets():
    good, bad = report(True, 5), report(False, 5)
    assert good.rank() > bad.rank()
    bad.axe = [{"id": "label", "impact": "critical", "help": "Form elements must have labels", "nodes": 2, "target": "input"},
               {"id": "region", "impact": "moderate", "help": "x", "nodes": 1, "target": "div"}]
    bad.console_errors, bad.judge_score, bad.judge_fixes = ["boom"], 2, ["Stack the hero on phones"]
    tickets = bad.tickets()
    assert tickets[0].startswith("Acceptance test") and any("Accessibility (critical)" in t for t in tickets)
    assert not any("moderate" in t for t in tickets) and tickets[-1].startswith("Look (scored 2/5)")


def test_a_site_with_data_is_built_in_two_stints_database_first(world, monkeypatch):
    """Plan, Phase 2: one Builder, two stints with different prompts; the split is a config switch."""
    monkeypatch.setattr(planner, "write_backend_plan", lambda *a, **k: ["Notes: other users cannot see your notes."])
    world.route = planner.Route(kind="new_site", needs_backend=True)
    turns = lambda: [e["payload"]["task"] for e in world.log.events if e["kind"] == "turn_start"]

    world.model(*TURN, *TURN)
    world.reports = [report(True)]
    state = run_once("A private notes app", world.ctx(AgenticConfig(backend=True)))
    assert state["status"] == "done" and state["plan_view"]["data"] == ["Notes: other users cannot see your notes."]
    database, pages = turns()
    assert "Rules for the database" in database and "Now build the pages" not in database
    assert "The database is already written and passed its checks. Now build the pages." in pages
    assert "Builder, database: done" in world.box.git("log", "--format=%s").output
    assert "must not create an account" in world.asked_for_plan     # tested before any database is connected
    assert (world.box.root / "src/integrations/supabase/database.types.ts").is_file()      # the overlay's placeholder

    world.log.events.clear()
    world.model(say("", PLAN), write(1), CHECK, DONE)      # a real change, or the Reviewer objects
    world.reports = [report(True)]
    run_once("A private notes app", world.ctx(AgenticConfig(backend=True, backend_split=False)))
    assert len(turns()) == 1


def tried(*failed, untested=()):
    return datatest.DataReport([qa.TestResult(f"d{n}", name, False, 1, 2, "add to notes: refused") for n, name in enumerate(failed)], [], list(untested))


@pytest.mark.parametrize("answers, turns, says", [
    ([tried(untested=["live updates", "read notes (src/pages/Home.tsx)"])], 1, "Not tested: live updates, read notes."),
    ([tried("Add a note"), tried()], 2, ""),
    ([tried("Add a note"), tried("Add a note")], 2, "This does not work with the database yet"),            # one repair, then the owner hears it
])
def test_a_change_to_a_site_with_data_is_tried_in_the_test_database(world, monkeypatch, answers, turns, says):
    monkeypatch.setattr(datatest, "check", lambda box, left: answers.pop(0))
    world.route = planner.Route(kind="edit")
    world.box.write_file("supabase/migrations/20260101000000_notes.sql", "-- nothing here: the Gate tries real SQL\n")
    world.model(*TURN, *(fix_turn(1) if turns == 2 else []))
    state = run_once("Make the title bigger", world.ctx(AgenticConfig(backend=True), has_site=True))
    assert state["status"] == "done" and answers == [] and sum(e["kind"] == "turn_start" for e in world.log.events) == turns
    assert (says in state["summary"]) if says else state["summary"] == "A bakery page."
    assert "refused" not in state["summary"] and "src/" not in state["summary"]


def test_a_change_to_a_site_without_data_needs_no_database(world, monkeypatch):
    monkeypatch.setattr(datatest, "check", lambda *a: pytest.fail("there is nothing to try"))
    world.route = planner.Route(kind="edit")
    world.model(*TURN)
    assert run_once("Make the title bigger", world.ctx(AgenticConfig(backend=True), has_site=True))["status"] == "done"
