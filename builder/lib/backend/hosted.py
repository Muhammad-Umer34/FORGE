"""
The team's own Supabase project (plan, Phase 2: "Team's own project (demo)"). The agents never reach it: they have
no tool, key or connection string for it. A site's migrations go there only when a team member approves them in the
studio, only after they passed every check on the site's own throwaway database, and only as fixed operations here.

The connection string gives full access to that database and bypasses Row Level Security, so it lives only in the
server's environment (BUILDER_TEAM_DB_URL), next to the model keys: never in the repo, a container, a prompt or a log.

shortcut: one site at a time, because every site writes to the same `public` schema. A second site is refused until
the team empties the project in Supabase. Upgrade to one Supabase project per site if more than one demo must be live.
shortcut: the seed is never sent: it holds made-up test users, and a live project gets its users from real sign-ups.
"""
import psycopg

from lib import settings
from lib.backend import provider

_LEDGER = """CREATE SCHEMA IF NOT EXISTS builder;
REVOKE ALL ON SCHEMA builder FROM PUBLIC;
CREATE TABLE IF NOT EXISTS builder.migrations (project_id text NOT NULL, name text NOT NULL,
  applied_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (project_id, name));"""


class HostedError(RuntimeError):
    """What went wrong, in words the studio can show."""


def setup_problem() -> str:
    return "" if settings.TEAM_DB_URL else (
        "The team's Supabase project is not set up on this server. Add BUILDER_TEAM_DB_URL to builder/.env "
        "(see .env.example) and start the server again.")


def _connect():
    try:
        return psycopg.connect(settings.TEAM_DB_URL, connect_timeout=10, prepare_threshold=None)
    except psycopg.Error as error:
        raise HostedError("The team's Supabase project cannot be reached: " + str(error).strip().splitlines()[0][:160]) from None


def status(root, project_id: str) -> dict:
    """Which of the site's migrations are live already, which are waiting, and whether another site is in the way."""
    migrations, _ = provider._project_sql(root)
    try:                                            # reads only: two cards asking at once must never collide
        with _connect() as conn:
            known = conn.execute("SELECT to_regclass('builder.migrations')").fetchone()[0]
            rows = conn.execute("SELECT project_id, name FROM builder.migrations ORDER BY name").fetchall() if known else []
    except psycopg.Error as error:
        raise HostedError("The team's Supabase project could not be read: " + str(error).strip().splitlines()[0][:160]) from None
    applied = [name for owner, name in rows if owner == project_id]
    return {"applied": applied, "pending": [name for name in migrations if name not in applied],
            "other_project": next((owner for owner, _ in rows if owner != project_id), "")}


def push(root, project_id: str) -> list[str]:
    """Apply the waiting migrations, all or none. Returns their names."""
    migrations, _ = provider._project_sql(root)
    now = status(root, project_id)
    if now["other_project"]:
        raise HostedError("The team's Supabase project already holds another site. It can hold one site at a time: "
                          "empty it in Supabase first.")
    with _connect() as conn:                        # one transaction: psycopg commits on a clean exit, else rolls back
        conn.execute("SET LOCAL statement_timeout = '60s'")
        try:
            conn.execute("SELECT pg_advisory_xact_lock(7262)")      # one push at a time, so the list is made once
            conn.execute(_LEDGER)
        except psycopg.Error as error:
            raise HostedError("Nothing was changed. The team's Supabase project refused: " + str(error).strip().splitlines()[0][:300]) from None
        for name in now["pending"]:
            try:
                conn.execute(migrations[name])
            except psycopg.Error as error:
                raise HostedError(f"Nothing was changed. {name} was refused: " + str(error).strip().splitlines()[0][:300]) from None
            conn.execute("INSERT INTO builder.migrations (project_id, name) VALUES (%s, %s)", (project_id, name))
    return now["pending"]
