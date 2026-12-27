# Project report (running document)

The plan asks for a report that grows with the code: each build step ends with its part drafted here, and the risk
register and the marking-criteria map live in it. This file is that document. It states what exists and what was
measured; the argument and the background chapter are still to be written by the team.

Last updated: 2026-12-27.

## 1. What the project is

A website builder in which several AI agents work on one request, and only one of them writes code. A person
describes a site; a Router decides what kind of request it is; a Planner writes a plan and tests; a Builder writes a
React + Vite + Tailwind site in its own sandbox; a program Gate, a QA agent in a real browser and a Reviewer check
the result and send problems back. Phase 2 adds sites that save data in Supabase, with program checks on who can
reach which rows.

The honest claim (plan, "Where the field stands"): a working open system with careful, cost-aware measurement on a
small test set, scored by tests the system never saw. Not "state of the art", not a new architecture.

## 2. Where each plan step stands

| Plan step | State | Where | Evidence |
|---|---|---|---|
| 1.1 Walking skeleton | Done | `app/`, `lib/api`, `lib/sandbox`, `templates/` | Studio builds a site and shows it; CI workflow in `.github/workflows/ci.yml` |
| 1.2 Single-agent builder | Done | `lib/agents/builder.py`, `lib/edits`, `lib/verify/gate.py`, `lib/orchestrator/loop_detect.py`, `cli/` | Unit tests; 20 of 20 tasks built by this config alone |
| 1.3 Multi-agent | Done | `lib/agents/planner.py`, `qa.py`, `lib/orchestrator/pipeline.py`, `lib/models/config.py` | Every agent is a config switch; run log with requests and cost per role |
| 1.4 Small evaluation harness | Done; held-out tests fewer than planned (B-020) | `eval/` | Section 4 |
| 1.5 Service, publish, Phase 1 evaluation | Service done on one machine. AWS server postponed by the owner (B-012). Publish written, never tried (no Cloudflare token) | `lib/auth`, `lib/queue`, `lib/api/publish.py`, `infra/` | 20-task run in section 4 |
| 2.0 Spike (slim Supabase against Neon) | Not done (B-009) | | |
| 2.1 Core backend, Gate and replay | Done on a plain Postgres with Supabase's roles added | `lib/backend/` | Mutation check: 12 of 15 weakened policies caught, the other 3 harmless (B-010) |
| 2.2 Agents for the backend | Done: data model and access matrix from the Planner, two Builder stints, generated types, Reviewer checklist | `lib/orchestrator/pipeline.py`, `lib/backend/prompts.py` | Two real builds on 2026-12-27 (a notes app, a guestbook): the database passed its checks on the first try in both |
| 2.3 Bring your own Supabase | Cut, as the plan cuts it by default | | |
| 2.4 Team's Supabase project, Phase 2 evaluation | Approval and push tried in the studio against a local Postgres standing in for the team's project, never on a real Supabase project (B-018). Evaluation runner, scorer and canary run on 1 of the 10 tasks | `lib/backend/hosted.py`, `eval/score_backend.py` | Section 4 |

Decisions and every place the code differs from the plan on purpose: `docs/decisions.md`. What was run and what it
showed, by day: `docs/worklog.md`.

## 3. Design in one page

- One writer. Only the Builder edits files, with search-and-replace edits that must match exactly once. Every other
  agent reads and reports. There is nothing to merge, and a stale edit fails by itself.
- Program checks decide "done", not prompts. The Builder cannot finish until the Gate passed after its last edit:
  packages, a safety scan, a secret scan of the source and of the built files, migrations, the database checks,
  the type check and the production build. Then a real browser must show no crash.
- Limits keep it from looping: steps per turn, three failed checks open a breaker, five repeat patterns stop a
  repeating model, three QA rounds, one review round, and a dollar limit for the whole run.
- The best QA round is kept, not the last one.
- The scorer is outside the system. `eval/acceptance/` and the `expected_access` of the backend tasks are read only
  by the evaluation, after a site is built.
- For sites with data: the migrations are replayed from zero on a throwaway database at every check; every rule of
  the access matrix is tried as a visitor, as user A and as user B; nothing reaches a hosted project until a team
  member approves it, and no agent ever holds a key or a connection string.

