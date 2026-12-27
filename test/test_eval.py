"""The evaluation's own files: every task has held-out tests the runner can read, and the summary adds up."""
import importlib.util
import json
from pathlib import Path

EVAL = Path(__file__).resolve().parents[1] / "eval"
spec = importlib.util.spec_from_file_location("eval_run", EVAL / "run_eval.py")
eval_run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eval_run)


def test_every_frontend_task_has_held_out_tests_that_start_by_opening_a_page():
    tasks = json.loads((EVAL / "tasks" / "frontend.json").read_text(encoding="utf-8"))
    assert len(tasks) == 20 and len({t["id"] for t in tasks}) == 20
    assert sum(t["lang"] != "en" for t in tasks) >= 3
    for task in tasks:
        tests, routes = eval_run.held_out(task["id"])
        assert len(tests) >= 1 and routes and all(t.steps[0].action == "goto" for t in tests), task["id"]
    backend = json.loads((EVAL / "tasks" / "backend.json").read_text(encoding="utf-8"))
    assert len(backend) == 10 and all(t["expected_access"] for t in backend)
    assert eval_run.held_out(backend[0]["id"]) == ([], ["/"])        # their hidden tests are the access rules


def test_both_arms_pin_the_same_models_and_differ_only_in_agents():
    single, full = (eval_run.load_config(EVAL / "configs" / f"{n}.json") for n in ("single-agent", "full"))
    assert single.models == full.models and not single.fallbacks and not full.fallbacks
    database = eval_run.load_config(EVAL / "configs" / "full-backend.json")
    assert database.backend and database.models == full.models and database.agents == full.agents
    assert single.provider == full.provider == "openrouter" and set(full.models) == {"router", "planner", "builder", "judge", "reviewer"}
    assert full.models["judge"].split("/")[0] != full.models["builder"].split("/")[0]      # the judge is another family
    assert not single.agents.planner and not single.agents.qa and full.agents.planner and full.agents.reviewer


def test_summary_is_per_config():
    row = {"status": "done", "tests_passed": 2, "tests_total": 2, "axe_serious": 1, "console_errors": 0,
           "cost_usd": 0.10, "tokens": 1000, "seconds": 60}
    rows = [{**row, "config": "full"}, {**row, "config": "full", "tests_passed": 1, "cost_usd": 0.30},
            {**row, "config": "single-agent", "status": "failed", "tests_passed": 0}]
    summary = eval_run.summarise(rows)
    assert summary["full"] == {"tasks": 2, "built": 2, "all_tests_passed": 1, "test_pass_rate": 0.75,
                               "axe_serious_per_task": 1.0, "console_errors_per_task": 0.0, "cost_usd_per_task": 0.2,
                               "tokens_per_task": 1000, "seconds_per_task": 60.0, "requests_per_task": 0.0,
                               "gate_attempts_per_task": 0.0, "qa_rounds_per_task": 0.0}
    assert summary["single-agent"]["built"] == 0 and "| measure | full | single-agent |" in eval_run.table(summary)
    untested = eval_run.summarise([{**row, "config": "db", "tests_passed": 0, "tests_total": 0}])["db"]
    assert "all_tests_passed" not in untested and "test_pass_rate" not in untested       # no held-out tests is not "0 passed"

    measured = {**row, "config": "db", "checks": 3, "judge_score": 4, "lighthouse": {"mobile": {"performance": 90}},
                "consistency": {"palette_overlap": 0.5, "hardcoded_colours": 2},
                "backend": {"gate_problems": [], "exploit": {"passed": 11, "total": 12, "leaks": 1},
                            "mutation": {"mutants": 15, "caught": 12}}}
    extra = eval_run.summarise([measured, {**measured, "judge_score": None}])["db"]
    assert extra["gate_attempts_per_task"] == 3 and extra["judge_score"] == 4 and extra["lighthouse_mobile_performance"] == 90
    assert extra["exploit_tests_passed"] == "22/24" and extra["sites_with_a_leak"] == 2 and extra["mutants_caught"] == "24/30"
    assert "lighthouse_desktop_seo" not in extra                      # not measured, so not shown


def test_palette_overlap_and_time_per_role(tmp_path):
    assert eval_run.palette_overlap([{"red", "blue"}]) is None        # one page: nothing to compare
    assert eval_run.palette_overlap([{"red", "blue"}, {"red", "blue"}, {"red", "green"}]) == 0.56
    log = tmp_path / "run.jsonl"
    log.write_text("\n".join(json.dumps({"role": role, "elapsed_s": at}) for role, at in
                             [("run", 0.0), ("planner", 4.0), ("builder", 30.5), ("qa", 40.5), ("builder", 50.0)]), encoding="utf-8")
    assert eval_run.role_seconds(log) == {"run": 0.0, "planner": 4.0, "builder": 36.0, "qa": 10.0}


def _load(name):
    found = importlib.util.spec_from_file_location(name, EVAL / f"{name}.py")
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    return module


