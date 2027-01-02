"""
The evaluation (plan: "Evaluation and research"). It lives outside the pipeline and never shares anything with it:
the held-out tests in eval/acceptance/ are read only here, after a site is built.

For every task x config it builds the site with the headless runner, then scores what was built:
held-out acceptance tests, axe violations by severity, browser console errors, cross-page consistency, and requests /
tokens / dollars / seconds (in all and per role) from the run log. Results go to eval/results/<stamp>/results.json
and summary.md (totals per config, then one line per task).

    .venv\\Scripts\\python.exe eval/run_eval.py                                  # both configs, all 20 frontend tasks
    .venv\\Scripts\\python.exe eval/run_eval.py --only bakery,todo --lighthouse --judge
    .venv\\Scripts\\python.exe eval/run_eval.py --backend                        # the 10 Phase 2 tasks, full-backend config
    .venv\\Scripts\\python.exe eval/run_eval.py --score <project> --task bakery  # score a site that is already built

Every config in eval/configs names its provider and the exact model of every role, with fallbacks off, so the arms
differ only in agents. --judge adds the appearance score of one pinned vision model (a scorer's call: it costs about
a fifth of a cent a site and is never counted in the site's own cost). After a run, eval/analyze.py reads the same
folder for the QA-round curve, what each checker found, and the failure sheet.
"""
import argparse
import json
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT.parent), str(ROOT)]

from lib.agents import qa                                          # noqa: E402
from lib.models import gateway                                    # noqa: E402
from lib.models.config import load_config                         # noqa: E402
from lib.backend.testdb import site_running                       # noqa: E402
from lib.agents.planner import Test                               # noqa: E402
from lib.orchestrator.pipeline import run_project                            # noqa: E402
from lib.sandbox.sandbox import open_sandbox                       # noqa: E402

SERIOUS = ("serious", "critical")
JUDGE_MODEL = "anthropic/claude-haiku-5.5"      # pinned; another model family than the one that builds (plan)


def held_out(task_id: str) -> tuple[list[Test], list[str]]:
    path = ROOT / "acceptance" / f"{task_id}.json"
    if not path.is_file():                      # a Phase 2 task: its hidden tests are access rules (eval/score_backend.py)
        return [], ["/"]
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Test.model_validate(t) for t in data["tests"]], data.get("routes", ["/"])


_LOOK = """() => { const colours = new Set(), fonts = new Set();
  for (const el of document.querySelectorAll('body *')) {
    const box = el.getBoundingClientRect(); if (!box.width || !box.height) continue;
    const style = getComputedStyle(el); colours.add(style.color);
    if (style.backgroundColor !== 'rgba(0, 0, 0, 0)') colours.add(style.backgroundColor);
    fonts.add(style.fontFamily.split(',')[0].trim().replace(/["']/g, '')); }
  return {colours: [...colours], fonts: [...fonts]}; }"""
