# FORGE

FORGE turns a plain-English description of a small website into a working site. The owner chats with FORGE about
what they need, checks a plan, and FORGE builds a Next.js site with its own forms and data, shown in a live preview.

Final Year Project F26-180. The full report explains the design and the evaluation; this file only gets you running.

## How it works

1. **Clarification** (`agents/clarification/`): a chat that turns the request into a brief, asking only what it needs.
2. **Retrieval** (`agents/retrieval/`): picks matching parts from the component library (`components/`), by code.
3. **Planning** (`agents/planning/`): the model designs pages, sections, data and texts; code checks the plan; the owner approves it.
4. **Build**, in parallel: the **frontend** compiler writes the pages (the model writes only custom parts), while the
   **database** and **backend** generators create the site's tables and form routes by code.
5. **Integration** (`agents/integration/`): joins everything, checks forms against routes and tables, and tests a live submission.
6. **Preview**: the site runs from `builds/<id>/` and shows in the studio.

Every model call goes through `agents/gateway.py`. The rule throughout: **the model proposes, code verifies.**

| Folder | What is there |
|---|---|
| `agents/` | the pipeline (LangGraph) and the model gateway |
| `backend/` | FastAPI API, accounts, projects, the site data API, database migrations |
| `frontend/` | the studio (Next.js 16, React 19, Tailwind 4) |
| `site_template/` | the Next.js app every generated site starts from |
| `components/` | the component library and its catalogue, needs and data recipes (JSON) |
| `tests/` | pytest suite |
| `scripts/` | evaluation runs, sharing, helpers |
| `docs/` | decision log, work log, known issues, progress, testing notes |

## Quick start (Windows, PowerShell)

You need Python 3.13, Node.js 20+, Git, and a PostgreSQL database (a free Supabase project or a local PostgreSQL).

1. Settings: copy the example and fill in the **Required** part (database URL, two JWT secrets, one model key).

```powershell
Copy-Item .env.example .env
```

2. Python packages, in a virtual environment in the repo root:

```powershell
py -3.13 -m venv .venv
```

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

```powershell
.venv\Scripts\python.exe -m playwright install chromium
```

3. Create the tables:

```powershell
.venv\Scripts\python.exe -m alembic -c backend/migrations/alembic.ini upgrade head
```

4. Node packages for the studio and for the site template (generated sites share the template's `node_modules`):

```powershell
npm install --prefix frontend
```

```powershell
npm install --prefix site_template
```

5. Start the backend (port 8000) and, in a second terminal, the studio (port 3000):

```powershell
.venv\Scripts\python.exe -m backend.main
```

```powershell
npm run dev --prefix frontend
```

6. Open http://localhost:3000, create an account and confirm the email. Without `SMTP_HOST`, the verification link is
   printed in the backend's terminal instead of being emailed.

The four switches in `.env` (`FORGE_CHAT_AGENT`, `FORGE_PREVIEW`, `FORGE_BUILD_GATE`, `FORGE_DATABASE`) are all `on`
in the example. With any of them off you lose part of the product: the chat, the preview, custom parts, or stored form data.

## The agentic pipeline (Final project plan)

A second way to build a site, next to the catalogue pipeline above: six roles (Router, Planner, Builder, Gate, QA,
Reviewer) that write a React + Vite + Tailwind site from a prompt, in a sandbox, with every step logged. Map of the
plan to the code, and what is not built yet: [agents/agentic/README.md](agents/agentic/README.md).

```powershell
.venv\Scripts\python.exe scripts/run_agentic.py "A one-page site for a bakery with a menu and a contact form" --config eval/configs/full.json
```

```powershell
.venv\Scripts\python.exe scripts/show_run.py
```

```powershell
.venv\Scripts\python.exe eval/run.py --configs eval/configs/single-agent.json eval/configs/full.json
```

The first builds one site into `builds/agentic/`, the second prints the newest run's log step by step, the third runs
the evaluation (20 tasks x 2 configs: real model calls, real money). Once, before the first run:
`npm ci --prefix templates/react-vite-tailwind`, and either `python -m playwright install chromium` or
`FORGE_QA_BROWSER=msedge` in `.env`.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest tests -q
```

Most tests use a fake model and need no network, but the settings still need some model key in `.env` (a dummy is
fine). Tests that need a database are skipped unless `TEST_DATABASE_URL` is set; create its tables with
`-x db=test` added to the alembic command above. `FORGE_LIVE_TESTS=1` adds tests that call a real model (a few cents).

The studio is checked with:

```powershell
npm test --prefix frontend
```

```powershell
npm run lint --prefix frontend
```

```powershell
npm run build --prefix frontend
```

## Sharing with a tester

See "Sharing the studio with someone else" in [docs/README.md](docs/README.md) (a Cloudflare tunnel; the laptop must stay on).

## Docs and conventions

Start with [docs/README.md](docs/README.md). Every decision gets an id in `docs/decision-log.md`, every piece of work an
entry in `docs/worklog.md`, and open problems live in `docs/known-issues.md`. Commit messages name their decision ids,
for example `(D-344)`. More detail: [backend/README.md](backend/README.md), [frontend/README.md](frontend/README.md),
[components/README.md](components/README.md).
