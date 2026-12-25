"""
The evaluation (plan: "Evaluation and research"). It lives outside the pipeline and never shares anything with it:
the held-out tests in eval/acceptance/ are read only here, after a site is built.

For every task x config it builds the site with the headless runner, then scores what was built:
held-out acceptance tests, axe violations, browser console errors, and requests / tokens / dollars / seconds from the
run log. Results go to eval/results/<stamp>/results.json and summary.md.

    .venv\\Scripts\\python.exe eval/run.py                                  # both configs, all 20 tasks
    .venv\\Scripts\\python.exe eval/run.py --only bakery,todo --lighthouse
    .venv\\Scripts\\python.exe eval/run.py --score <project> --task bakery  # score a site that is already built

Use one pinned model and fallbacks off in both configs (they are, in eval/configs), so the arms differ only in agents.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from lib.agents import qa                                          # noqa: E402
from lib.models.config import load_config                         # noqa: E402
from lib.agents.planner import Test                               # noqa: E402
from lib.orchestrator.run import run_project                            # noqa: E402
from lib.sandbox.sandbox import open_sandbox                       # noqa: E402

SERIOUS = ("serious", "critical")


def held_out(task_id: str) -> tuple[list[Test], list[str]]:
    data = json.loads((ROOT / "acceptance" / f"{task_id}.json").read_text(encoding="utf-8"))
    return [Test.model_validate(t) for t in data["tests"]], data.get("routes", ["/"])


def lighthouse(url: str) -> dict:
    """Lighthouse category scores (0-100) for the phone and the desktop profile, or {} when it cannot run.
    `url` must serve the production build (see `score`), or performance reads lower than it is."""
    marks = {}
    for form, flag in (("mobile", ""), ("desktop", " --preset=desktop")):
        try:
            out = subprocess.run(f'npx --yes lighthouse "{url}" --quiet --output=json --chrome-flags="--headless=new"{flag} '
                                 "--only-categories=performance,accessibility,best-practices,seo",
                                 shell=True, capture_output=True, text=True, timeout=240, encoding="utf-8", errors="replace")
            marks[form] = {k: round((v.get("score") or 0) * 100) for k, v in json.loads(out.stdout)["categories"].items()}
        except Exception:
            pass
    return marks


def serve_build(sandbox):
    """Build the site and serve dist/ with `vite preview`; returns (url, process). Lighthouse measures this."""
    import socket
    from lib.sandbox.proc import build_env
    if not sandbox.exec(["npm", "run", "build"]).ok:
        return "", None
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(f"npx vite preview --host 127.0.0.1 --port {port} --strictPort", shell=True, cwd=sandbox.root,
                            env=build_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(4)
    return f"http://127.0.0.1:{port}", proc


def score(project: str, task_id: str, with_lighthouse: bool = False) -> dict:
    """Open the built site and measure it with the held-out tests."""
    tests, routes = held_out(task_id)
    sandbox = open_sandbox("local", project)
    try:
        base = sandbox.start_preview()
        report, _ = qa.browse(base, tests, routes, qa.axe_source(sandbox))
        marks = {}
        if with_lighthouse:
            from lib.sandbox.proc import kill_tree
            url, proc = serve_build(sandbox)
            try:
                marks = lighthouse(url) if url else {}
            finally:
                if proc:
                    kill_tree(proc)
    finally:
        sandbox.stop()
    return {"tests_passed": sum(t.passed for t in report.tests), "tests_total": len(report.tests),
            "steps_passed": report.steps_passed, "steps_total": report.steps_total,
            "failed_tests": [t.detail for t in report.tests if not t.passed],
            "axe_violations": len(report.axe), "axe_serious": sum(v.get("impact") in SERIOUS for v in report.axe),
            "console_errors": len(report.console_errors), "scoring_problem": report.problem, "lighthouse": marks}


def summarise(rows: list[dict]) -> dict:
    """Per config: how many sites built, the share of held-out tests passed, and the mean cost of a task."""
    out: dict[str, dict] = {}
    for config in dict.fromkeys(r["config"] for r in rows):
        mine = [r for r in rows if r["config"] == config]
        n = len(mine)
        total = sum(r["tests_total"] for r in mine) or 1
        out[config] = {
            "tasks": n,
            "built": sum(r["status"] == "done" for r in mine),
            "all_tests_passed": sum(r["tests_total"] > 0 and r["tests_passed"] == r["tests_total"] for r in mine),
            "test_pass_rate": round(sum(r["tests_passed"] for r in mine) / total, 3),
            "axe_serious_per_task": round(sum(r["axe_serious"] for r in mine) / n, 2),
            "console_errors_per_task": round(sum(r["console_errors"] for r in mine) / n, 2),
            "cost_usd_per_task": round(sum(r["cost_usd"] for r in mine) / n, 4),
            "tokens_per_task": round(sum(r["tokens"] for r in mine) / n),
            "seconds_per_task": round(sum(r["seconds"] for r in mine) / n, 1),
        }
    return out


def table(summary: dict) -> str:
    keys = list(next(iter(summary.values())))
    lines = ["| config | " + " | ".join(keys) + " |", "|---|" + "---|" * len(keys)]
    lines += [f"| {name} | " + " | ".join(str(row[k]) for k in keys) + " |" for name, row in summary.items()]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build every task with every config and score the results.")
    parser.add_argument("--configs", nargs="+", default=[str(ROOT / "configs" / "single-agent.json"), str(ROOT / "configs" / "full.json")])
    parser.add_argument("--tasks", default=str(ROOT / "tasks" / "frontend.json"))
    parser.add_argument("--only", help="comma-separated task ids")
    parser.add_argument("--lighthouse", action="store_true", help="also run Lighthouse (downloads it with npx)")
    parser.add_argument("--score", help="only score this already-built project; needs --task")
    parser.add_argument("--task", help="the task id for --score")
    args = parser.parse_args()
    if args.score:
        print(json.dumps(score(args.score, args.task, args.lighthouse), indent=2, ensure_ascii=False))
        return 0

    tasks = json.loads(Path(args.tasks).read_text(encoding="utf-8"))
    if args.only:
        tasks = [t for t in tasks if t["id"] in args.only.split(",")]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / "results" / stamp
    out_dir.mkdir(parents=True)
    rows = []
    configs = [load_config(path) for path in args.configs]
    for task in tasks:                 # interleaved: every config builds a prompt before the next prompt starts, so a
        for config in configs:         # slow provider hour or a rate limit hits all arms alike (plan: "arms run interleaved")
            project = f"eval-{stamp}-{config.name}-{task['id']}"
            try:
                built = run_project(task["prompt"], config, project, log_dir=out_dir / "logs")
                marks = score(project, task["id"], args.lighthouse)
            except Exception as error:                        # one broken task never ends the whole evaluation
                built = {"status": "crashed", "failure": f"{type(error).__name__}: {error}"[:300],
                         "total": {"cost_usd": 0, "input_tokens": 0, "output_tokens": 0, "requests": 0}, "seconds": 0}
                marks = {"tests_passed": 0, "tests_total": len(held_out(task["id"])[0]), "steps_passed": 0,
                         "steps_total": 0, "failed_tests": [], "axe_violations": 0, "axe_serious": 0,
                         "console_errors": 0, "scoring_problem": "not scored", "lighthouse": {}}
            total = built["total"]
            rows.append({"task": task["id"], "lang": task["lang"], "config": config.name, "project": project,
                         "run_id": built.get("run_id", ""),
                         "status": built["status"], "failure": built.get("failure", ""),
                         "checks": built.get("checks", 0), "qa_rounds": built.get("qa_rounds", 0),
                         "requests": total["requests"], "tokens": total["input_tokens"] + total["output_tokens"],
                         "cost_usd": total["cost_usd"], "seconds": built["seconds"], "roles": built.get("roles", {}),
                         **marks})
            print(f"{config.name:14} {task['id']:14} {rows[-1]['status']:8} tests {marks['tests_passed']}/"
                  f"{marks['tests_total']}  ${total['cost_usd']:.4f}", flush=True)
            (out_dir / "results.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    summary = summarise(rows)
    (out_dir / "summary.md").write_text(f"# Evaluation {stamp}\n\n{table(summary)}", encoding="utf-8")
    print(table(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