_COLOUR_LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|hsl|oklch)a?\(")


def palette_overlap(pages: list[set]) -> float | None:
    """How alike the pages' colours are: the mean share of colours two pages have in common (1.0: the same palette
    on every page). None for a one-page site, where there is nothing to compare."""
    pairs = [(a, b) for i, a in enumerate(pages) for b in pages[i + 1:]]
    return round(sum(len(a & b) / (len(a | b) or 1) for a, b in pairs) / len(pairs), 2) if pairs else None


def consistency(base: str, routes: list[str], root: Path, database: str = "") -> dict:
    """Plan: "cross-page consistency (design-token reuse and palette variance across pages)". From the running site:
    the colours and fonts each page really shows. From the source: colours typed into components instead of taken
    from the design tokens in src/index.css (0 is full token reuse)."""
    from playwright.sync_api import Error, sync_playwright
    pages, fonts = [], set()
    try:
        with sync_playwright() as p:
            browser = qa._launch(p)
            try:
                for route in routes:
                    page = qa.safe_context(browser, base, set(), database, viewport=qa.DESKTOP).new_page()
                    page.goto(base + route, wait_until="networkidle", timeout=15000)
                    seen = page.evaluate(_LOOK)
                    pages.append(set(seen["colours"]))
                    fonts |= set(seen["fonts"])
                    page.close()
            finally:
                browser.close()
    except Error:
        pass
    typed = sum(len(_COLOUR_LITERAL.findall(f.read_text(encoding="utf-8", errors="replace")))
                for f in (root / "src").rglob("*.tsx"))
    return {"pages": len(pages), "colours": len(set().union(*pages)) if pages else 0, "fonts": len(fonts),
            "palette_overlap": palette_overlap(pages), "hardcoded_colours": typed}


def role_seconds(log: Path) -> dict[str, float]:
    """Wall-clock seconds per role (plan: "wall-clock time per role"): the time before each event of the run log
    belongs to the role that logged it."""
    out: dict[str, float] = {}
    before = 0.0
    if log.is_file():
        for line in log.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            out[event["role"]] = round(out.get(event["role"], 0.0) + max(0.0, event["elapsed_s"] - before), 1)
            before = event["elapsed_s"]
    return out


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
    from lib.sandbox.processes import build_env
    if not sandbox.exec(["npm", "run", "build"]).ok:
        return "", None
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(f"npx vite preview --host 127.0.0.1 --port {port} --strictPort", shell=True, cwd=sandbox.root,
                            env=build_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(4)
    return f"http://127.0.0.1:{port}", proc


def score(project: str, task: dict, with_lighthouse: bool = False, with_judge: bool = False) -> dict:
    """Open the built site and measure it with the held-out tests. Nothing here comes from the system's own QA."""
    tests, routes = held_out(task["id"])
    sandbox = open_sandbox("local", project)
    judged, database = None, None
    try:
        with site_running(sandbox) as (base, database):
            report, shots = qa.browse(base, tests, routes, qa.axe_source(sandbox), database)
            look = consistency(base, routes, sandbox.root, database)
        if with_judge and shots and not report.problem:
            try:
                with gateway.pinned_models({"judge": JUDGE_MODEL}, False):
                    judged = qa.judge(task["prompt"], shots).score
            except gateway.ModelCallError:
                pass
        if task.get("expected_access"):
            from score_backend import backend_score
            database = backend_score(sandbox.root, project, task["expected_access"])
        marks = {}
        if with_lighthouse:
            from lib.sandbox.processes import kill_tree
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
            "axe_by_severity": dict(Counter(v.get("impact") or "unknown" for v in report.axe)),
            "console_errors": len(report.console_errors), "scoring_problem": report.problem, "lighthouse": marks,
            "consistency": look, "judge_score": judged, "backend": database}


def _mean(values: list, digits: int = 2):
    found = [v for v in values if v is not None]
    return round(sum(found) / len(found), digits) if found else None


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
            "requests_per_task": round(sum(r.get("requests", 0) for r in mine) / n, 1),
            "gate_attempts_per_task": round(sum(r.get("checks", 0) for r in mine) / n, 2),
            "qa_rounds_per_task": round(sum(r.get("qa_rounds", 0) for r in mine) / n, 2),
        }
        if not sum(r["tests_total"] for r in mine):  # the Phase 2 tasks have no held-out page tests: say nothing, not 0
            del out[config]["all_tests_passed"], out[config]["test_pass_rate"]
        extra = {                                   # shown only when the run measured them
            "judge_score": _mean([r.get("judge_score") for r in mine]),
            "palette_overlap": _mean([(r.get("consistency") or {}).get("palette_overlap") for r in mine]),
            "hardcoded_colours_per_task": _mean([(r.get("consistency") or {}).get("hardcoded_colours") for r in mine]),
            **{f"lighthouse_{form}_{mark}": _mean([((r.get("lighthouse") or {}).get(form) or {}).get(mark) for r in mine], 0)
               for form in ("mobile", "desktop") for mark in ("performance", "accessibility", "seo")},
        }
        scored = [r["backend"] for r in mine if r.get("backend") and r["backend"].get("exploit")]
        if scored:                                  # Phase 2: raw counts, as the plan asks for small sets
            extra["exploit_tests_passed"] = f"{sum(b['exploit']['passed'] for b in scored)}/{sum(b['exploit']['total'] for b in scored)}"
            extra["sites_with_a_leak"] = sum(b["exploit"]["leaks"] > 0 for b in scored)
            extra["sites_with_gate_problems"] = sum(bool(b["gate_problems"]) for b in scored)
            mutated = [b["mutation"] for b in scored if b.get("mutation")]
            extra["mutants_caught"] = f"{sum(m['caught'] for m in mutated)}/{sum(m['mutants'] for m in mutated)}"
        out[config].update({k: v for k, v in extra.items() if v is not None})
    return out


def per_task(rows: list[dict]) -> str:
    """One line per task and config (plan: "report raw counts and a per-prompt table")."""
    lines = ["| task | config | built | held-out tests | steps | serious axe | console errors | gate attempts | "
             "QA rounds | requests | cost $ | seconds |", "|---|" + "---|" * 11]
    for r in rows:
        lines.append(f"| {r['task']} | {r['config']} | {'yes' if r['status'] == 'done' else r['status']} | "
                     f"{r['tests_passed']}/{r['tests_total']} | {r['steps_passed']}/{r['steps_total']} | {r['axe_serious']} | "
                     f"{r['console_errors']} | {r.get('checks', 0)} | {r.get('qa_rounds', 0)} | {r.get('requests', 0)} | "
                     f"{r['cost_usd']:.4f} | {r['seconds']:.0f} |")
    return "\n".join(lines) + "\n"


