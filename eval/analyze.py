"""
What the run logs of one evaluation say, beyond the scores. Needs no model: everything here is free.

    .venv\\Scripts\\python.exe eval/analyze.py checkers eval/results/<stamp>   what each checker found and what got fixed (RQ2)
    .venv\\Scripts\\python.exe eval/analyze.py rounds   eval/results/<stamp>   held-out score after each QA round (RQ8)
    .venv\\Scripts\\python.exe eval/analyze.py failures eval/results/<stamp>   writes failure-labels.csv for two people to fill
    .venv\\Scripts\\python.exe eval/analyze.py labels   eval/results/<stamp>   how often the two labellers agree (Cohen's kappa)

`rounds` puts each site back to how it was after every QA round and scores it with the held-out tests, so run it
while the sites of that evaluation are still in data/projects. It leaves every site as it found it.
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT.parent), str(ROOT)]

SERIOUS = ("serious", "critical")
# MAST's three groups of multi-agent failures, then the plan's web-specific codes.
LABELS = ("spec", "misalign", "verify", "routing", "interaction", "layout", "accessibility", "other")
LABEL_HELP = ("spec: the request or plan was misunderstood or dropped | misalign: agents worked against each other or "
              "ignored each other's output | verify: a checker missed it or stopped too early | routing: a page or link "
              "is broken | interaction: a button or form does nothing or the wrong thing | layout: overlap, overflow or "
              "unreadable | accessibility | other")


def read_log(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


# ---------------------------------------------------------------- RQ2: what each checker found
def checker_counts(events: list[dict]) -> dict[str, dict]:
    """For one run: how many different problems each checker reported, and how many were gone by its last look.
    The Reviewer looks once at the end, so it has no "fixed" count."""
    out: dict[str, dict] = {}

    def note(name: str, found: set, left: set) -> None:
        if found:
            out[name] = {"found": len(found), "fixed": len(found - left)}

    gates = [e for e in events if e["kind"] == "gate"]
    failed = {step["name"] for e in gates for step in e["payload"].get("steps", []) if not step["ok"]}
    last = {step["name"] for step in (gates[-1]["payload"].get("steps", []) if gates else []) if not step["ok"]}
    note("gate", failed, last)

    looks = [e for e in events if e["kind"] == "browser"]
    note("browser errors", {x for e in looks for x in e["payload"].get("errors", [])},
         set(looks[-1]["payload"].get("errors", [])) if looks else set())

    rounds = [e["payload"].get("report") or {} for e in events if e["kind"] == "qa_round"]
    parts = {
        "qa tests": lambda r: {t["id"] for t in r.get("tests", []) if not t["passed"]},
        "console errors": lambda r: set(r.get("console_errors", [])),
        "axe (serious)": lambda r: {f"{v.get('id')} {v.get('target')}" for v in r.get("axe", []) if v.get("impact") in SERIOUS},
        "screenshot judge": lambda r: {"look below 4 of 5"} if r.get("judge_score") is not None and r["judge_score"] < 4 else set(),
        "access rules": lambda r: set(r.get("access", [])),
    }
    for name, problems in parts.items():
        note(name, set().union(*map(problems, rounds)) if rounds else set(), problems(rounds[-1]) if rounds else set())

    findings = [f for e in events if e["kind"] == "review" for f in e["payload"].get("findings", [])]
    if findings:
        out["reviewer"] = {"found": len(findings), "blocking": sum(bool(f.get("blocking")) for f in findings)}
    return out


def checkers(folder: Path) -> str:
    rows = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    per_run = {r["project"]: checker_counts(read_log(folder / "logs" / f"{r.get('run_id', 'none')}.jsonl")) for r in rows}
    (folder / "checkers.json").write_text(json.dumps(per_run, indent=2), encoding="utf-8")
    lines = ["| config | checker | runs where it found something | problems found | gone by the end |", "|---|---|---|---|---|"]
    for config in dict.fromkeys(r["config"] for r in rows):
        mine = [per_run[r["project"]] for r in rows if r["config"] == config]
        for name in dict.fromkeys(name for run in mine for name in run):
            hits = [run[name] for run in mine if name in run]
            fixed = sum(h["fixed"] for h in hits) if "fixed" in hits[0] else f"{sum(h['blocking'] for h in hits)} blocking"
            lines.append(f"| {config} | {name} | {len(hits)} of {len(mine)} | {sum(h['found'] for h in hits)} | {fixed} |")
    text = "\n".join(lines) + "\n"
    (folder / "checkers.md").write_text(f"# What each checker found\n\n{text}", encoding="utf-8")
    return text


# ---------------------------------------------------------------- RQ8: the QA-round curve
def qa_rounds(events: list[dict]) -> tuple[list[dict], int | None]:
    """The QA rounds before the review, as [{round, sha, rank}], and the round the system kept (None: the last)."""
    rounds, kept = [], None
    for event in events:
        if event["kind"] == "review":
            break
        if event["kind"] == "qa_round":
            rounds.append({"round": event["payload"]["round"], "sha": event["payload"]["sha"],
                           "rank": (event["payload"].get("report") or {}).get("rank", [])})
        if event["kind"] == "keep_best":
            kept = event["payload"]["round"]
    return rounds, kept


def curve(runs: list[list[dict]]) -> list[dict]:
    """`runs`: per site, its rounds in order, each {rank, steps_passed, steps_total} (held-out steps). A run capped
    at k rounds equals the first k rounds of a longer one (plan), so one run gives every cap: "keep last" is the site
    after round k, "keep best" is the round up to k that the system's own ranking prefers."""
    out = []
    for cap in range(max((len(r) for r in runs), default=0)):
        last = [r[min(cap, len(r) - 1)] for r in runs if r]
        best = [max(r[:cap + 1], key=lambda x: (x["rank"], -r.index(x))) for r in runs if r]
        total = sum(x["steps_total"] for x in last) or 1
        out.append({"fix_rounds": cap, "sites": len(last),
                    "keep_last": round(sum(x["steps_passed"] for x in last) / total, 3),
                    "keep_best": round(sum(x["steps_passed"] for x in best) / total, 3)})
    return out


