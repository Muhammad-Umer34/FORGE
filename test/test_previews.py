"""The database behind a preview (plans/data-plan.md, part B): what people save stays, new tables are added, and nobody reaches it in another
way than a site may. Real PostgreSQL and PostgREST; one test also uses a real build and a real browser. No model."""
import json
import socket
import sys
import threading
import time

import psycopg
import pytest
import uvicorn
from fastapi.testclient import TestClient

import test_api
from lib import db, settings
from lib.agents import qa
from lib.agents.planner import Step, Test
from lib.api import preview
from lib.backend import admin, previews, testdb
from lib.backend.access_matrix import DataModel
from lib.orchestrator.runlog import RunLog
from lib.queue import worker
from lib.sandbox.sandbox import TEMPLATE, LocalSandbox
from test_content import MATRIX, MODEL, ROWS, ROWS_FILE, SEED, TABLES, TABLES_FILE
from test_datatest import library                                                    # noqa: F401  (also finds PostgREST)

pytestmark = pytest.mark.skipif(bool(testdb.problem()), reason=testdb.problem() or "no check database")
ID = "stestpreview"
HOST = {"host": f"p-{ID}.localhost:8100"}
KEY = {**HOST, "apikey": testdb.KEY}
studio = test_api.studio
PAGE = """
import { useEffect, useState } from "react"
import { createRoot } from "react-dom/client"
import { supabase } from "@/integrations/supabase/client"

const db = supabase as any
function App() {
  const [dishes, setDishes] = useState<any[]>([])
  const [orders, setOrders] = useState<any[]>([])
  const [email, setEmail] = useState("")
  const [joined, setJoined] = useState("")
  const load = async () => {
    setDishes((await db?.from("dishes").select("id,name").order("name"))?.data ?? [])
    if (joined) setOrders((await db?.from("orders").select("id,dishes(name)"))?.data ?? [])
  }
  useEffect(() => { load() }, [])
  const order = async (dish_id: string) => {
    const { data } = await db.auth.getUser()
    await db.from("orders").insert({ dish_id, owner_id: data.user.id })
    load()
  }
  return <main><h1>Menu</h1><label>Email <input value={email} onChange={(e) => setEmail(e.target.value)} /></label>
    <button onClick={async () => { const { data } = await db.auth.signUp({ email, password: "test-pass-2468" }); setJoined(data.user?.email ?? "") }}>Join</button><p>Hello {joined}</p>
    {dishes.map((d) => <p key={d.id}>{d.name} <button onClick={() => order(d.id)}>Order {d.name}</button></p>)}
    <p>{orders.length} saved order(s)</p></main>
}
createRoot(document.getElementById("root")!).render(<App />)
"""


def project(found):
    """Make `found` a built project of the new kind, with its files and no database yet."""
    db.run("INSERT INTO users (id, email, name, password_hash, is_team, created_at) VALUES ('u', 'u@example.com', 'U', 'x', 1, '')")
    db.run("INSERT INTO projects (id, user_id, name, built, created_at, updated_at) VALUES (?, 'u', 'Shop', 1, '', '')", found.project_id)
    for rel, text in {TABLES_FILE: TABLES, ROWS_FILE: ROWS, "supabase/seed.sql": SEED, "spec/access-matrix.yaml": MATRIX,
                      "spec/data-model.json": DataModel.model_validate(MODEL).model_dump_json()}.items():
        found.write_file(rel, text)
    admin.write(found)
    previews.remove(found.project_id)                      # left by a run that was stopped


@pytest.fixture
def box(studio):
    found = LocalSandbox(ID, settings.PROJECTS / ID)
    found.root.mkdir(parents=True)
    found.git("init", "-q")
    found.write_file("src/App.tsx", "1")
    project(found)
    yield found
    previews.remove(ID)


@pytest.fixture
def site():
    return TestClient(preview.app)


def names(site, **more):
    return [d["name"] for d in site.get("/rest/v1/dishes?select=name&order=name", headers={**KEY, **more}).json()]


def join(site, email="ann@example.com"):
    return site.post("/auth/v1/signup", headers=KEY, json={"email": email, "password": "long-enough"}).json()


