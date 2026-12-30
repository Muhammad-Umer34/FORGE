"""The test database (plans/testdb-plan.md): a small notes site, written by hand, does everything a site can do with a database. It
passes when it is right, and each way it is broken here is found. Real PostgreSQL, PostgREST and browser; no model."""
import json
import shutil
import subprocess
import sys

import httpx
import psycopg
import pytest

from lib import settings
from lib.agents import datatest
from lib.agents.datatest import DataTest, DataTests, GivenRow
from lib.agents.planner import Step
from lib.backend import testdb
from lib.models import gateway
from lib.sandbox.sandbox import TEMPLATE, LocalSandbox
from test_provider import MATRIX, MIGRATION, MODEL, SEED

POSTGREST = settings.HOME / "data" / "bin" / ("postgrest.exe" if sys.platform == "win32" else "postgrest")
settings.POSTGREST = settings.POSTGREST if shutil.which(settings.POSTGREST) else str(POSTGREST)       # conftest.py moves the data folder
pytestmark = pytest.mark.skipif(bool(testdb.problem()) or not (TEMPLATE / "node_modules" / "vite").is_dir(), reason=testdb.problem() or "no template packages")

COUNT = """
CREATE TABLE IF NOT EXISTS visits (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), page text NOT NULL);
ALTER TABLE visits ENABLE ROW LEVEL SECURITY;
CREATE FUNCTION add_visit(page text) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = '' AS $$ INSERT INTO public.visits (page) VALUES (page) $$;
GRANT EXECUTE ON FUNCTION add_visit(text) TO anon, authenticated;
"""
PAGE = """
import { useEffect, useState } from "react"
import { createRoot } from "react-dom/client"
import { supabase } from "@/integrations/supabase/client"

const db = supabase as any
function App() {
  const [user, setUser] = useState<any>(null)
  const [notes, setNotes] = useState<any[]>([])
  const [form, setForm] = useState({ email: "", password: "", body: "" })
  const [said, setSaid] = useState("")
  const field = (name: "email" | "password" | "body", label: string) =>
    <label>{label} <input value={form[name]} onChange={(e) => setForm({ ...form, [name]: e.target.value })} /></label>
  const load = async () => setNotes((await db.from("notes").select("id,body").order("body")).data ?? [])
  useEffect(() => { db?.rpc("add_visit", { page: "home" }).then(() => {}) }, [])
  useEffect(() => { if (user) load() }, [user])
  const enter = (way: any) => way.then((r: any) => setUser(r.data?.user ?? null))
  const login = { email: form.email, password: form.password }
  if (!user) return <form onSubmit={(e) => e.preventDefault()}><h1>Notes</h1>{field("email", "Email")}{field("password", "Password")}
    <button onClick={() => enter(db.auth.signUp(login))}>Create account</button>
    <button onClick={() => enter(db.auth.signInWithPassword(login))}>Sign in</button></form>
  return <main><h1>Your notes</h1>{field("body", "Note")}
    <button onClick={async () => { await db.from("notes").insert({ body: form.body, owner_id: user.id }); setSaid("Thank you"); load() }}>Add</button>
    <p>{said}</p>
    <ul>{notes.map((n) => <li key={n.id}>{n.body}
      <button onClick={async () => { await db.from("notes").update({ body: form.body }).eq("id", n.id); load() }}>Rename</button>
      <button onClick={async () => { if (confirm("Delete?")) await db.from("notes").delete().eq("id", n.id); load() }}>Delete</button></li>)}</ul>
    <button onClick={async () => { await db.auth.signOut(); setUser(null) }}>Sign out</button></main>
}
createRoot(document.getElementById("root")!).render(<App />)
"""
FILE = "src/main.tsx"
NAMES = [f"{what} ({FILE})" for what in ("read notes", "database function add_visit", "sign up", "sign in", "add to notes", "change in notes",
                                         "delete from notes", "sign out")]


def step(action, *values):
    fields = {"goto": ["path"], "click": ["name"], "fill": ["label", "value"], "expect_text": ["text"], "expect_data": ["table", "change", "text"]}[action]
    return datatest.DataStep(action=action, **dict(zip(fields, values)), **({"role": "button"} if action == "click" else {}))


def enter(button, email):
    return [step("goto", "/"), step("fill", "Email", email), step("fill", "Password", testdb.PASSWORD), step("click", button)]


def all_tests():
    return [
        DataTest(id="d1", name="A new person writes a note", covers=[NAMES[i] for i in (1, 2, 4, 5, 6, 7)], steps=[
            *enter("Create account", "sam@example.test"), step("expect_data", "accounts", "added", "sam@example.test"), step("fill", "Note", "Buy tea"), step("click", "Add"), step("expect_text", "Thank you"),
            step("expect_data", "notes", "added", "Buy tea"), step("fill", "Note", "Buy coffee"), step("click", "Rename"),
            step("expect_data", "notes", "changed", "Buy coffee"), step("click", "Delete"), step("expect_data", "notes", "removed", "Buy coffee"),
            step("click", "Sign out"), step("expect_text", "Email")]),
        DataTest(id="d2", name="The owner sees a note", covers=[NAMES[0], NAMES[3]],
                 given=[GivenRow(table="notes", row='{"owner_id": "{owner}", "body": "From before"}')],
                 steps=[*enter("Sign in", testdb.ACCOUNTS[0]), step("expect_text", "From before")])]