def rounds(folder: Path) -> str:
    import run_eval as harness
    from lib import settings
    from lib.sandbox.sandbox import open_sandbox
    rows = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    tasks = {t["id"]: t for name in ("frontend", "backend")
             for t in json.loads((ROOT / "tasks" / f"{name}.json").read_text(encoding="utf-8"))}
    scored, skipped = {}, []
    for row in rows:
        found, _ = qa_rounds(read_log(folder / "logs" / f"{row.get('run_id', 'none')}.jsonl"))
        if not found:
            continue                                         # no QA in this config, or the run never got there
        if not (settings.PROJECTS / row["project"] / ".git").is_dir():
            skipped.append(row["project"])
            continue
        sandbox = open_sandbox("local", row["project"])
        start = sandbox.head()
        try:
            for entry in found:
                sandbox.restore(entry["sha"], f"Score QA round {entry['round']}")
                marks = harness.score(row["project"], tasks[row["task"]])
                entry.update({k: marks[k] for k in ("tests_passed", "tests_total", "steps_passed", "steps_total", "axe_serious")})
                print(f"{row['project']} round {entry['round']}: {marks['steps_passed']}/{marks['steps_total']} steps", flush=True)
        finally:
            sandbox.restore(start, "Back to the finished site")
            sandbox.stop()
        scored[row["project"]] = found
    result = {"per_site": scored, "curve": curve(list(scored.values())), "not_on_disk": skipped}
    (folder / "rounds.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    lines = ["| fix rounds allowed | sites | held-out steps passed, keep last | keep best |", "|---|---|---|---|"]
    lines += [f"| {c['fix_rounds']} | {c['sites']} | {c['keep_last']} | {c['keep_best']} |" for c in result["curve"]]
    text = "\n".join(lines) + "\n" + (f"\nNot scored, the site is no longer on disk: {', '.join(skipped)}\n" if skipped else "")
    (folder / "rounds.md").write_text(f"# Held-out score after each QA round\n\n{text}", encoding="utf-8")
    return text


# ---------------------------------------------------------------- RQ11: why runs fail
def failure_rows(rows: list[dict]) -> list[list[str]]:
    """One line per thing that went wrong: a run that did not finish, or a held-out test a finished site failed."""
    out = []
    for r in rows:
        if r["status"] != "done":
            out.append([r["project"], r["task"], r["config"], "run", f"{r['status']}: {r.get('failure', '')}"[:300]])
        out += [[r["project"], r["task"], r["config"], "held-out test", detail[:300]] for detail in r.get("failed_tests", [])]
        out += [[r["project"], r["task"], r["config"], "access rule", line[:300]]
                for line in ((r.get("backend") or {}).get("exploit") or {}).get("failed", [])]
    return out


def cohen_kappa(a: list[str], b: list[str]) -> float:
    """Agreement of two labellers beyond chance, for labels with no order. 1 is full agreement, 0 is chance."""
    n = len(a)
    seen = sum(x == y for x, y in zip(a, b)) / n
    count_a, count_b = Counter(a), Counter(b)
    chance = sum(count_a[k] * count_b[k] for k in count_a) / (n * n)
    return 1.0 if chance == 1 else round((seen - chance) / (1 - chance), 3)


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in ("checkers", "rounds", "failures", "labels"):
        print(__doc__)
        return 2
    what, folder = sys.argv[1], Path(sys.argv[2])
    sheet = folder / "failure-labels.csv"
    if what == "checkers":
        print(checkers(folder))
    elif what == "rounds":
        print(rounds(folder))
    elif what == "failures":
        found = failure_rows(json.loads((folder / "results.json").read_text(encoding="utf-8")))
        with sheet.open("w", newline="", encoding="utf-8") as out:
            writer = csv.writer(out)
            writer.writerow(["project", "task", "config", "kind", "what happened", "labeller_1", "labeller_2"])
            writer.writerows([*row, "", ""] for row in found)
        print(f"Wrote {sheet} with {len(found)} failure(s). Two people each fill one labeller column with one of:\n"
              f"{', '.join(LABELS)}\n{LABEL_HELP}\nThe run logs in {folder / 'logs'} show what happened.")
    else:
        filled = [r for r in csv.DictReader(sheet.open(encoding="utf-8")) if r["labeller_1"].strip() and r["labeller_2"].strip()]
        if not filled:
            print("Nobody has filled labeller_1 and labeller_2 yet.")
            return 1
        one, two = ([r[name].strip().lower() for r in filled] for name in ("labeller_1", "labeller_2"))
        if unknown := sorted(set(one + two) - set(LABELS)):
            print(f"Unknown label(s): {', '.join(unknown)}. Use one of: {', '.join(LABELS)}")
            return 1
        report = {"failures": len(filled), "equal": round(sum(x == y for x, y in zip(one, two)) / len(filled), 2),
                  "kappa": cohen_kappa(one, two), "labeller_1": dict(Counter(one)), "labeller_2": dict(Counter(two))}
        print(json.dumps(report, indent=2))
        (folder / "failure-labels.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
