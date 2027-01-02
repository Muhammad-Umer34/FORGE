"""
A throwaway Supabase for one test (plans/testdb-plan.md): the site's own tables in an empty database, and one address that answers the
site the way a Supabase project does.

    /rest/v1    PostgREST, the program Supabase itself uses for data. Started here, stopped at the end.
    /auth/v1    sign-up, sign-in, renew, "who am I", sign-out: the small part of Supabase's sign-in that sites use.

The database is made from the migrations and the starting rows (supabase/content). The seed's test users never exist in a real project, so they do not exist here. Every
data request is kept in `calls`, with what the database answered.

shortcut: no emails, live updates, storage or edge functions. A site that asks for them gets "not here" and `unsupported` says so.
"""
import base64
import hashlib
import hmac
import http.server
import json
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import psycopg
from psycopg import sql

from lib import settings
from lib.backend.access_matrix import has_content
from lib.backend.provider import BackendError, LocalPostgres, available, site_files
from lib.sandbox.processes import build_env, kill_tree

KEY = "sb_publishable_test"
PASSWORD = "test-pass-2468"
PEOPLE = "auth.users"
ACCOUNTS = ("owner@example.test", "other@example.test")          # as the owner would add them in Supabase: no special rights
_PREFIX = "site_t_"                                               # then the time it was made, in hex, and 4 random digits
_OPS = {"GET": "select", "HEAD": "select", "POST": "insert", "PATCH": "update", "DELETE": "delete"}
_NO_ROW = "PGRST116"                                             # .single() found nothing: an answer, not a fault
_CORS = {"Access-Control-Allow-Origin": "*", "Access-Control-Expose-Headers": "*",
         "Access-Control-Allow-Methods": "GET, HEAD, POST, PATCH, PUT, DELETE, OPTIONS"}


@dataclass(frozen=True)
class Call:
    """One data request of the site. `table` is the function's name when `op` is "rpc"."""
    op: str
    table: str
    status: int
    problem: str = ""        # what the database answered when it did not do it
    rows: int = 0            # how many a select gave

    @property
    def ok(self) -> bool:
        return self.status < 400 and not self.problem


def problem() -> str:
    """Why sites cannot be tested with a database here, or empty."""
    if not Path(settings.POSTGREST).is_file():
        return "PostgREST is not on this computer (see the README)"
    return available()