@pytest.fixture(scope="session")
def library(tmp_path_factory):
    """Supabase's real client library, once, in the folder above every test's site: Node looks there too."""
    above = tmp_path_factory.getbasetemp()
    npm = shutil.which("npm")
    done = subprocess.run([npm, "install", "--prefix", str(above), "--prefer-offline", "--no-audit", "--no-fund", "@supabase/supabase-js@2"],
                          cwd=above, capture_output=True, text=True, timeout=100)
    if done.returncode:
        pytest.skip(f"Supabase's client library could not be installed: {done.stderr[-200:]}")


@pytest.fixture
def site(tmp_path, library):
    box = LocalSandbox("notes", tmp_path / "notes").create()
    box.overlay(TEMPLATE.with_name("supabase"))
    for rel, text in {"supabase/migrations/20260101000000_notes.sql": MIGRATION, "supabase/migrations/20260101000001_visits.sql": COUNT,
                      "supabase/seed.sql": SEED, FILE: PAGE}.items():
        (box.root / rel).write_text(text, encoding="utf-8")
    yield box
    box.stop()
    (box.root / "node_modules").rmdir() if sys.platform == "win32" else (box.root / "node_modules").unlink()        # the link only


@pytest.fixture
def writer(monkeypatch):
    """Answers for the model: the tests it gives, one list per call. Keeps what it was asked."""
    class Writer:
        answers, asked = [], []
    w = Writer()
    w.answers, w.asked = [all_tests()], []

    def structured(task, schema, system, user, budget_usd=None, quick=False):
        w.asked.append(user)
        return DataTests(tests=w.answers.pop(0) if w.answers else []), gateway.CallUsage()
    monkeypatch.setattr(gateway, "call_structured", structured)
    return w


def leftovers():
    with psycopg.connect(settings.CHECK_DB_URL) as conn:
        return conn.execute("SELECT datname FROM pg_database WHERE datname LIKE 'site\\_t\\_%' UNION SELECT rolname FROM pg_roles WHERE rolname LIKE 'site\\_t\\_%'").fetchall()


def test_a_site_that_works_passes_and_is_not_asked_about_again(site, writer, monkeypatch):
    (site.root / ".env.local").write_text("VITE_SUPABASE_URL=https://live.supabase.co\n", encoding="utf-8")
    made, real = [], testdb.LocalPostgres
    monkeypatch.setattr(testdb, "LocalPostgres", lambda name: made.append(f"site_{name}") or real(name))
    report = datatest.check(site, lambda: 1.0)
    assert [t.detail for t in report.tests] == ["", ""] and report.untested == [] and report.tickets() == []
    assert set(NAMES) == set(map(str, datatest.places(site)[0])) and len(writer.asked) == 1
    assert datatest.check(site, lambda: 1.0).tickets() == [] and len(writer.asked) == 1            # the saved tests, no model
    assert made and not {name for (name,) in leftovers()} & set(made)
    assert "live.supabase.co" in (site.root / ".env.local").read_text(encoding="utf-8")


@pytest.mark.parametrize("name, old, new, said", [
    ("add", "owner_id: user.id", 'owner_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"', "add to notes: new row violates row-level security"),
    ("read", '"id,body"', '"id,body,colour"', "read notes: column notes.colour does not exist"),
    ("change", "update({ body: form.body })", "update({ text: form.body })", "change in notes: Could not find the 'text' column"),
    ("delete", "delete().eq(\"id\", n.id)", "delete().eq(\"id\", user.id)", "delete from notes: no row was touched"),
    ("function", '{ page: "home" }', '{ where: "home" }', "database function add_visit: Could not find the function"),
    ("button", 'db.from("notes").insert({ body: form.body, owner_id: user.id })', "null", "no row of notes was added"),
])
def test_a_broken_call_is_found(site, writer, name, old, new, said):
    assert PAGE.count(old) == 1
    (site.root / FILE).write_text(PAGE.replace(old, new), encoding="utf-8")
    writer.answers = [all_tests(), []]
    if name == "button":                                 # the call is gone, the button and its "Thank you" are not
        (site.root / "src" / "unused.ts").write_text('export const x = (db: any) => db.from("notes").insert({})', encoding="utf-8")
        writer.answers[0][0].covers.append("add to notes (src/unused.ts)")
    tickets = datatest.check(site, lambda: 1.0).tickets()
    assert any(said in t for t in tickets), tickets


