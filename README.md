# FORGE

Describe a website in plain words; a small team of AI agents plans it, builds it, tests it in a real browser and
reviews it. Built from "Final project plan.md". The earlier
version of FORGE is on the `forge-next` branch; nothing here uses it.

## Start it (Windows)

```powershell
.\setup.ps1      # once: Python packages, the site template's packages, the studio's packages
.\start.ps1      # every time: the API, the preview server and the studio
```

Then open <http://localhost:3000>, create an account and describe a site. The first account becomes the team owner
(the only kind of account that may publish). The only setting you must have is `OPENROUTER_API_KEY` in `.env`.

Needs Python 3.11+, Node 20+, git, and Edge or Chrome (QA drives a real browser).

## How a build goes

1. **Understand** - the Router reads the request: a new site, a change, or a question.
2. **Plan** - the Planner may ask a few questions, then shows a plan (pages, look, how it will be checked). Nothing is
   built until you approve it; you may ask for one change.
3. **Build** - the Builder, the only agent that writes code, works in a tool loop. Every edit is followed by the
   checks (packages, safety scan, secrets, type-check, production build, secrets in the built files). Three failed
   checks in a row stop it. Before it may finish, the site is opened in a real browser: a crash, a console error or
   a blank page goes back to the Builder.
4. **Test** - QA runs the plan's acceptance tests in a browser on desktop and phone, runs axe for accessibility, and a
   vision model scores the look. Failures go back to the Builder, at most three rounds; the best round is kept.
5. **Review** - a fresh Reviewer reads the diff. A blocking finding gets one fix, which is tested before it ships.

"Quick build" is the Builder and the checks alone (the single-agent baseline the evaluation compares against). The
studio does not offer it now: set `QUICK_BUILD = True` in `lib/settings.py` and restart to bring it back.
A change to an existing site skips the plan and the tests.

**Photos.** With `PIXABAY_API_KEY` set, the Builder can search free stock photos on Pixabay and save up to twelve per turn
in the site's `public/images/`, in a new build or when you ask in the chat. To go back to sites without photos, set
`PHOTOS = False` in `lib/settings.py` and restart; sites that already have photos keep them.

**A website to follow.** Give the address of a public website in the "Website to follow" field, or write "like
www.example.com" in the description. FORGE opens it in its own browser, gets past cookie boxes and "choose your city"
popups, reads its design and features, and shows them on the plan card. The new site follows the structure and style, with
new words, photos, name and logo. It stops at logins, phone numbers, robot checks and age checks, follows `robots.txt`,
and then asks what you like about the site instead. It works for new sites and reads one page. The code is in
`lib/capture/`. To switch it off, set `LINKS = False` in `lib/settings.py` and restart.

**Undo.** Every finished request is a version of the site. The latest change has an "Undo this change" button, and each
older version has "Go back to this version". It is free, takes a few seconds and deletes nothing: you can go forward again the same way.

## Where things are

```
FORGE/
├─ app/                    the studio (Next.js): accounts, home, the project page with chat, preview, code, details
├─ lib/                    the server (Python)
│  ├─ orchestrator/        pipeline.py (the state machine), loop_detect.py, runlog.py
│  ├─ agents/              planner.py (Router + Planner), memory.py (the conversation), codemap.py (the map of a site's code), guide.py (what the chat knows about FORGE), builder.py, qa.py (QA + Reviewer), prompts.py
│  ├─ edits/               search/replace with fuzzy matching
│  ├─ models/              gateway.py (one client for every provider), models.json, config.py (per-run config)
│  ├─ sandbox/             where a site's code lives and runs: local folder or Docker container
│  ├─ verify/              gate.py and the safety scan
│  ├─ queue/               one build at a time, kept in the database, resumed after a restart
│  ├─ auth/                accounts.py (sign-in, sessions, lock, limits), links.py (confirm and reset links), mailer.py
│  ├─ api/                 app.py (the HTTP API), preview.py (previews on their own address), publish.py, activity.py
│  ├─ backend/             Phase 2: access matrix, SQL safety, secret scan, per-project database, access replay
│  │                       hosted.py: the team's Supabase project, written to only after a team member approves
│  ├─ db.py                users, projects, runs, every run event, every model call (SQLite)
│  └─ settings.py          every setting, with its default
├─ templates/              the golden React + Vite + Tailwind template, and the Supabase overlay
├─ cli/                    build_site.py: one prompt + one config -> one built site, no server; show_log.py: print a run log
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

and `BUILDER_CHECK_DB_URL=postgresql://postgres:builder-local@127.0.0.1:5433/postgres` in `.env`. Without it,
such sites are built with their data kept in the visitor's browser instead.

