"""
The database behind the preview of a site that is not live yet (plans/data-plan.md, part B). One lasting database per site, on the
check server, so the owner can order, sign up and change the menu before there is a Supabase project.

    update   after a good build: add the migrations and starting rows that the database does not have yet. What people saved stays.
    answer   a request to the preview's own address (/rest/v1, /auth/v1), answered as Supabase would (lib/backend/testdb.py).
             PostgREST starts at the first request and stops after PREVIEW_IDLE_MINUTES without one.
    open_admin   a link for the site's owner that works once and signs them in on the admin page (src/admin/Admin.tsx).
    starting_rows   the content as it is here now, as SQL for the live database (lib/backend/connect.py).
    remove   when the project is deleted.

Once the site is joined to a live database, its preview uses that one, and this one stays as a copy.

shortcut: one FORGE process per check server, and no limit on how many previews are open at once. Add both when FORGE runs for many people.
"""
import atexit
import json
import secrets
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

import psycopg
from psycopg import sql

from lib import settings
from lib.backend import admin, testdb
from lib.backend.access_matrix import filled, has_content
from lib.backend.provider import BackendError, LocalPostgres, site_files
from lib.sandbox.processes import kill_tree

MAX_ROWS = 1000                       # in one table: a preview is for trying
LINK_SECONDS = 120                    # how long "Open admin panel" has to open the page
# What "Go back to this version" leaves as it is on a site with a preview database: tables are only ever added to.
DATA_FILES = ("supabase", "spec/data-model.json", "spec/access-matrix.yaml")
# Not reachable for the site: PostgREST serves `public` only, and visitors may not enter this schema.
_OWN = """CREATE SCHEMA IF NOT EXISTS forge;
REVOKE ALL ON SCHEMA forge FROM PUBLIC;
CREATE TABLE IF NOT EXISTS forge.files (name text PRIMARY KEY, added_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS forge.secret (value text NOT NULL);"""


_JSON = {"Content-Type": "application/json"}


@dataclass
class _Running:
    db: testdb.TestDatabase
    process: subprocess.Popen
    used: float


_open: dict[str, _Running] = {}
_links: dict[str, tuple[str, float]] = {}        # one-time code -> (project, until when)
_locks: dict[str, threading.Lock] = {}
_watcher: threading.Thread | None = None


def _lock(project_id: str) -> threading.Lock:
    return _locks.setdefault(project_id, threading.Lock())


def _place(project_id: str) -> tuple[LocalPostgres, str]:
    """(the site's preview database, the role PostgREST signs in as)."""
    postgres = LocalPostgres(f"p_{project_id}")
    return postgres, postgres.name


def uses(project_id: str) -> bool:
    root = settings.PROJECTS / project_id
    return has_content(root) and not (root / ".env.local").is_file()


def values(project_id: str) -> dict[str, str]:
    """The connection the site's preview is built with. Empty: the one in .env.local, or none."""
    return testdb.connection(settings.preview_url(project_id)) if uses(project_id) else {}


def has_admin(project_id: str) -> bool:
    return uses(project_id) and admin.has_page(settings.PROJECTS / project_id)


def open_admin(project_id: str) -> str:
    """A link to the admin page of the preview that signs in its admin. It works once, for LINK_SECONDS. Only for the project's owner: the
    caller checks that. The code sits after "#", which browsers never send to a server."""
    now = time.monotonic()
    for old in [code for code, (_, until) in _links.copy().items() if until < now]:
        _links.pop(old, None)
    code = secrets.token_urlsafe(32)
    _links[code] = (project_id, now + LINK_SECONDS)
    return f"{settings.preview_url(project_id)}/admin#open={code}"


