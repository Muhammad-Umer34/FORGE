# Work log

## 2026-12-25: standalone builder, studio, pauses, previews, Phase 2 checks

- Moved the pipeline out of the older code into `builder/`, in the plan's folder layout. Wrote what it used to
  borrow: model gateway, settings, process helpers, database, sign-in, build queue.
- Replaced LangGraph with a small state machine whose state is saved after every step (B-003).
- API: runs pause for questions and plan approval, survive a restart, stream live events, and are cancelled, zipped,
  published. One build at a time, queued in the database. Daily build limit and rate limits per user.
- New studio in `builder/app`: sign-in, home, project page with live steps, question card, plan card, preview, code,
  cost per role.
- Previews on their own address (B-007).
- Phase 2: Planner writes the data model and the access matrix; Gate row "database"; QA access replay; provider for
  one Postgres database per project (B-009, B-010).
- Evaluation: arms interleaved, Lighthouse on the production build, hand-score sheet and agreement report.

Checked for real (OpenRouter, builder openai/gpt-6-luna, judge and reviewer anthropic/claude-haiku-5.5):

| build | through | result | time | cost | requests |
|---|---|---|---|---|---|
| bakery landing page, full, with questions | API | done, 15/15 test steps, look 4/5, 0 serious axe | 254 s | $0.0169 | 39 |
| to-do app, full, with questions | studio in the browser | done, 24/24 test steps, look 4/5, 0 serious axe | 103 s | $0.0061 | 14 |
| "make the Add task button dark green" | studio | done (change request) | 43 s | | |
| private notes app with sign-in (Phase 2, check database on) | API | done; database checks failed once, then passed; access rules held; 38/50 test steps (the sign-up tests need a real Supabase behind the app, B-009), look 4/5 | 456 s | $0.0330 | |

Tests: 173 server tests pass (with the check database on), 21 studio tests pass.

Not done: the AWS server (postponed), a real publish (no token), the Supabase/Neon spike, hand scores by two people,
hidden exploit tests written by someone else, a re-run of the 20-task evaluation on this standalone code.

## 2026-12-26: tried everything that was only written

| what | result |
|---|---|
| `cli/run.py`, one site, single agent | done, 100 s, $0.0055 |
| Docker sandbox (`builder-site` image built, one site built and checked in a container) | done, 59 s, $0.0031 |
| `eval/run.py --only bakery,todo --lighthouse`, both configs interleaved | 4 of 4 built, all held-out tests pass; Lighthouse phone and desktop: performance 100, accessibility 95 to 100 |
| `eval/agreement.py sheet` | sheet written with the judge's scores |
| studio: quick build, question, rename, Code tab, delete, phone size, sign-in kept after restart | work |

Fixed from these: a question on a quick-built site was treated as a change (the Router is now on once a site
exists); answers now read the page code and come as plain text; the search step showed an empty term; a build that
ran out of steps now says so instead of "The site was built."

## Earlier entries


## 2026-12-25 — the Final project plan: the agentic pipeline (D-477 to D-484)

Branch `feat/final-plan`. Built the plan's six-role pipeline as `agents/agentic/` on LangGraph and the existing gateway
(D-477): golden Vite template and sandboxes (D-478), the program Gate, edit engine and loop detection (D-479), QA with
Playwright, axe and a vision judge plus a fresh-context Reviewer (D-480), the full run log in JSONL and in the new
`run_events` table, with per-run configs that pin models (D-481), the API route with a build queue (D-482), the
evaluation harness with 20 + 10 tasks and held-out tests (D-483), and the Phase 2 program checks, the static ones
inside the Gate (D-484). Server files in `infra/`, `NOTICE`, and a CI workflow.

Not done, and why: no full evaluation run yet (at first the OpenRouter key had expired and Google AI Studio timed
out often); Docker Desktop did not come up on the development machine, so `DockerSandbox`, the template's
Dockerfile, `infra/` and the database tests (the new migration 0015 included) have not been run; no per-project
database for Phase 2; no studio page, publish step, or pauses over the API for this flow. Details and the plan-to-code
map: `agents/agentic/README.md`.


First real builds (2026-12-25, OpenRouter key renewed): the bakery site built end to end in 112 s for $0.009, and
showed the review-fix problem fixed in D-485. Small evaluation, 3 tasks (bakery, todo, academy-ur), held-out tests:
full 3/3 built, all tests pass, 0 serious axe findings, $0.0058 and 70 s per task; single-agent 3/3 built, all tests
pass, 0.33 serious axe findings per task, $0.0032 and 42 s per task. Three tasks is too few to compare the two;
the results are in `eval/results/`. The full 20-task run and Lighthouse are still to do.

Full frontend evaluation (2026-12-25, `eval/results/20261225-151140/`, 20 tasks, held-out tests, one pinned model per
role, one build per task and config):

| config | built | all tests pass | test pass rate | serious axe findings per task | cost per task | seconds per task |
|---|---|---|---|---|---|---|
| single-agent | 20/20 | 16/20 | 0.85 | 1.05 | $0.0036 | 46 |
| full | 20/20 | 20/20 | 1.00 | 0.10 | $0.0112 | 155 |

The four single-agent misses (tip, blog, gallery, quiz) are exact-wording or link-name misses against the held-out
tests. One build per cell, so no variance estimate; Lighthouse and the 10 backend tasks were not run.
