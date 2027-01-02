"""
The builder's own database: users, sessions, projects, runs, every run event and every model call. SQLite, in one
file under data/ (the plan: SQLite for development). Each call opens its own connection, so any thread may use it.

shortcut: SQLite only. The plan's demo server uses Postgres; when that server exists, swap `connect` for a Postgres
          connection (the SQL here is plain enough to run on both, apart from `INSERT OR IGNORE`).
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from lib import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL, password_hash TEXT NOT NULL,
    is_team INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, confirmed INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS email_links (
    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, purpose TEXT NOT NULL,
    expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, name TEXT NOT NULL,
    built INTEGER NOT NULL DEFAULT 0, published_url TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, user_id TEXT NOT NULL,
    message TEXT NOT NULL, status TEXT NOT NULL, waiting TEXT NOT NULL DEFAULT '', cancel INTEGER NOT NULL DEFAULT 0,
    config TEXT NOT NULL, state TEXT NOT NULL DEFAULT '{}', summary TEXT NOT NULL DEFAULT '',
    failure TEXT NOT NULL DEFAULT '', requests INTEGER NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0, seconds REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
    queued_at TEXT NOT NULL, finished_at TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS runs_by_status ON runs(status, queued_at);
CREATE TABLE IF NOT EXISTS events (
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE, seq INTEGER NOT NULL, role TEXT NOT NULL,
    kind TEXT NOT NULL, name TEXT NOT NULL, ok INTEGER, at TEXT NOT NULL, elapsed_s REAL NOT NULL,
    payload TEXT NOT NULL, PRIMARY KEY (run_id, seq));
CREATE TABLE IF NOT EXISTS model_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, user_id TEXT NOT NULL, role TEXT NOT NULL,
    provider TEXT, model TEXT, model_used TEXT, attempt INTEGER, is_fallback INTEGER, input_tokens INTEGER,
    output_tokens INTEGER, cached_tokens INTEGER, reasoning_tokens INTEGER, cost_usd REAL, cost_source TEXT,
    status TEXT, error TEXT, latency_ms INTEGER, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS model_calls_by_run ON model_calls(run_id);
CREATE TABLE IF NOT EXISTS supabase_links (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, access TEXT NOT NULL, refresh TEXT NOT NULL,
    expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS supabase_sites (
    project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE, ref TEXT NOT NULL,
    key TEXT NOT NULL DEFAULT '', configured INTEGER NOT NULL DEFAULT 0,
    covered TEXT NOT NULL DEFAULT '[]', admin INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS photo_searches (query TEXT PRIMARY KEY, answer TEXT NOT NULL, at TEXT NOT NULL);
"""
_ready: set[str] = set()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    path = str(settings.DB_PATH)
    settings.DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if path not in _ready:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        # A database from before email confirmation: its accounts keep working, so they count as confirmed.
        if "confirmed" not in {c["name"] for c in conn.execute("PRAGMA table_info(users)")}:
            conn.execute("ALTER TABLE users ADD COLUMN confirmed INTEGER NOT NULL DEFAULT 1")
        known = {c["name"] for c in conn.execute("PRAGMA table_info(supabase_sites)")}
        for name, kind in (("covered", "TEXT NOT NULL DEFAULT '[]'"), ("admin", "INTEGER NOT NULL DEFAULT 0")):
            if name not in known:
                conn.execute(f"ALTER TABLE supabase_sites ADD COLUMN {name} {kind}")
        _ready.add(path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def rows(sql: str, *params) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def one(sql: str, *params) -> dict | None:
    found = rows(sql, *params)
    return found[0] if found else None


def run(sql: str, *params) -> int:
    """Run one statement; returns how many rows it changed."""
    with connect() as conn:
        return conn.execute(sql, params).rowcount


def event_sink(run_id: str, user_id: str):
    """The run log's writer: every event goes to `events`, and every model call also to `model_calls`."""
    def write(event: dict) -> None:
        p = event["payload"]
        with connect() as conn:
            conn.execute("INSERT OR IGNORE INTO events VALUES (?,?,?,?,?,?,?,?,?)",
                         (run_id, event["seq"], event["role"], event["kind"], event["name"],
                          None if event["ok"] is None else int(event["ok"]), event["at"], event["elapsed_s"],
                          json.dumps(p, ensure_ascii=False, default=str)))
            if event["kind"] == "model_call":
                conn.execute("INSERT INTO model_calls (run_id, user_id, role, provider, model, model_used, attempt, "
                             "is_fallback, input_tokens, output_tokens, cached_tokens, reasoning_tokens, cost_usd, "
                             "cost_source, status, error, latency_ms, at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (run_id, user_id, event["role"], p.get("provider"), p.get("model"), p.get("model_used"),
                              p.get("attempt"), int(bool(p.get("is_fallback"))), p.get("input_tokens"),
                              p.get("output_tokens"), p.get("cached_tokens"), p.get("reasoning_tokens"),
                              p.get("cost_usd"), p.get("cost_source"), p.get("status"), p.get("error"),
                              p.get("latency_ms"), event["at"]))
    return write


def events_of(run_id: str, after: int = 0) -> list[dict]:
    found = rows("SELECT * FROM events WHERE run_id = ? AND seq > ? ORDER BY seq", run_id, after)
    for e in found:
        e["payload"] = json.loads(e["payload"])
        e["ok"] = None if e["ok"] is None else bool(e["ok"])
    return found