def test_what_people_save_stays_when_the_site_changes(box, site):
    added = previews.update(ID)
    assert len(added) == 3 and previews.update(ID) == []                # tables, rows, admin rules: once
    assert names(site) == ["Bread", "Soup"]
    ann = join(site)
    me = {**KEY, "authorization": f"Bearer {ann['access_token']}"}
    dish = site.get("/rest/v1/dishes?select=id&limit=1", headers=KEY).json()[0]["id"]
    assert site.post("/rest/v1/orders", headers=me, json={"owner_id": ann["user"]["id"], "dish_id": dish}).status_code == 201
    first = previews._open[ID].process

    box.write_file("supabase/migrations/20260201000000_hours.sql", "CREATE TABLE IF NOT EXISTS public.hours (id int PRIMARY KEY, day text); "
                   "ALTER TABLE public.hours ENABLE ROW LEVEL SECURITY; GRANT SELECT ON public.hours TO anon; CREATE POLICY h ON public.hours FOR SELECT USING (true);")
    box.write_file("supabase/content/20260201000000_hours.sql", "INSERT INTO public.hours VALUES (1, 'Monday');")
    assert previews.update(ID) == ["20260201000000_hours.sql", "20260201000000_hours.sql (content)"]
    assert site.get("/rest/v1/hours?select=day", headers=KEY).json() == [{"day": "Monday"}]        # a new PostgREST knows the new table
    assert first.poll() is not None
    assert len(site.get("/rest/v1/orders", headers=me).json()) == 1                                # the order and the sign-in are still good
    assert site.get("/rest/v1/orders", headers=KEY).status_code in (401, 403)                      # nobody else sees it


def test_a_file_that_does_not_fit_changes_nothing_and_is_tried_again(box, site):
    previews.update(ID)
    bad = "supabase/migrations/20260301000000_price.sql"
    box.write_file(bad, "ALTER TABLE public.dishes ADD COLUMN price int; ALTER TABLE public.dishes ALTER COLUMN price SET NOT NULL;")
    log = RunLog("r")
    assert "trial database could not be brought up to date" in worker._preview_database(ID, log)
    assert log.events[-1]["ok"] is False and names(site) == ["Bread", "Soup"]
    box.write_file(bad, "ALTER TABLE public.dishes ADD COLUMN price int NOT NULL DEFAULT 5;")
    assert worker._preview_database(ID, log) == "" and site.get("/rest/v1/dishes?select=price&limit=1", headers=KEY).json() == [{"price": 5}]


def test_the_address_gives_no_more_than_a_site_may_have(box, site, monkeypatch):
    previews.update(ID)
    assert site.get("/rest/v1/dishes", headers=HOST).status_code == 401                            # no key
    assert site.get("/rest/v1/dishes", headers={**KEY, "host": "p-other.localhost:8100"}).status_code == 404
    assert site.post("/rest/v1/dishes", headers=KEY, json={"name": "Free"}).status_code in (401, 403)
    for schema in ("forge", "private", "auth"):
        assert site.get("/rest/v1/secret", headers={**KEY, "accept-profile": schema}).status_code == 406
    with pytest.raises(psycopg.errors.InsufficientPrivilege), previews._place(ID)[0].connect() as conn:
        conn.execute("SET ROLE authenticated")
        conn.execute("SELECT value FROM forge.secret")
    assert previews._open[ID].db.answer("GET", "/rest/v1@127.0.0.1:1/x", {"apikey": "k"}, b"")[0] == 501    # never another server's address
    assert site.post("/rest/v1/orders", headers=KEY, content=b"x" * (preview.MAX_BODY + 1)).status_code == 413
    assert "access-control-allow-origin" not in site.get("/rest/v1/dishes", headers={**KEY, "origin": "https://elsewhere.example"}).headers
    assert site.get("/storage/v1/object/x", headers=KEY).status_code == 501
    join(site)
    monkeypatch.setattr(previews, "MAX_ROWS", 1)
    assert "preview is full" in join(site, "ben@example.com")["message"]


def test_it_sleeps_when_nobody_looks_and_goes_with_the_project(box, site, studio, monkeypatch):
    previews.update(ID)
    token = join(site)["access_token"]
    previews.stop_idle()
    process = previews._open[ID].process
    assert process.poll() is None
    monkeypatch.setattr(settings, "PREVIEW_IDLE_MINUTES", -1)
    previews.stop_idle()
    assert ID not in previews._open and process.wait(10) is not None
    assert site.get("/auth/v1/user", headers={**KEY, "authorization": f"Bearer {token}"}).json()["email"] == "ann@example.com"

    monkeypatch.setattr(test_api.api.auth, "user_of", lambda cookie: db.one("SELECT * FROM users WHERE id = 'u'"))
    assert "Put the database live before" in studio.post(f"/api/projects/{ID}/publish").json()["detail"]
    assert studio.delete(f"/api/projects/{ID}").json() == {"ok": True}
    with psycopg.connect(settings.CHECK_DB_URL) as conn:
        assert not conn.execute("SELECT datname FROM pg_database WHERE datname = %s UNION SELECT rolname FROM pg_roles WHERE rolname = %s",
                                (previews._place(ID)[0].name,) * 2).fetchall()
    assert ID not in previews._open and site.get("/rest/v1/dishes", headers=KEY).status_code == 404


