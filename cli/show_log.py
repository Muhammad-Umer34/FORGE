"""Print one run's log in order: `python cli/show_log.py [run id]` (the newest run when none is given)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.settings import RUNS  # noqa: E402

path = RUNS / f"{sys.argv[1]}.jsonl" if len(sys.argv) > 1 else max(RUNS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
for line in path.read_text(encoding="utf-8").splitlines():
    e = json.loads(line)
    p = e["payload"]
    if e["kind"] == "model_call":
        note = f"{p.get('input_tokens')} in / {p.get('output_tokens')} out  ${p.get('cost_usd') or 0:.4f}  {p.get('status')} {p.get('error') or ''}"
    else:
        note = json.dumps({k: v for k, v in p.items() if k not in ("totals", "config")}, ensure_ascii=False)
    print(f"{e['seq']:>3} {e['elapsed_s']:>6}s {e['role']:8} {e['kind']:11} {e['name'][:28]:28} {'' if e['ok'] is None else ('ok' if e['ok'] else 'NO'):2} {note[:230]}")
