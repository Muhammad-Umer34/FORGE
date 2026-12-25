"""The evaluation's own files: every task has held-out tests the runner can read, and the summary adds up."""
import importlib.util
import json
from pathlib import Path

EVAL = Path(__file__).resolve().parents[1] / "eval"
spec = importlib.util.spec_from_file_location("eval_run", EVAL / "run.py")
eval_run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eval_run)


def test_every_frontend_task_has_held_out_tests_that_start_by_opening_a_page():
    tasks = json.loads((EVAL / "tasks" / "frontend.json").read_text(encoding="utf-8"))
    assert len(tasks) == 20 and len({t["id"] for t in tasks}) == 20
    assert sum(t["lang"] != "en" for t in tasks) >= 3
    for task in tasks:
        tests, routes = eval_run.held_out(task["id"])
        assert len(tests) >= 1 and routes and all(t.steps[0].action == "goto" for t in tests), task["id"]
    assert len(json.loads((EVAL / "tasks" / "backend.json").read_text(encoding="utf-8"))) == 10


def test_both_arms_pin_the_same_models_and_differ_only_in_agents():
    single, full = (eval_run.load_config(EVAL / "configs" / f"{n}.json") for n in ("single-agent", "full"))
    assert single.models == full.models and not single.fallbacks and not full.fallbacks
    assert not single.agents.planner and not single.agents.qa and full.agents.planner and full.agents.reviewer


def test_summary_is_per_config():
    row = {"status": "done", "tests_passed": 2, "tests_total": 2, "axe_serious": 1, "console_errors": 0,
           "cost_usd": 0.10, "tokens": 1000, "seconds": 60}
    rows = [{**row, "config": "full"}, {**row, "config": "full", "tests_passed": 1, "cost_usd": 0.30},
            {**row, "config": "single-agent", "status": "failed", "tests_passed": 0}]
    summary = eval_run.summarise(rows)
    assert summary["full"] == {"tasks": 2, "built": 2, "all_tests_passed": 1, "test_pass_rate": 0.75,
                               "axe_serious_per_task": 1.0, "console_errors_per_task": 0.0, "cost_usd_per_task": 0.2,
                               "tokens_per_task": 1000, "seconds_per_task": 60.0}
    assert summary["single-agent"]["built"] == 0 and "| full |" in eval_run.table(summary)


def test_weighted_kappa():
    spec = importlib.util.spec_from_file_location("agreement", Path(__file__).resolve().parents[1] / "eval" / "agreement.py")
    agreement = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agreement)
    assert agreement.weighted_kappa([0, 3, 5, 2], [0, 3, 5, 2]) == 1.0
    assert agreement.weighted_kappa([5, 5, 0, 0], [0, 0, 5, 5]) < 0
    assert agreement.compare([4, 3, 5], [4, 4, 2]) == {"sites": 3, "equal": 0.33, "within_one": 0.67, "kappa": agreement.weighted_kappa([4, 3, 5], [4, 4, 2])}
