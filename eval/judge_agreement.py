"""
Hand scores against the vision judge (plan: "have team members label the small test set by hand").

    python eval/judge_agreement.py sheet eval/results/<stamp>          writes scoring-sheet.csv: one row per built site
    python eval/judge_agreement.py report eval/results/<stamp>         after two people filled rater_1 and rater_2 (0 to 5)

The report gives, for each pair (rater 1 / rater 2, each rater / judge): how often the scores are equal, how often
within one point, and Cohen's kappa with linear weights. The judge's score is read from each run's log.
"""
import csv
import json
import sys
from pathlib import Path


def judge_score(log: Path) -> int | None:
    """The look score of the last QA round in a run log, or None (no QA, or the judge was off)."""
    score = None
    if log.is_file():
        for line in log.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            if event["kind"] == "qa_round":
                score = (event["payload"].get("report") or {}).get("judge_score", score)
    return score


def weighted_kappa(a: list[int], b: list[int], top: int = 5) -> float:
    """Cohen's kappa with linear weights for two lists of scores 0..top. 1 is full agreement, 0 is chance."""
    n, size = len(a), top + 1
    weight = lambda i, j: abs(i - j) / top
    seen = sum(weight(x, y) for x, y in zip(a, b)) / n
    share_a = [a.count(k) / n for k in range(size)]
    share_b = [b.count(k) / n for k in range(size)]
    chance = sum(weight(i, j) * share_a[i] * share_b[j] for i in range(size) for j in range(size))
    return 1.0 if chance == 0 else round(1 - seen / chance, 3)


def compare(a: list[int], b: list[int]) -> dict:
    n = len(a)
    return {"sites": n, "equal": round(sum(x == y for x, y in zip(a, b)) / n, 2),
            "within_one": round(sum(abs(x - y) <= 1 for x, y in zip(a, b)) / n, 2), "kappa": weighted_kappa(a, b)}


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in ("sheet", "report"):
        print(__doc__)
        return 2
    folder = Path(sys.argv[2])
    sheet = folder / "scoring-sheet.csv"
    if sys.argv[1] == "sheet":
        rows = json.loads((folder / "results.json").read_text(encoding="utf-8"))
        with sheet.open("w", newline="", encoding="utf-8") as out:
            writer = csv.writer(out)
            writer.writerow(["project", "task", "config", "judge", "rater_1", "rater_2"])
            for row in rows:
                score = row.get("judge_score")             # the pinned external judge (eval/run_eval.py --judge), if it ran
                if score is None:                          # else the system's own judge, from the run log
                    score = judge_score(folder / "logs" / f"{row.get('run_id', 'none')}.jsonl")
                writer.writerow([row["project"], row["task"], row["config"], "" if score is None else score, "", ""])
        print(f"Wrote {sheet}. Two people each fill one rater column with 0 to 5 for how the site looks.")
        return 0
    rows = [r for r in csv.DictReader(sheet.open(encoding="utf-8")) if r["rater_1"].strip() and r["rater_2"].strip()]
    if not rows:
        print("Nobody has filled rater_1 and rater_2 yet.")
        return 1
    one, two = [int(r["rater_1"]) for r in rows], [int(r["rater_2"]) for r in rows]
    report = {"rater_1 vs rater_2": compare(one, two)}
    judged = [r for r in rows if r["judge"].strip()]
    for name in ("rater_1", "rater_2"):
        if judged:
            report[f"{name} vs judge"] = compare([int(r[name]) for r in judged], [int(r["judge"]) for r in judged])
    print(json.dumps(report, indent=2))
    (folder / "agreement.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