def connection(url: str) -> dict[str, str]:
    return {"VITE_SUPABASE_URL": url, "VITE_SUPABASE_PUBLISHABLE_KEY": KEY}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class TestDatabase:
    __test__ = False                       # not a pytest class
    postgres: LocalPostgres
    url: str = ""
    calls: list[Call] = field(default_factory=list)
    unsupported: set[str] = field(default_factory=set)
    down: str = ""                         # "all": it answers nothing; "writes": it refuses every change of rows
    refused: int = 0
    _secret: str = field(default_factory=lambda: secrets.token_hex(32))
    _rest: str = ""
    _http: httpx.Client = field(default_factory=lambda: httpx.Client(timeout=30, trust_env=False))     # one for all: a new one takes 0.3 s

    @property
    def values(self) -> dict[str, str]:
        """What the test copy of the site gets in the place of its live connection."""
        return connection(self.url)

    # ------------------------------------------------------------ people
    def add_user(self, email: str, password: str, data: dict | None = None) -> dict:
        with self.postgres.connect() as conn:
            row = conn.execute(
                "INSERT INTO auth.users (email, encrypted_password, aud, role, email_confirmed_at, raw_app_meta_data, raw_user_meta_data) "
                "VALUES (%s, crypt(%s, gen_salt('bf', 4)), 'authenticated', 'authenticated', now(), "
                "'{\"provider\": \"email\", \"providers\": [\"email\"]}', %s) RETURNING id::text",
                (email.strip().lower(), password, json.dumps(data or {}))).fetchone()
            conn.commit()
        return self._user("id::text = %s", row[0])

    def _user(self, where: str, *values) -> dict | None:
        with self.postgres.connect() as conn:
            row = conn.execute("SELECT id::text, email, raw_app_meta_data, raw_user_meta_data, created_at::text FROM auth.users WHERE "  # noqa: S608
                               + where, values).fetchone()
        return row and {"id": row[0], "aud": "authenticated", "role": "authenticated", "email": row[1], "app_metadata": row[2] or {},
                        "user_metadata": row[3] or {}, "identities": [], "created_at": row[4], "email_confirmed_at": row[4]}

    def people(self) -> list[str]:
        with self.postgres.connect() as conn:
            return [r[0] for r in conn.execute("SELECT id::text FROM auth.users ORDER BY 1").fetchall()]

    def token(self, uid: str) -> str:
        return self._session(self._user("id::text = %s", uid))["access_token"]

    def _sign(self, text: str) -> str:
        return _b64(hmac.new(self._secret.encode(), text.encode(), hashlib.sha256).digest())

    def _session(self, user: dict) -> dict:
        now = int(time.time())
        claims = {"sub": user["id"], "email": user["email"], "role": "authenticated", "aud": "authenticated", "iat": now, "exp": now + 3600,
                  "app_metadata": user["app_metadata"], "user_metadata": user["user_metadata"], "session_id": user["id"]}
        body = _b64(b'{"alg":"HS256","typ":"JWT"}') + "." + _b64(json.dumps(claims).encode())
        return {"access_token": f"{body}.{self._sign(body)}", "token_type": "bearer", "expires_in": 3600, "expires_at": now + 3600,
                "refresh_token": f"{user['id']}.{self._sign(user['id'])}", "user": user}

    def _who(self, token: str) -> dict | None:
        body, _, signature = token.rpartition(".")
        if not body or not hmac.compare_digest(self._sign(body), signature):
            return None
        claims = json.loads(base64.urlsafe_b64decode(body.split(".")[1] + "=="))
        return self._user("id::text = %s", claims["sub"]) if claims["exp"] > time.time() else None

    def auth(self, method: str, path: str, query: dict, body: dict, token: str) -> tuple[int, dict | None]:
        """Supabase's sign-in, as far as sites use it. Errors carry Supabase's own codes, which the client library shows."""
        def refuse(status: int, code: str, message: str) -> tuple[int, dict]:
            return status, {"code": status, "error_code": code, "msg": message}
        email, password = str(body.get("email") or "").strip().lower(), str(body.get("password") or "")
        if (method, path) == ("POST", "signup"):
            if "@" not in email:
                return refuse(400, "validation_failed", "Unable to validate email address: invalid format")
            if len(password) < 6:
                return refuse(422, "weak_password", "Password should be at least 6 characters.")
            try:
                session = self._session(self.add_user(email, password, body.get("data")))
                self.calls.append(Call("sign up", "accounts", 200))
                return 200, session
            except psycopg.errors.UniqueViolation as error:
                if error.diag.table_name == "users":
                    return refuse(422, "user_already_exists", "User already registered")
                return self._broken_signup(error)
            except psycopg.Error as error:             # a trigger on auth.users failed
                return self._broken_signup(error)
        if (method, path) == ("POST", "token"):
            if query.get("grant_type") == ["refresh_token"]:
                uid, _, signature = str(body.get("refresh_token") or "").rpartition(".")
                user = self._user("id::text = %s", uid) if hmac.compare_digest(self._sign(uid), signature) else None
                return (200, self._session(user)) if user else refuse(400, "refresh_token_not_found", "Invalid Refresh Token")
            user = self._user("email = %s AND encrypted_password = crypt(%s, encrypted_password)", email, password)
            if not user:
                return refuse(400, "invalid_credentials", "Invalid login credentials")
            self.calls.append(Call("sign in", "accounts", 200))
            return 200, self._session(user)
        if path == "user":
            user = self._who(token)
            if not user:
                return refuse(403, "bad_jwt", "invalid JWT")
            if method == "PUT":
                with self.postgres.connect() as conn:
                    conn.execute("UPDATE auth.users SET raw_user_meta_data = coalesce(raw_user_meta_data, '{}') || %s::jsonb, encrypted_password = "
                                 "CASE WHEN %s = '' THEN encrypted_password ELSE crypt(%s, gen_salt('bf', 4)) END WHERE id::text = %s",
                                 (json.dumps(body.get("data") or {}), password, password, user["id"]))
                    conn.commit()
                user = self._user("id::text = %s", user["id"])
            return 200, user
        if path == "logout":
            self.calls.append(Call("sign out", "accounts", 200))
            return 204, None
        if path == ".well-known/jwks.json":
            return 200, {"keys": []}
        if path in ("recover", "resend"):
            self.unsupported.add("emails")
            return 200, {}
        self.unsupported.add(f"sign-in: {path}")
        return refuse(501, "not_here", "This part of sign-in is not in FORGE's test database.")

    def _broken_signup(self, error: psycopg.Error) -> tuple[int, dict]:
        said = str(error).strip().splitlines()[0][:300]
        self.calls.append(Call("sign up", "accounts", 500, f"it failed in the database: {said}"))
        return 500, {"code": 500, "error_code": "unexpected_failure", "msg": "Database error saving new user"}

    # ------------------------------------------------------------ data
    def data(self, method: str, target: str, headers: dict, body: bytes) -> httpx.Response:
        """Pass one data request on to PostgREST and write down how it went."""
        sent = {k: v for k, v in headers.items() if k.lower() not in ("host", "connection", "content-length", "accept-encoding", "origin")}
        for name in [k for k in sent if k.lower() == "authorization" and sent[k] == f"Bearer {KEY}"]:
            del sent[name]                             # not signed in: the key is no token
        changes = method in ("PATCH", "DELETE")
        prefer = next((k for k in sent if k.lower() == "prefer"), "Prefer")
        if changes:                                    # a rule that hides the row gives no error: only the count tells
            sent[prefer] = ",".join(filter(None, [sent.get(prefer), "count=exact"]))
        answer = self._http.request(method, self._rest + target, headers=sent, content=body)
        name = urlsplit(target).path.strip("/")
        op, table = ("rpc", name[4:]) if name.startswith("rpc/") else (_OPS.get(method, method), name)
        if op == "insert" and "resolution=" in sent.get(prefer, ""):
            op = "upsert"
        said, count = "", 0
        if answer.status_code >= 400:
            try:
                found = answer.json()
            except ValueError:
                found = {}
            said = "" if found.get("code") == _NO_ROW else \
                " ".join(str(found.get(k)) for k in ("message", "details", "hint") if found.get(k))[:400] or f"answer {answer.status_code}"
        elif changes and answer.headers.get("content-range", "").endswith("/0"):
            said = "no row was touched: there is no such row, or the rules hide it from this person"
        elif op == "select" and method == "GET":
            found = answer.json() if answer.content else []
            count = len(found) if isinstance(found, list) else 1
        if name:
            self.calls.append(Call(op, table, answer.status_code, said, count))
        return answer

    # ------------------------------------------------------------ one request of the site
    def answer(self, method: str, address: str, headers: dict, body: bytes) -> tuple[int, dict, bytes]:
        """(status, headers, content) for a request to `address`: its path and query, as they were sent."""
        at, sent = urlsplit(address), {k.lower(): v for k, v in headers.items()}
        as_json = {"Content-Type": "application/json"}
        try:
            if not (sent.get("apikey") or "apikey=" in at.query or at.path.endswith("jwks.json")):
                return 401, as_json, b'{"message":"No API key found in request"}'
            if self.down == "all" or (self.down and at.path.startswith("/rest/v1/") and method not in ("GET", "HEAD")
                                      and not at.path.endswith("/am_i_admin")):
                self.refused += 1
                return 500, as_json, b'{"message":"The database does not answer"}'
            if f"{at.path}/".startswith("/rest/v1/"):                    # with the slash: what follows is joined to PostgREST's address
                got = self.data(method, address[len("/rest/v1"):] or "/", headers, body)
                return got.status_code, {k: v for k, v in got.headers.items() if k.lower() in
                                         ("content-type", "content-range", "location", "preference-applied")}, got.content
            if at.path.startswith("/auth/v1/"):
                asked = json.loads(body or b"{}")
                status, reply = self.auth(method, at.path[len("/auth/v1/"):], parse_qs(at.query), asked if isinstance(asked, dict) else {},
                                          sent.get("authorization", "").removeprefix("Bearer ").strip())
                return status, as_json, b"" if reply is None else json.dumps(reply).encode()
            self.unsupported.add({"storage": "file storage", "functions": "edge functions", "realtime": "live updates"}.get(
                at.path.strip("/").split("/")[0], at.path[:40]))
            return 501, as_json, b'{"message":"Not in FORGE\'s test database"}'
        except (httpx.HTTPError, psycopg.Error, ValueError) as error:
            return 500, as_json, json.dumps({"message": str(error)[:200]}).encode()

    # ------------------------------------------------------------ looking at the rows
    def tables(self) -> list[str]:
        with self.postgres.connect() as conn:
            return [r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1").fetchall()]

    @staticmethod
    def _keys(conn, table: str) -> list[str]:
        return [r[0] for r in conn.execute(
            "SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
            "WHERE i.indrelid = to_regclass(%s) AND i.indisprimary", (f'public."{table}"',)).fetchall()]

    def sample(self, table: str, owner_column: str | None) -> dict | None:
        """One row, without the columns that only the database may fill."""
        if table not in self.tables():
            return None
        with self.postgres.connect() as conn:
            where = sql.SQL("WHERE {} IS NOT NULL").format(sql.Identifier(owner_column)) if owner_column else sql.SQL("")
            row = conn.execute(sql.SQL("SELECT to_jsonb(t) FROM {} t {} LIMIT 1").format(sql.Identifier("public", table), where)).fetchone()
            fixed = {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s "
                                                "AND (is_generated = 'ALWAYS' OR identity_generation = 'ALWAYS')", (table,)).fetchall()}
        return {k: v for k, v in row[0].items() if k not in fixed} if row else None

    def rows(self, table: str) -> dict[str, str]:
        """{key: the row as text} for every row, past all rules."""
        with self.postgres.connect() as conn:
            if table == PEOPLE:
                return dict(conn.execute("SELECT id::text, jsonb_build_object('email', email, 'data', raw_user_meta_data)::text FROM auth.users").fetchall())
            keys = self._keys(conn, table)
            found = conn.execute(sql.SQL("SELECT to_jsonb(t) FROM {} t LIMIT 1000").format(sql.Identifier("public", table))).fetchall()
        return {json.dumps([row.get(k) for k in keys] or row, default=str): json.dumps(row, ensure_ascii=False) for (row,) in found}

    def accounts(self) -> dict[str, str]:
        """The ids of the two people who are there from the start, as tests name them."""
        return {name: self._user("email = %s", email)["id"] for name, email in zip(("owner", "other"), ACCOUNTS)}

    def clear(self, tables: list[str]) -> None:
        with self.postgres.connect() as conn:
            conn.execute(sql.SQL("TRUNCATE {} CASCADE").format(sql.SQL(", ").join(sql.Identifier("public", t) for t in tables)))
            conn.commit()

    def remember(self) -> None:
        """Keep a copy of every row as it is now, for `reset`."""
        with self.postgres.connect() as conn:
            conn.execute("CREATE SCHEMA _start")
            for schema, table in self._all():
                conn.execute(sql.SQL("CREATE TABLE {} AS TABLE {}").format(sql.Identifier("_start", f"{schema}.{table}"), sql.Identifier(schema, table)))
            conn.commit()

    def reset(self) -> None:
        """Every table as `remember` saw it, so no test finds what another one left."""
        with self.postgres.connect() as conn:
            conn.execute("SET LOCAL session_replication_role = replica")               # no triggers and no order of tables
            conn.execute(sql.SQL("TRUNCATE {} CASCADE").format(sql.SQL(", ").join(sql.Identifier(*t) for t in self._all())))
            for schema, table in self._all():
                names = sql.SQL(", ").join(sql.Identifier(r[0]) for r in conn.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_schema = %s AND table_name = %s AND is_generated = 'NEVER'",
                    (schema, table)).fetchall())
                conn.execute(sql.SQL("INSERT INTO {} ({n}) OVERRIDING SYSTEM VALUE SELECT {n} FROM {}").format(
                    sql.Identifier(schema, table), sql.Identifier("_start", f"{schema}.{table}"), n=names))
            conn.commit()

    def _all(self) -> list[tuple[str, str]]:
        return [("auth", "users"), *(("public", t) for t in self.tables())]

    def mark_account(self, uid: str, app: dict, user: dict) -> None:
        """What the owner writes on an account by hand, for example that it is an administrator's."""
        with self.postgres.connect() as conn:
            conn.execute("UPDATE auth.users SET raw_app_meta_data = raw_app_meta_data || %s::jsonb, raw_user_meta_data = raw_user_meta_data || %s::jsonb "
                         "WHERE id::text = %s", (json.dumps(app), json.dumps(user), uid))
            conn.commit()

    def add_row(self, table: str, row: dict) -> None:
        """Put one row in, or change it when it is there, as the owner would in Supabase's table editor."""
        with self.postgres.connect() as conn:
            keys = self._keys(conn, table)
            names = sql.SQL(", ").join(map(sql.Identifier, row))
            clash = sql.SQL("ON CONFLICT ({}) DO UPDATE SET {}").format(
                sql.SQL(", ").join(map(sql.Identifier, keys)),
                sql.SQL(", ").join(sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c)) for c in row)) if keys and row else sql.SQL("")
            conn.execute(sql.SQL("INSERT INTO {t} ({c}) SELECT {c} FROM jsonb_populate_record(NULL::{t}, %s) {clash}").format(
                t=sql.Identifier("public", table), c=names, clash=clash), (json.dumps(row),))
            conn.commit()