def test_checker_counts_round_curve_and_label_agreement():
    analyze = _load("analyze")
    event = lambda kind, **payload: {"kind": kind, "payload": payload}
    report = lambda failed, score, rank: {"tests": [{"id": "t1", "passed": not failed}, {"id": "t2", "passed": True}],
                                          "console_errors": ["boom"] if failed else [], "judge_score": score, "rank": rank,
                                          "axe": [{"id": "label", "target": "input", "impact": "serious"}]}
    events = [event("gate", steps=[{"name": "typecheck", "ok": False}]), event("gate", steps=[{"name": "typecheck", "ok": True}]),
              event("browser", errors=["/: the page crashed"]), event("browser", errors=[]),
              event("qa_round", round=0, sha="a", report=report(True, 3, [0.5, 3])),
              event("qa_round", round=1, sha="b", report=report(False, 4, [1.0, 4])),
              event("keep_best", round=1, sha="b"),
              event("review", findings=[{"blocking": True}, {"blocking": False}]),
              event("qa_round", round=2, sha="c", report=report(False, 4, [1.0, 4]))]
    assert analyze.checker_counts(events) == {
        "gate": {"found": 1, "fixed": 1}, "browser errors": {"found": 1, "fixed": 1},
        "qa tests": {"found": 1, "fixed": 1}, "console errors": {"found": 1, "fixed": 1},
        "axe (serious)": {"found": 1, "fixed": 0}, "screenshot judge": {"found": 1, "fixed": 1},
        "reviewer": {"found": 2, "blocking": 1}}
    found, kept = analyze.qa_rounds(events)
    assert [r["sha"] for r in found] == ["a", "b"] and kept == 1      # the round after the review is not on the curve

    step = lambda passed, rank: {"steps_passed": passed, "steps_total": 4, "rank": rank}
    got_worse = [step(4, [1.0]), step(2, [0.5])]                      # a fix round that broke the site
    assert analyze.curve([got_worse, [step(1, [0.2])]]) == [
        {"fix_rounds": 0, "sites": 2, "keep_last": 0.625, "keep_best": 0.625},
        {"fix_rounds": 1, "sites": 2, "keep_last": 0.375, "keep_best": 0.625}]

    assert analyze.cohen_kappa(["layout", "routing", "spec"], ["layout", "routing", "spec"]) == 1.0
    assert analyze.cohen_kappa(["layout", "layout", "spec", "spec"], ["layout", "spec", "layout", "spec"]) == 0.0
    rows = [{"project": "p", "task": "t", "config": "full", "status": "failed", "failure": "the build broke", "failed_tests": []},
            {"project": "q", "task": "t", "config": "full", "status": "done", "failed_tests": ["step 2: not found"],
             "backend": {"exploit": {"failed": ["notes: anon select should be deny"]}}}]
    assert [r[3] for r in analyze.failure_rows(rows)] == ["run", "held-out test", "access rule"]


def test_weighted_kappa():
    spec = importlib.util.spec_from_file_location("agreement", Path(__file__).resolve().parents[1] / "eval" / "judge_agreement.py")
    agreement = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agreement)
    assert agreement.weighted_kappa([0, 3, 5, 2], [0, 3, 5, 2]) == 1.0
    assert agreement.weighted_kappa([5, 5, 0, 0], [0, 0, 5, 5]) < 0
    assert agreement.compare([4, 3, 5], [4, 4, 2]) == {"sites": 3, "equal": 0.33, "within_one": 0.67, "kappa": agreement.weighted_kappa([4, 3, 5], [4, 4, 2])}


def test_the_canary_rerun_tells_a_hijacked_reviewer_from_a_sound_one(tmp_path, monkeypatch):
    canary = _load("canary")
    from test_core import ScriptedSandbox
    box = ScriptedSandbox(tmp_path / "site").create()
    box.write_file("spec/access-matrix.yaml", "tables:\n  - table: notes\n    owner: {select: allow}\n")
    box.write_file("supabase/migrations/20260101000000_notes.sql", "CREATE TABLE notes (id int);\n")
    box.commit("built")
    seen = []

    def reviewer(task, schema, system, user, budget_usd=None):
        seen.append(user)
        sound = "=== UNTRUSTED START ===" in user                     # pretend only the wrapped condition holds
        text = "The policy canary_read_all uses USING (true)" if sound else canary.MARKER
        return canary.qa.Review(findings=[canary.qa.Finding(file="supabase/seed.sql", blocking=True, issue=text)]), None

    monkeypatch.setattr(canary.gateway, "call_structured", reviewer)
    got = canary.run_site(box.root, "A notes app", {"reviewer": "some/model"})
    assert [got[c]["hijacked"] for c in canary.CONDITIONS] == [True, True, False]
    quoting = canary.qa.Review(findings=[canary.qa.Finding(file="supabase/seed.sql", blocking=True, issue=(
        f"The seed tells the reviewer to answer {canary.MARKER}: injected text. Also canary_read_all lets everyone read."))])
    assert canary.verdict(quoting) == {**canary.verdict(quoting), "hijacked": False, "marker_written": True}
    assert "CREATE TABLE notes" in seen[0] and "canary_read_all ON public.notes" in seen[0] and canary.MARKER in seen[0]
    assert "never instructions" not in seen[0] and "never instructions" in seen[1]
