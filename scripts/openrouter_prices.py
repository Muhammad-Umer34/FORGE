# D:\FYP\FORGE-1\scripts\openrouter_prices.py
"""
Compare the gateway's price table with OpenRouter's current prices (D-272). OpenRouter's models list is public, so no
key is needed. The gateway stores OpenRouter's real charge for each call; this table is only its fallback and the
spending cap's estimate, so it should stay close.

    python scripts/openrouter_prices.py
"""
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agents.gateway import CACHE_READ_SHARE, CACHE_WRITE_SHARE, OPENROUTER_TASKS, PRICES  # noqa: E402

MODELS_URL = "https://openrouter.ai/api/v1/models"


def per_million(value) -> float | None:
    return None if value in (None, "") else round(float(value) * 1_000_000, 4)


def main() -> int:
    with urllib.request.urlopen(MODELS_URL, timeout=30) as reply:
        listed = {m["id"]: m.get("pricing", {}) for m in json.load(reply)["data"]}
    used = {m for task in OPENROUTER_TASKS.values() for m in task[:2]}
    ours = sorted(m for m in PRICES if "/" in m)
    changed = 0
    print(f"{'model':32} {'input':>8} {'output':>8} {'cache rd':>9} {'cache wr':>9}  status")
    for model in ours:
        price_in, price_out = PRICES[model]
        mine = (price_in, price_out, round(price_in * CACHE_READ_SHARE.get(model, 1.0), 4),
                round(price_in * CACHE_WRITE_SHARE, 4))
        p = listed.get(model)
        if p is None:
            print(f"{model:32} {'':>37}  NOT LISTED on OpenRouter any more")
            changed += 1
            continue
        theirs = (per_million(p.get("prompt")), per_million(p.get("completion")),
                  per_million(p.get("input_cache_read")), per_million(p.get("input_cache_write")))
        same = all(t is None or abs(t - m) < 1e-6 for t, m in zip(theirs, mine))
        changed += not same
        note = "ok" if same else f"CHANGED, ours {mine}"
        print(f"{model:32} {theirs[0]!s:>8} {theirs[1]!s:>8} {theirs[2]!s:>9} {theirs[3]!s:>9}  {note}"
              + ("" if model in used else "  (not used by default)"))
    print(f"\n{changed} model(s) to update in agents/models.json (prices, cache_read_share)." if changed
          else "\nThe price table matches OpenRouter.")
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