def _handler(db: TestDatabase):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def serve(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            status, headers, content = (204, {}, b"") if self.command == "OPTIONS" else db.answer(self.command, self.path, dict(self.headers), body)
            self.send_response(status)
            for name, value in {**headers, **_CORS, "Access-Control-Allow-Headers": self.headers.get("Access-Control-Request-Headers", "*"),
                                "Content-Length": str(len(content))}.items():
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(content)

        do_GET = do_HEAD = do_POST = do_PATCH = do_PUT = do_DELETE = do_OPTIONS = serve

        def log_message(self, *_):
            pass
    return Handler


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        """The browser closed a connection: normal when a page is left."""


def new_role(postgres: LocalPostgres, role: str, password: str) -> None:
    """The role PostgREST signs in as: it can only become a visitor or a signed-in user. Made again when it exists, so the password is new."""
    with postgres._admin() as conn:
        conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
        conn.execute(sql.SQL("CREATE ROLE {} LOGIN NOINHERIT PASSWORD {} IN ROLE anon, authenticated").format(
            sql.Identifier(role), sql.Literal(password)))


def start_postgrest(db: TestDatabase, role: str, password: str) -> subprocess.Popen:
    """PostgREST on a free port, signed in as `role`."""
    at = psycopg.conninfo.conninfo_to_dict(db.postgres.url)
    port = _free_port()
    env = {**build_env(), "PGRST_DB_SCHEMAS": "public", "PGRST_DB_ANON_ROLE": "anon", "PGRST_JWT_SECRET": db._secret, "PGRST_DB_POOL": "5",
           "PGRST_DB_URI": psycopg.conninfo.make_conninfo(**{k: v for k, v in at.items() if k in ("host", "port", "sslmode")},
                                                          user=role, password=password, dbname=db.postgres.name),
           "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(port), "PGRST_DB_CHANNEL_ENABLED": "false", "PGRST_LOG_LEVEL": "crit",
           "PGRST_DB_TX_END": "commit-allow-override"}                    # the access checks undo what they do
    if os.name == "nt":                                # PostgREST uses the DLLs of the PostgreSQL that runs here
        with db.postgres._admin() as conn:
            env["PATH"] = str(Path(conn.execute("SHOW data_directory").fetchone()[0]).parent / "bin") + os.pathsep + env.get("PATH", env.get("Path", ""))
    process = subprocess.Popen([settings.POSTGREST], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    db._rest = f"http://127.0.0.1:{port}"
    until = time.monotonic() + 20
    while time.monotonic() < until and process.poll() is None:
        try:
            # 503 until it has read the tables. Windows takes 2 s to say that nobody listens yet, so it is asked often and briefly.
            if db._http.get(db._rest + "/", timeout=httpx.Timeout(2, connect=0.2)).status_code < 500:
                return process
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    kill_tree(process)
    raise BackendError("PostgREST did not start")


@contextmanager
def open_database(root, seed: str = ""):
    """The site in `root` with a Supabase of its own, gone at the end. BackendError when it cannot be made. With `seed` it has the seed's
    people and rows too, else two accounts."""
    if why := problem():
        raise BackendError(why)
    name = f"{int(time.time()):08x}{secrets.token_hex(2)}"
    postgres = LocalPostgres(f"t_{name}")
    role, password = f"{_PREFIX}{name}", secrets.token_hex(16)
    db, process, server = TestDatabase(postgres), None, None
    try:
        postgres.create()
        if errors := postgres.apply_migrations(site_files(root), seed):
            raise BackendError("; ".join(errors))
        new_role(postgres, role, password)
        for email in ACCOUNTS if not seed else ():
            db.add_user(email, PASSWORD)
        process = start_postgrest(db, role, password)
        server = _Server(("127.0.0.1", 0), _handler(db))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        db.url = f"http://127.0.0.1:{server.server_port}"
        yield db
    finally:
        if server:
            server.shutdown()
            server.server_close()
        if process:
            kill_tree(process)
        db._http.close()
        drop(postgres, role)


@contextmanager
def site_running(sandbox):
    """The test copy of a site for FORGE's browser: its address, and the address of its test database. A site that starts with rows gets
    them, or its pages would be empty. Others run without a database ("")."""
    if has_content(sandbox.root):
        with open_database(sandbox.root) as db:
            yield sandbox.start_preview(db.values), db.url
    else:
        yield sandbox.start_preview(), ""


def drop(postgres: LocalPostgres, role: str) -> None:
    postgres.stop()
    with postgres._admin() as conn:
        conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))


def clear_leftovers() -> None:
    """Drop the test databases a crash left behind (when FORGE starts): those older than an hour, so none that is in use."""
    if problem():
        return
    with psycopg.connect(settings.CHECK_DB_URL, autocommit=True, connect_timeout=5) as conn:
        names = [r[0] for r in conn.execute(
            "SELECT rolname FROM pg_roles WHERE rolname ~ %s UNION SELECT datname FROM pg_database WHERE datname ~ %s",
            (f"^{_PREFIX}[0-9a-f]{{12}}$",) * 2).fetchall()]
    for name in names:
        if int(name[len(_PREFIX):][:8], 16) < time.time() - 3600:
            drop(LocalPostgres(re.sub("^site_", "", name)), name)