@pytest.mark.parametrize("old, new, said", [
    ("CREATE POLICY notes_delete ON notes FOR DELETE TO authenticated USING (auth.uid() = owner_id);", "", "delete their own rows (expected allow"),
    ("FOR SELECT TO authenticated USING (auth.uid() = owner_id)", "FOR SELECT TO authenticated USING (true)", "another signed-in user could read rows"),
])
def test_a_wrong_rule_is_found(site, old, new, said):
    (site.root / "spec").mkdir(exist_ok=True)
    (site.root / "spec" / "access-matrix.yaml").write_text("tables:\n  - table: notes\n    owner: {select: allow, insert: allow, update: allow, delete: allow}\n", encoding="utf-8")
    (site.root / "spec" / "data-model.json").write_text(MODEL.model_dump_json(), encoding="utf-8")
    assert datatest.check_access(site.root) == []
    assert old in MIGRATION
    (site.root / "supabase/migrations/20260101000000_notes.sql").write_text(MIGRATION.replace(old, new), encoding="utf-8")
    assert any(said in line for line in datatest.check_access(site.root))


def test_a_test_that_no_longer_fits_is_written_again(site, writer):
    """The owner renamed a button: that is not a broken site. What cannot be tried is named."""
    (site.root / FILE).write_text(PAGE.replace(">Add</button>", ">Save it</button>"), encoding="utf-8")
    fixed = all_tests()[0]
    fixed.steps[6].name = "Save it"
    fixed.covers.remove(NAMES[1])                        # the function runs, but no test speaks for it
    writer.answers = [all_tests(), [fixed]]
    report = datatest.check(site, lambda: 1.0)
    assert report.tickets() == [] and "It stopped at step 7" in writer.asked[1] and 'button "Save it"' in writer.asked[1]
    assert report.for_owner() == {"failed": [], "untested": ["database function add_visit"]}
    datatest.check(site, lambda: 1.0)
    assert len(writer.asked) == 2                        # known as not reachable: not asked for again


def test_a_failure_does_not_go_away_when_nobody_writes_the_test_again(site, writer):
    (site.root / FILE).write_text(PAGE.replace(">Add</button>", ">Save it</button>"), encoding="utf-8")
    writer.answers = [all_tests(), []]
    assert len(datatest.check(site, lambda: 1.0).tickets()) == 1


def test_no_database_means_not_tested(site, monkeypatch):
    monkeypatch.setattr(settings, "POSTGREST", "nowhere")
    report = datatest.check(site, lambda: 1.0)
    assert report.tickets() == [] and "PostgREST is not on this computer" in report.untested[0]
    assert report.for_owner()["untested"] == ["everything the site does with its database"]          # the reason is for the log


def test_the_sign_in_part_answers_like_supabase(site):
    with testdb.open_database(site.root) as db:
        web = httpx.Client(trust_env=False)

        def ask(path, body=None, method="POST", token=testdb.KEY):
            return web.request(method, f"{db.url}/auth/v1/{path}", json=body, headers={"apikey": testdb.KEY, "Authorization": f"Bearer {token}"})
        new = {"email": "New@Example.test", "password": "long-enough"}
        assert ask("signup", {**new, "password": "abc"}).json()["error_code"] == "weak_password"
        session = ask("signup", new).json()
        assert session["user"]["email"] == "new@example.test" and ask("signup", new).json()["error_code"] == "user_already_exists"
        assert ask("token?grant_type=password", {**new, "password": "wrong-one"}).json()["error_code"] == "invalid_credentials"
        assert ask("token?grant_type=refresh_token", {"refresh_token": session["refresh_token"]}).status_code == 200
        assert ask("token?grant_type=refresh_token", {"refresh_token": session["user"]["id"] + ".forged"}).status_code == 400
        assert ask("user", method="GET", token=session["access_token"]).json()["id"] == session["user"]["id"]
        head, body, signature = session["access_token"].split(".")
        forged = testdb._b64(json.dumps({"sub": db.people()[0], "role": "service_role", "exp": 9999999999}).encode())
        assert ask("user", method="GET", token=f"{head}.{forged}.{signature}").status_code == 403
        assert web.get(f"{db.url}/rest/v1/notes", headers={"apikey": testdb.KEY, "Authorization": f"Bearer {head}.{forged}.{signature}"}).status_code == 401
        assert web.get(f"{db.url}/rest/v1/notes").status_code == 401


def test_every_test_starts_from_the_same_rows(site):
    with testdb.open_database(site.root) as db:
        me = db.people()[0]
        db.add_row("visits", {"page": "from a migration"})
        db.remember()
        first = db.rows("visits"), db.people()
        db.add_user("new@example.test", "long-enough")
        db.add_row("visits", {"page": "left by a test"})
        db.mark_account(me, {"role": "admin"}, {})
        assert db._user("id::text = %s", me)["app_metadata"]["role"] == "admin"
        db.reset()
        assert (db.rows("visits"), db.people()) == first and "role" not in db._user("id::text = %s", me)["app_metadata"]


def test_what_a_crash_left_is_cleared_later(site):
    old, new = "site_t_000000010000", f"site_t_{2**31 - 1:08x}0000"
    with psycopg.connect(settings.CHECK_DB_URL, autocommit=True) as conn:
        for name in (old, new):
            conn.execute(f"CREATE ROLE {name}")
        try:
            testdb.clear_leftovers()
            assert (old,) not in leftovers() and (new,) in leftovers()
        finally:
            conn.execute(f"DROP ROLE IF EXISTS {old}")
            conn.execute(f"DROP ROLE IF EXISTS {new}")