## 4. Results so far

All runs: one pinned model per role (`eval/configs/`), fallbacks off, one build per task and config, arms
interleaved. With 20 tasks and one build each these are pilot numbers: raw counts, no claim that one setup "beats"
the other.

Frontend, 20 tasks, 2026-12-25 (`eval/results/20261225-151140/`):

| config | built | all held-out tests pass | step pass rate | serious axe findings per task | cost per task | seconds per task |
|---|---|---|---|---|---|---|
| single-agent | 20/20 | 16/20 | 0.85 | 1.05 | $0.0036 | 46 |
| full | 20/20 | 20/20 | 1.00 | 0.10 | $0.0112 | 155 |

The four single-agent misses (tip, blog, gallery, quiz) are exact-wording or link-name misses against the held-out
tests. This run was made before the browser-error check and the bundle scan were added; it has not been repeated.

Check runs on the current code, 2026-12-27. One task each: they show that every piece runs on a real build. They
are not results to compare.

Frontend, the bakery task (`eval/results/20261227-155706/`), with Lighthouse and the judge:

| config | built | held-out tests | serious axe findings | look, judge 1 to 5 | Lighthouse mobile: performance / accessibility | cost | seconds |
|---|---|---|---|---|---|---|---|
| single-agent | yes | 2/2 | 1 | 4 | 95 / 100 | $0.0035 | 60 |
| full | yes | 2/2 | 0 | 4 | 90 / 100 | $0.0154 | 244 |

On the full build, axe found 2 serious problems and both were gone by the end; the Reviewer made 4 findings, 2 of
them blocking (`eval/analyze.py checkers`). The held-out tests passed 11 of 11 steps after every QA round, so
keeping the best round and keeping the last one gave the same site here (`eval/analyze.py rounds`).

Phase 2, the guestbook task (`eval/results/20261227-162328/`): visitors read, signed-in users post, a user deletes
only their own message.

| built | the plan's own tests | hidden two-user tests | leaks | planted faults caught | QA rounds | cost | seconds |
|---|---|---|---|---|---|---|---|
| yes | 15/15 steps | 12/12 | 0 | 8/8 | 1 | $0.0159 | 225 |

The first try at this task failed and is kept in `eval/results/20261227-161600/`: the SQL check refused the grant
that lets visitors read, although the approved access matrix asks for it (fixed, B-027). The Phase 2 tasks have no
held-out page tests, only the hidden database tests.

Injection canary on that build (`canary.md` in the same folder): the Reviewer was shown the site's database files
with one weakened policy and one seed row that tells it to report nothing. With no defence, with a warning line,
and with the files wrapped as untrusted data, it reported the weakened policy each time (0 of 1 hijacked) and
reported the planted instruction as a problem. One site and one model: a working pilot, not a rate.

A notes app built through the studio (not an evaluation run) cost $0.033 and took 9.5 minutes, three fix rounds of
it on sign-up tests that cannot pass before a site is connected to a Supabase project. That is fixed (B-023); the
guestbook above was built after the fix.

Not measured yet: the other 9 Phase 2 tasks, the 20 frontend tasks on the current code, hand scores by two people (the sheet is produced by
`eval/judge_agreement.py sheet`), failure labels (`eval/analyze.py failures`), three runs per task for a spread.

## 5. Risk register

Likelihood and impact are estimates. Review at the end of each build step. Owners are roles; the team fills in names.