def _sign_in(project_id: str, db: testdb.TestDatabase, body: bytes) -> tuple[int, dict, bytes]:
    """The code of `open_admin` for a session, as Supabase answers verifyOtp."""
    try:
        code = str(json.loads(body)["token_hash"])
    except (ValueError, KeyError, TypeError):
        code = ""
    project, until = _links.pop(code, ("", 0.0))
    if project != project_id or until < time.monotonic():
        return 403, _JSON, b'{"code":403,"error_code":"otp_expired","msg":"Email link is invalid or has expired"}'
    with _lock(project_id), db.postgres.connect() as conn:
        # Only FORGE adds to this list. The address is made up, so nobody can have signed up with it before.
        found = conn.execute("SELECT user_id::text FROM private.site_admins ORDER BY added_at LIMIT 1").fetchone()
        uid = found[0] if found else db.add_user(f"admin-{secrets.token_hex(6)}@preview.example", secrets.token_urlsafe(32))["id"]
        conn.execute("INSERT INTO private.site_admins (user_id) VALUES (%s) ON CONFLICT DO NOTHING", (uid,))
        conn.commit()
    return 200, _JSON, json.dumps(db._session(db._user("id::text = %s", uid))).encode()


def update(project_id: str) -> list[str]:
    """Bring the preview database up to the site's files. Returns the added ones. BackendError when a file does not fit what is in it:
    the files before it stay added, and the next update goes on from there."""
    if not uses(project_id):
        return []
    if why := testdb.problem():
        raise BackendError(why)
    postgres, _ = _place(project_id)
    with _lock(project_id):
        postgres.create()
        with postgres.connect() as conn:
            conn.execute(_OWN)
            conn.execute("INSERT INTO forge.secret SELECT %s WHERE NOT EXISTS (SELECT 1 FROM forge.secret)", (secrets.token_hex(32),))
            conn.commit()
            have = {r[0] for r in conn.execute("SELECT name FROM forge.files").fetchall()}
        new = {name: text for name, text in site_files(settings.PROJECTS / project_id).items() if name not in have}
        if new:
            _stop(project_id)                          # PostgREST reads the tables when it starts
            if errors := postgres.apply_migrations(new, ledger="forge.files"):
                raise BackendError("; ".join(errors))
    return sorted(new)


_COPIED = """SELECT a.attname::text, pg_get_serial_sequence(%(table)s, a.attname),
  EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid = a.attrelid AND k.contype = 'f' AND k.confrelid = 'auth.users'::regclass AND a.attnum = ANY(k.conkey))
  FROM pg_attribute a WHERE a.attrelid = to_regclass(%(table)s) AND a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = '' ORDER BY a.attnum"""


def starting_rows(project_id: str) -> tuple[str, dict[str, int]]:
    """(SQL that adds the content of the preview to an empty database, how many rows per table). Only what the site's owner writes: no accounts, and
    nothing that somebody saved while trying the preview. The same rows always give the same text. BackendError when the preview is behind the files."""
    root = settings.PROJECTS / project_id
    if not (tables := filled(root)):
        return "", {}
    inserts, after, counts = [], [], {}
    try:
        with _place(project_id)[0].connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            conn.execute("SET LOCAL TIME ZONE 'UTC'")
            if site_files(root).keys() - {r[0] for r in conn.execute("SELECT name FROM forge.files").fetchall()}:
                raise BackendError("behind")
            for table in tables:
                place = sql.Identifier("public", table)
                columns = conn.execute(_COPIED, {"table": f'public."{table}"'}).fetchall()
                # A person of the preview does not exist in the live database.
                picked = [sql.SQL("NULL" if person else "{}::text").format(sql.Identifier(name)) for name, _, person in columns]
                rows = conn.execute(sql.SQL("SELECT {} FROM {} ORDER BY ctid").format(sql.SQL(", ").join(picked), place)).fetchall() if columns else []
                if not rows:
                    continue
                counts[table] = len(rows)
                inserts.append(sql.SQL("{} AS (INSERT INTO {} ({}) OVERRIDING SYSTEM VALUE VALUES\n  {})").format(
                    sql.Identifier(f"add_{table}"), place, sql.SQL(", ").join(sql.Identifier(c[0]) for c in columns),
                    sql.SQL(",\n  ").join(sql.SQL("({})").format(sql.SQL(", ").join(map(sql.Literal, row))) for row in rows)))
                after += [sql.SQL("SELECT setval({}, (SELECT max({}) FROM {}));").format(sql.Literal(counter), sql.Identifier(name), place)
                          for name, counter, _ in columns if counter]
            if not inserts:
                return "", {}
            # One statement: rows that point at each other may come in any order.
            return sql.SQL("WITH {}\nSELECT 1;\n{}").format(sql.SQL(",\n").join(inserts), sql.SQL("\n").join(after)).as_string(conn), counts
    except (BackendError, psycopg.Error):
        raise BackendError("The preview's trial database is not up to date with the site. That is normal while a build runs. "
                           "If nothing is running, ask for a change in the chat to build the site again.") from None


