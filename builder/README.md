# Forge builder

Describe a website in plain words; a small team of AI agents plans it, builds it, tests it in a real browser and
reviews it. Built from "Final project plan.md". It is a standalone project: nothing here imports from, or depends on,
the older code elsewhere in this repository.

## Start it (Windows)

```powershell
cd builder
.\setup.ps1      # once: Python packages, the site template's packages, the studio's packages
.\start.ps1      # every time: the API, the preview server and the studio
```

Then open <http://localhost:3000>, create an account and describe a site. The first account becomes the team owner
(the only kind of account that may publish). The only setting you must have is `OPENROUTER_API_KEY` in `builder/.env`.

Needs Python 3.11+, Node 20+, git, and Edge or Chrome (QA drives a real browser).

## How a build goes

1. **Understand** - the Router reads the request: a new site, a change, or a question.
2. **Plan** - the Planner may ask a few questions, then shows a plan (pages, look, how it will be checked). Nothing is
   built until you approve it; you may ask for one change.
3. **Build** - the Builder, the only agent that writes code, works in a tool loop. Every edit is followed by the
   checks (packages, safety scan, secrets, type-check, production build). Three failed checks in a row stop it.
4. **Test** - QA runs the plan's acceptance tests in a browser on desktop and phone, runs axe for accessibility, and a
   vision model scores the look. Failures go back to the Builder, at most three rounds; the best round is kept.
5. **Review** - a fresh Reviewer reads the diff. A blocking finding gets one fix, which is tested before it ships.

"Quick build" is the Builder and the checks alone (the single-agent baseline the evaluation compares against).
A change to an existing site skips the plan and the tests.

## Where things are

```
builder/
├─ app/                    the studio (Next.js): sign-in, home, the project page with chat, preview, code, details
├─ lib/                    the server (Python)
│  ├─ orchestrator/        run.py (the state machine), loop_detect.py, runlog.py
│  ├─ agents/              planner.py (Router + Planner), builder.py, qa.py (QA + Reviewer), prompts.py
│  ├─ edits/               search/replace with fuzzy matching
│  ├─ models/              gateway.py (one client for every provider), models.json, config.py (per-run config)
│  ├─ sandbox/             where a site's code lives and runs: local folder or Docker container
│  ├─ verify/              gate.py and the safety scan
│  ├─ queue/               one build at a time, kept in the database, resumed after a restart
│  ├─ auth/                sign-in, sessions, daily build limit, rate limits
│  ├─ api/                 app.py (the HTTP API), preview.py (previews on their own address), publish.py, activity.py
│  ├─ backend/             Phase 2: access matrix, SQL safety, secret scan, per-project database, access replay
│  ├─ db.py                users, projects, runs, every run event, every model call (SQLite)
│  └─ settings.py          every setting, with its default
├─ templates/              the golden React + Vite + Tailwind template, and the Supabase overlay
├─ cli/                    run.py: one prompt + one config -> one built site, no server; show.py: print a run log
├─ eval/                   tasks, held-out tests, configs, the scorer, results (the agents never read this folder)
├─ test/                   unit tests
├─ infra/                  docker-compose and Dockerfiles for a server (not yet run anywhere)
├─ docs/                   decisions, work log, pipeline notes, server notes
└─ data/                   made at run time, not in git: the database, every project (a git repo each), run logs
```

## Sites with data (Phase 2)

When a request needs saved data and sign-in, the Planner also writes a data model and an access matrix (who may see
and change what), the Builder writes SQL migrations with Row Level Security, and the checks run them on a real
Postgres: Row Level Security on, grants, unsafe views, then every rule of the matrix tried as a visitor and as two
users. This needs a Postgres the builder may create databases in:

```powershell
docker run -d --name builder-pg -e POSTGRES_PASSWORD=builder-local -p 127.0.0.1:5433:5432 postgres:16
```

and `BUILDER_CHECK_DB_URL=postgresql://postgres:builder-local@127.0.0.1:5433/postgres` in `builder/.env`. Without it,
such sites are built with their data kept in the visitor's browser instead.

Limit: the check database has no Supabase API in front of it, so a generated app's own sign-in only works once its
`.env` points at a real Supabase project (see docs/decisions.md, B-009).

## Tests, the command line and the evaluation

```powershell
.venv\Scripts\python.exe -m pytest test -q                                 # server tests
npm test --prefix app                                                      # studio tests
.venv\Scripts\python.exe cli\run.py "A landing page for a bakery"          # build one site with no server
.venv\Scripts\python.exe eval\run.py                                       # both configs on all 20 tasks, interleaved
.venv\Scripts\python.exe eval\run.py --only bakery,todo --lighthouse       # also Lighthouse, phone and desktop
.venv\Scripts\python.exe eval\agreement.py sheet eval\results\<stamp>      # the sheet for two people to hand-score
```

## Settings

Everything is in `.env.example`. The ones people ask about: `BUILDER_INVITE_CODE` (ask for a code at sign-up),
`BUILDER_BUILDS_PER_DAY` (per user), `BUILDER_TEAM_EMAILS` (who may publish), `CLOUDFLARE_API_TOKEN` and
`CLOUDFLARE_ACCOUNT_ID` (publishing).