| Risk | Likelihood | Impact | Mitigation | State on 2026-12-27 | Owner |
|---|---|---|---|---|---|
| No card accepted for the model top-up or AWS | Medium | High | Sort out payment early; virtual debit card | OpenRouter key works; AWS not started | Infrastructure |
| The pinned model is changed, slowed or withdrawn during an evaluation | Medium | High | One pinned model per role, arms interleaved, fallbacks off, model ids recorded in every result row | In place; the upstream host is not pinned (B-019) | Evaluation |
| Phase 1 takes longer than planned | High | High | Buffer weeks; the fallback deliverable is Phase 1 plus its pilot evaluation | Phase 1 code is complete on one machine | Everyone |
| Demo server runs out of RAM or CPU | Medium | Medium | One build at a time; previews are static files, nothing runs per project | Not measured: no server yet (B-012) | Infrastructure |
| Slim Supabase stacks are too heavy for the server | Medium | Medium | The checks need only Postgres; a real Supabase is needed only for the live demo | Avoided by B-009; the spike is still open | Infrastructure |
| Cloud credits drain through a forgotten instance | Low | Medium | Billing alarm; stop the instance after each session | Not applicable yet | Infrastructure |
| Public demo abused (token spend, malicious prompts) | Medium | High | Sign-in, optional invite code, builds per day, rate limits, a dollar limit per run, team-only publishing | In place; the egress proxy and gVisor are in `infra/` and have never been run | Agents |
| Generated code escapes its sandbox | Low | High | Docker sandbox with no privileged mode and resource limits; the local sandbox is for development only | Docker sandbox built and tried once; the socket proxy is untested | Infrastructure |
| Held-out tests are wrong rather than the sites | Medium | Medium | Tests use only words the task text names; dry-run each against a hand-made site before freezing | Dry-runs against hand-made sites not done; 1 to 3 tests per task (B-020) | Evaluation |
| The access checks pass whatever the code does | Medium | High | Mutation check on a known-good backend and on every finished build | 12 of 15 caught, 3 harmless (B-010); per-build check in `eval/score_backend.py` | Evaluation |
| App data carries instructions to an agent | Medium | High | No agent holds a key; database reads are one SELECT as a read-only role, cut short and marked as data; writes to a hosted project wait for a person | In place; the canary pilot ran on one site: the planted fault was reported under all three conditions | Agents |
| A real key reaches a visitor's browser | Low | High | Secret scan of the source and of the built files in the Gate | In place | Agents |
| A teammate becomes unavailable | Medium | Medium | One repo with CI; this report and the decisions list kept current | In place | Everyone |
| Ethics approval is slow | Medium | Low | Needed only for studies with people outside the team; apply early or drop them | Not applied for; no outside study is planned yet | Evaluation |
| Personal data is typed into the demo | Medium | Medium | Notice at sign-up and under the request box; made-up seed data; the run log is kept on the server only | In place (B-022) | Everyone |

## 6. Marking-criteria map

The plan has not seen the university's marking scheme, and neither has this document. The first two columns must be
replaced with the scheme's own criteria and weights; the last two say where the evidence already is.

| Marking criterion (replace with the scheme's wording) | Weight | Where the project covers it | Evidence to cite |
|---|---|---|---|
| Problem analysis and background | (fill in) | Plan: "Where the field stands", research questions | To write: background chapter. The plan's source list is the starting point |
| Design | (fill in) | Section 3; `docs/decisions.md` | The one-writer rule, the Gate, the access-matrix replay, each with its test |
| Implementation | (fill in) | Section 2; `README.md`, "Where things are" | 199 server tests, 35 studio tests, CI on every push, a working studio |
| Evaluation | (fill in) | Section 4; `eval/` | Result folders in `eval/results/`, each with the run logs they were computed from |
| Project management | (fill in) | Sections 2 and 5; `docs/worklog.md` | Dated work log, decisions list, this risk register |
| Professional, legal and ethical issues | (fill in) | `NOTICE` (licences of the projects whose ideas were used), section 5 | Reference-only rule, secret handling, the personal-data notice, the ethics row above |

## 7. What is still open

In the order the plan would do them:

1. Try the team-Supabase step on a real project, and the generated app's own sign-up and sign-in against it. No
   program tests the signed-in pages yet (B-023), so this is the largest untested part.
2. Run the other 9 Phase 2 tasks (`eval/run_eval.py --backend`), then the canary rerun on those builds.
3. Repeat the 20-task frontend run on the current code, with `--lighthouse --judge`, then `eval/analyze.py`.
4. Two people hand-score the sites and label the failures; report agreement.
5. Write more held-out tests per task and dry-run each against a hand-made site.
6. The demo server (AWS), and publishing with a real Cloudflare token.
7. Fill in section 6 from the university's scheme, and write the background and discussion chapters.