def table(summary: dict) -> str:
    """One line per measure, one column per config: it stays readable however many measures there are."""
    names = list(summary)
    keys = list(dict.fromkeys(k for row in summary.values() for k in row))
    lines = ["| measure | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    lines += [f"| {key} | " + " | ".join(str(summary[name].get(key, "")) for name in names) + " |" for key in keys]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build every task with every config and score the results.")
    parser.add_argument("--configs", nargs="+", default=[str(ROOT / "configs" / "single-agent.json"), str(ROOT / "configs" / "full.json")])
    parser.add_argument("--tasks", default=str(ROOT / "tasks" / "frontend.json"))
    parser.add_argument("--only", help="comma-separated task ids")
    parser.add_argument("--lighthouse", action="store_true", help="also run Lighthouse (downloads it with npx)")
    parser.add_argument("--judge", action="store_true", help=f"also score the look with the pinned judge ({JUDGE_MODEL})")
    parser.add_argument("--backend", action="store_true", help="the Phase 2 run: the backend tasks with the full-backend config")
    parser.add_argument("--score", help="only score this already-built project; needs --task")
    parser.add_argument("--task", help="the task id for --score")
    args = parser.parse_args()
    if args.backend:
        args.tasks, args.configs = str(ROOT / "tasks" / "backend.json"), [str(ROOT / "configs" / "full-backend.json")]
    tasks = json.loads(Path(args.tasks).read_text(encoding="utf-8"))
    if args.score:
        task = next((t for t in tasks if t["id"] == args.task), None)
        if not task:
            print(f"--score needs --task with one of: {', '.join(t['id'] for t in tasks)}")
            return 2
        print(json.dumps(score(args.score, task, args.lighthouse, args.judge), indent=2, ensure_ascii=False))
        return 0

    configs = [load_config(path) for path in args.configs]
    for config in configs:             # an arm run on another provider than its config names would not be comparable
        if config.provider and config.provider != gateway.provider():
            print(f"Config '{config.name}' is pinned to the provider '{config.provider}', but BUILDER_PROVIDER is "
                  f"'{gateway.provider()}'. Change one of them.")
            return 2
        if config.backend:
            from lib.backend import provider
            if problem := provider.available():
                print(f"Config '{config.name}' builds databases. {problem}")
                return 2
    if args.only:
        tasks = [t for t in tasks if t["id"] in args.only.split(",")]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / "results" / stamp
    out_dir.mkdir(parents=True)
    rows = []
    for task in tasks:                 # interleaved: every config builds a prompt before the next prompt starts, so a
        for config in configs:         # slow provider hour or a rate limit hits all arms alike (plan: "arms run interleaved")
            project = f"eval-{stamp}-{config.name}-{task['id']}"
            try:
                built = run_project(task["prompt"], config, project, log_dir=out_dir / "logs")
                marks = score(project, task, args.lighthouse, args.judge)
            except Exception as error:                        # one broken task never ends the whole evaluation
                built = {"status": "crashed", "failure": f"{type(error).__name__}: {error}"[:300],
                         "total": {"cost_usd": 0, "input_tokens": 0, "output_tokens": 0, "requests": 0}, "seconds": 0}
                marks = {"tests_passed": 0, "tests_total": len(held_out(task["id"])[0]), "steps_passed": 0,
                         "steps_total": 0, "failed_tests": [], "axe_violations": 0, "axe_serious": 0,
                         "console_errors": 0, "scoring_problem": "not scored", "lighthouse": {}, "axe_by_severity": {},
                         "consistency": None, "judge_score": None, "backend": None}
            total = built["total"]
            rows.append({"task": task["id"], "lang": task["lang"], "config": config.name, "project": project,
                         "run_id": built.get("run_id", ""),
                         "status": built["status"], "failure": built.get("failure", ""),
                         "checks": built.get("checks", 0), "qa_rounds": built.get("qa_rounds", 0),
                         "requests": total["requests"], "tokens": total["input_tokens"] + total["output_tokens"],
                         "cost_usd": total["cost_usd"], "seconds": built["seconds"], "roles": built.get("roles", {}),
                         "role_seconds": role_seconds(out_dir / "logs" / f"{built.get('run_id', 'none')}.jsonl"),
                         "provider": config.provider or gateway.provider(), "models": config.models, **marks})
            print(f"{config.name:14} {task['id']:14} {rows[-1]['status']:8} tests {marks['tests_passed']}/"
                  f"{marks['tests_total']}  ${total['cost_usd']:.4f}", flush=True)
            (out_dir / "results.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    summary = summarise(rows)
    (out_dir / "summary.md").write_text(f"# Evaluation {stamp}\n\n{table(summary)}\n## Per task\n\n{per_task(rows)}", encoding="utf-8")
    print(table(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
