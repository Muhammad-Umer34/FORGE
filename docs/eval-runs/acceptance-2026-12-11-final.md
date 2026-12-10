# Acceptance: the 12 unusual requests, every switch on (2026-12-11)

Switches: `FORGE_CHAT_AGENT`, `FORGE_PREVIEW`, `FORGE_BUILD_GATE`, `FORGE_DATABASE`, `FORGE_ASYNC_STEPS` all on;
local Postgres 16; models from `agents/models.json` (gpt-6-luna, Sonnet 5.5 as fallback). Runner:
`scripts/run_acceptance.py` (chat with a simulated owner, confirm, plan, approve, build, integration, live check).

**Result: 12/12 pass.** Each row is the request's last run, after the fixes D-471 to D-476. Raw rows are in
`scripts/runs/acceptance_20261211_034505.json`, `..._040746.json` (U02, U09, U12) and `..._041632.json` (U03).

| Run | Pass | What failed, and the fix |
|---|---|---|
| Chat and plan only, before D-471 | 9/12 | U01, U03, U04 wrongly refused (D-471: code decides refusals) |
| Full run 1 (03:05) | 9/12 | U02 I3 availability (D-474), U04 gate and duplicate parts (D-474), U08 asked the date 8 times (prompt v2.2) |
| Full run 2 (03:26) | 11/12 | U08 schema property written twice (D-475) |
| Full run 3 (03:45) | 8/12 | U02 crash (did not recur), U03 optional field and order items (D-476), U09 link to a missing page (D-476), U12 gate chose a sample row id (D-476) |
| Reruns (04:07, 04:16) | 4/4 | none |

## Budgets measured (the 12 final rows)

| Measure | Target | Measured | |
|---|---|---|---|
| Total model cost per site | ≤ $0.12 | average $0.013, highest $0.048 | met |
| Chat cost per site | ≤ $0.05 | highest $0.004 | met |
| Planning time | ≤ 30 s | median 33.5 s; 178 s and 202 s when gpt-6-luna failed and Sonnet took over (U01, U02) | missed |
| Build time | – | median 46 s | |
| Model requests per owner message | 1 to 2 | 3.7 | missed |
| Longest silence in a step | ≤ 2 s on screen | up to 38 s between graph events (the studio shows a working line meanwhile) | missed in the graph |
| Live form check | every site with forms | 8/8 saved and removed a test submission; U05, U06, U09, U10 have no forms | met |
| Locale (U11, a UK shop) | +44, £, Europe/London | +44, £, Europe/London | met |

The two expensive runs are the fallback, not the normal path: when gpt-6-luna fails a planning call, Sonnet 5.5
answers it at about ten times the price and five times the time. Planning time and requests per message are the
open budget items (KI-80, KI-81 and KI-82 in `docs/known-issues.md`).
