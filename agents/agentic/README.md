# agents/agentic: the Final project plan's pipeline

Six roles build a React + Vite + Tailwind site from a prompt. Only the Builder writes code; the Gate is a program.

```
route -> questions -> (answers) -> plan -> (approve) -> build -> check_qa <-> fix -> keep_best -> check_review -> finish
```

## Plan to code

| Plan | Where |
|---|---|
| Router, Planner (questions, sitemap, design tokens, acceptance tests) | `planner.py`, `prompts.py` |
| Builder: the only code writer, tools, plan-first, cannot finish before the Gate passes | `builder.py` |
| Edit engine: search/replace with fallbacks | `edits.py` |
| Gate: packages, safety scan, secrets, migrations, type check, build | `gate.py`, `safety_scan.mjs` |
| Loop detection and circuit breaker | `loopguard.py` |
| QA: acceptance tests in a browser, axe, console errors, vision judge; best round kept | `qa.py` |
| Reviewer with a fresh context | `qa.py` (`review`) |
| Sandbox per project (local or Docker), git commit per step, rollback | `sandbox.py` |
| Golden template | `templates/react-vite-tailwind/` |
| The graph, pauses, keep-best, restore | `run.py` |
| Run config: roles on/off, pinned models, limits | `config.py`, `eval/configs/` |
| Run log: every step, tool, model call, tokens, cost | `runlog.py`, table `run_events`, `scripts/show_run.py` |
| Headless runner | `scripts/run_agentic.py` |
| API: start, follow, download; queue; limits | `backend/routes/agentic.py` |
| Evaluation: tasks, held-out tests, scoring | `eval/` |
| Phase 2 checks: access matrix, SQL safety, secret scan, DB checks, access replay, mutants | `backend/` (this folder) |
| Supabase files for a site with a backend | `templates/react-vite-tailwind-supabase/` |
| Server: Traefik, socket proxy, egress proxy, database | `infra/` |

## Not built or not verified (2026-12-25)

- **Evaluation: frontend only, one build per cell.** `eval/run.py` ran the 20 frontend tasks with both configs (`docs/worklog.md`, `eval/results/`); repeats, the backend tasks and Lighthouse have not been run.
- **Docker path unverified**: `DockerSandbox`, the template's `Dockerfile` and everything in `infra/` were written
  without a running Docker daemon. The AWS server is not set up.
- **Migration 0015 and the database tests** were not run (no database on the development machine that day).
- **Phase 2 live checks are not wired in**: `db_checks.py`, `authz_replay.py` and `mutations.py` need a per-project
  database, and provisioning one (slim Supabase stack or Neon) is not built. The Planner does not write the data
  model or access matrix yet. Destructive SQL always fails the Gate; there is no "owner types yes" step.
- **API**: no pauses for questions or plan approval, polling instead of streaming, run states in memory.
- **Not started**: a studio page for this flow, static publish, the preview domain behind Traefik, Lighthouse in CI.
- Tests use fakes for the model and the browser. The Gate test and the eval-file test are real.