def test_a_live_or_older_site_does_not_use_it(box, site):
    assert previews.values(ID) == {"VITE_SUPABASE_URL": f"http://p-{ID}.localhost:8100", "VITE_SUPABASE_PUBLISHABLE_KEY": testdb.KEY}
    assert site.get("/rest/v1/dishes", headers=KEY).status_code == 503                             # not made yet: the page says so
    (box.root / ".env.local").write_text("VITE_SUPABASE_URL=https://live.supabase.co\n", encoding="utf-8")
    assert previews.values(ID) == {} and previews.update(ID) == [] and site.get("/rest/v1/dishes", headers=KEY).status_code == 404
    (box.root / ".env.local").unlink()
    box.write_file("spec/data-model.json", json.dumps({**MODEL, "content": False}))
    assert previews.values(ID) == {} and previews.update(ID) == []


def test_going_back_leaves_the_database_files(box):
    first = box.commit("first")
    box.write_file("src/App.tsx", "2")
    box.write_file("src/New.tsx", "new")
    box.write_file("supabase/migrations/20260201000000_hours.sql", "SELECT 1;")
    box.write_file("spec/access-matrix.yaml", MATRIX + "  # more\n")
    (box.root / ".env.local").write_text("VITE_SUPABASE_URL=x\n", encoding="utf-8")
    box.commit("second")
    box.restore(first, "back", (".env.local", *previews.DATA_FILES))
    assert box.read_file("src/App.tsx") == "1" and not (box.root / "src/New.tsx").exists()
    assert (box.root / "supabase/migrations/20260201000000_hours.sql").is_file() and (box.root / ".env.local").is_file()
    assert "# more" in box.read_file("spec/access-matrix.yaml") and box.git("status", "--porcelain").output == ""
    box.restore(first, "back whole")                                                               # as the build itself goes back
    assert not (box.root / "supabase/migrations/20260201000000_hours.sql").exists()


@pytest.mark.skipif(not (TEMPLATE / "node_modules" / "vite").is_dir(), reason="no template packages")
def test_a_real_site_in_a_real_browser(studio, library, monkeypatch):                              # noqa: F811
    name = "srealpreview"
    box = LocalSandbox(name, settings.PROJECTS / name).create()
    box.overlay(TEMPLATE.with_name("supabase"))
    project(box)
    (box.root / "src" / "main.tsx").write_text(PAGE, encoding="utf-8")
    steps = lambda *rest: [Step(action="goto", path="/"), Step(action="expect_text", text="Bread"), *rest]
    order = Test(id="T1", name="Order", steps=steps(
        Step(action="expect_text", text="0 saved order"), Step(action="fill", label="Email", value="ann@example.com"),
        Step(action="click", role="button", name="Join"), Step(action="expect_text", text="Hello ann"),
        Step(action="click", role="button", name="Order Bread"), Step(action="expect_text", text="1 saved order")))
    server = None
    try:
        with testdb.site_running(box) as (base, database):                                         # FORGE's own browser tests: with the rows
            report, shots = qa.browse(base, [order], ["/"], database=database)
        assert report.tests[0].passed and shots and not report.problem, report

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        monkeypatch.setattr(settings, "PREVIEW_DOMAIN", f"localhost:{port}")
        monkeypatch.setattr(worker, "open_sandbox", lambda kind, project: box)
        db.run("INSERT INTO runs (id, project_id, user_id, message, status, config, state, created_at, queued_at) VALUES ('r', ?, 'u', 'x', 'running', ?, ?, '', '')",
               name, worker.AgenticConfig(name="t").model_dump_json(), json.dumps({"restore": box.commit("site")}))
        worker.run_one(db.one("SELECT * FROM runs WHERE id = 'r'"))                                 # the end of a run: database, then build
        done = db.one("SELECT * FROM runs WHERE id = 'r'")
        assert done["status"] == "done" and [e["kind"] for e in db.events_of("r")].count("preview_database") == 1, done
        assert not (box.root / ".env.local").exists()

        server = uvicorn.Server(uvicorn.Config(preview.app, host="127.0.0.1", port=port, log_level="warning"))
        threading.Thread(target=server.run, daemon=True).start()
        until = time.monotonic() + 10
        while not server.started and time.monotonic() < until:
            time.sleep(0.05)
        address = settings.preview_url(name)
        report, _ = qa.browse(address, [order], ["/"])
        assert report.tests[0].passed and not report.problem and not report.console_errors, report
        with previews._place(name)[0].connect() as conn:                                              # what it says is saved, is saved
            assert conn.execute("SELECT count(*) FROM public.orders").fetchone()[0] == 1
    finally:
        if server:
            server.should_exit = True
        box.stop()
        previews.remove(name)
        (box.root / "node_modules").rmdir() if sys.platform == "win32" else (box.root / "node_modules").unlink()        # the link only