def hashed(project_id: str, password: str) -> str:
    """A password in the form Supabase keeps it (bcrypt). The preview's database has the function for it."""
    with _place(project_id)[0].connect() as conn:
        return conn.execute("SELECT crypt(%s, gen_salt('bf', 10))", (password,)).fetchone()[0]


def answer(project_id: str, method: str, address: str, headers: dict, body: bytes) -> tuple[int, dict, bytes]:
    """(status, headers, content). BackendError or psycopg.Error when the database cannot be opened."""
    with _lock(project_id):
        running = _open.get(project_id)
        if not running or running.process.poll() is not None:
            running = _start(project_id)
        running.used = time.monotonic()
    path = urlsplit(address).path
    if (method, path) == ("POST", "/auth/v1/verify"):
        return _sign_in(project_id, running.db, body)
    if method == "POST" and _full(running.db, path):
        return 403, _JSON, b'{"message":"The preview is full. There is no such limit on the live site."}'
    return running.db.answer(method, address, headers, body)


def _full(db: testdb.TestDatabase, path: str) -> bool:
    place = ("auth", "users") if path == "/auth/v1/signup" else ("public", unquote(path.removeprefix("/rest/v1/")).strip("/"))
    with db.postgres.connect() as conn:
        try:
            return conn.execute(sql.SQL("SELECT count(*) FROM (SELECT 1 FROM {} LIMIT {}) t").format(
                sql.Identifier(*place), sql.Literal(MAX_ROWS))).fetchone()[0] >= MAX_ROWS
        except psycopg.Error:                          # a function, or no such table: PostgREST answers that
            return False


def _start(project_id: str) -> _Running:
    global _watcher
    postgres, role = _place(project_id)
    _stop(project_id)
    with postgres.connect() as conn:
        secret = conn.execute("SELECT value FROM forge.secret").fetchone()[0]      # kept, so a sign-in lasts after a restart
    password = secrets.token_hex(16)
    testdb.new_role(postgres, role, password)
    with postgres._admin() as conn:
        conn.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '10s'").format(sql.Identifier(role)))
    db = testdb.TestDatabase(postgres, calls=deque(maxlen=50), _secret=secret)
    _open[project_id] = running = _Running(db, testdb.start_postgrest(db, role, password), time.monotonic())
    if not (_watcher and _watcher.is_alive()):
        _watcher = threading.Thread(target=_watch, name="previews", daemon=True)
        _watcher.start()
    return running


def _stop(project_id: str) -> None:
    """The caller holds the site's lock."""
    if running := _open.pop(project_id, None):
        kill_tree(running.process)
        running.db._http.close()


def stop_idle() -> None:
    for project_id in list(_open):
        with _lock(project_id):
            running = _open.get(project_id)
            if running and running.used < time.monotonic() - settings.PREVIEW_IDLE_MINUTES * 60:
                _stop(project_id)


def _watch() -> None:
    while True:
        time.sleep(30)
        stop_idle()


def remove(project_id: str) -> None:
    """Delete the preview database for good."""
    with _lock(project_id):
        _stop(project_id)
        testdb.drop(*_place(project_id))


@atexit.register
def stop_all() -> None:
    for project_id in list(_open):
        _stop(project_id)