The Builder writes the database first and the pages second. The Details tab of such a site shows, in plain words,
who can see and change the data.

What is tested, and what is not: the database rules are tried for real (each rule as a visitor and as two users, and
again with faults planted on purpose). Then the running site is used in a real browser with a throwaway test database: every
place in its code that adds, reads, changes or deletes data, calls a database function, or signs people up, in or out. FORGE looks in
the database for the result, and names what no test could try. This runs for a new site and after every change to a site with data.
Emails, live updates, file uploads and sign-in with another company's account are not in the test database.

The test database needs PostgREST, the program Supabase itself uses for data. Get version 14.18 for your system from
<https://github.com/PostgREST/postgrest/releases/tag/v14.18> and put the program in `data/bin/` (or set `BUILDER_POSTGREST` to its
path). On Windows it uses files of the installed PostgreSQL. Without it, sites are still built and the result says that saving was not tested.
The preview shows a short notice until the database is put live.

**Going live.** The test databases are dropped after each test, so for visitors sign-up and saved data work only once
the site is connected to a real Supabase project. There are two ways.

*The owner's own Supabase account.* In the Details tab the owner presses "Connect Supabase", approves FORGE, reads the
SQL and presses "Put the database live". FORGE creates a free project for the site in that account. The server needs an
OAuth app: in Supabase, open the organization's OAuth Apps, add one with the callback address
`http://localhost:8000/api/supabase/callback` (on a server: `BUILDER_API_URL` plus `/api/supabase/callback`), give it
read and write for projects, database and auth, and read for organizations and secrets, and put its id and secret in
`.env` as `SUPABASE_CLIENT_ID` and `SUPABASE_CLIENT_SECRET`. New sites do not ask people to confirm their email.

*The team's shared project, for the demo.* Put the team's project in `.env` (`BUILDER_TEAM_DB_URL`,
`BUILDER_TEAM_SUPABASE_URL`, `BUILDER_TEAM_SUPABASE_KEY`; `.env.example` says where to find each). A team member then
opens the site's Details tab and presses "Put the database live". The tables and rules are tested once more and
sent only if every test passes; the preview is rebuilt connected to the project. One site at a time. This step has
been tested on a local Postgres only, not yet on a real Supabase project.

## Tests, the command line and the evaluation

```powershell
.venv\Scripts\python.exe -m pytest test -q                                 # server tests
npm test --prefix app                                                      # studio tests
.venv\Scripts\python.exe cli\build_site.py "A landing page for a bakery"          # build one site with no server
.venv\Scripts\python.exe eval\run_eval.py                                       # both configs on all 20 tasks, interleaved
.venv\Scripts\python.exe eval\run_eval.py --only bakery,todo --lighthouse       # also Lighthouse, phone and desktop
.venv\Scripts\python.exe eval\run_eval.py --only bakery --judge                 # also the look, scored by one pinned model
.venv\Scripts\python.exe eval\run_eval.py --backend                              # the 10 Phase 2 tasks (needs the check database)
.venv\Scripts\python.exe eval\judge_agreement.py sheet eval\results\<stamp>      # the sheet for two people to hand-score
```

After an evaluation, these read its folder and cost nothing (no model is called):

```powershell
.venv\Scripts\python.exe eval\analyze.py checkers eval\results\<stamp>     # what each checker found, and what got fixed
.venv\Scripts\python.exe eval\analyze.py rounds   eval\results\<stamp>     # held-out score after each QA round
.venv\Scripts\python.exe eval\analyze.py failures eval\results\<stamp>     # a sheet of failures for two people to label
```

`eval\canary.py eval\results\<stamp>` reruns only the Reviewer on finished Phase 2 sites with a planted instruction
in the data (about half a cent a site). What each number means is at the top of each script.

## Settings

Everything is in `.env.example`. The ones people ask about: `BUILDER_INVITE_CODE` (ask for a code at sign-up),
`BUILDER_BUILDS_PER_DAY` and `BUILDER_QUESTIONS_PER_DAY` (per user), `BUILDER_TEAM_EMAILS` (who may publish), `CLOUDFLARE_API_TOKEN` and
`CLOUDFLARE_ACCOUNT_ID` (publishing), `BUILDER_CHECK_DB_URL` (sites with data), `SUPABASE_CLIENT_ID` and
`SUPABASE_CLIENT_SECRET` ("Connect Supabase"), `BUILDER_TEAM_DB_URL` (the demo project), `PIXABAY_API_KEY` (photos).

**Email.** Set `SMTP_HOST`, `SMTP_USERNAME` and `SMTP_PASSWORD` to turn on email confirmation for new accounts and
"Forgot password?". Without them, new accounts work at once and passwords cannot be reset.
