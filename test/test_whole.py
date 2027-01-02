"""The whole way of a site that keeps its content in a database (plans/data-plan.md, sections 4 and 9): asked for in the studio, built, tried and changed
in the preview, put live, changed by its owner in the live admin panel and in the chat, published. Everything is real (the API, the queue, every check,
npm, PostgreSQL, PostgREST, the browser) except the models, which are scripted, and Supabase, which a second local database plays."""
import json
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import pytest
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

import test_connect
import test_move
import test_pipeline
from fakes import ScriptedModel, say
from lib import db, settings
from lib.agents import datatest, planner, qa
from lib.api import app as api
from lib.api import preview, publish
from lib.backend import previews, provider, testdb
from lib.models import gateway
from lib.sandbox.sandbox import TEMPLATE
from test_api import drain, sign_up
from test_connect import approve, card
from test_datatest import library, step                                              # noqa: F401  (also finds PostgREST)

pytestmark = pytest.mark.skipif(bool(testdb.problem()) or not (TEMPLATE / "node_modules" / "vite").is_dir(), reason=testdb.problem() or "no template packages")
supabase, live = test_connect.supabase, test_move.live
REAL = {(qa, "runtime_errors"): qa.runtime_errors, (provider, "available"): provider.available, (provider, "check_project"): provider.check_project}
OWNER = {"email": "owner@example.com", "password": "test-pass-2468"}

ALL = {"select": "allow", "insert": "allow", "update": "allow", "delete": "allow"}
PLAN = planner.BackendPlan.model_validate({
    "data_model": {"tables": [{"name": "dishes"}, {"name": "orders", "owner_column": "owner_id"}]},
    "access": {"tables": [
        {"table": "dishes", "anon": {"select": "allow"}, "owner": {"select": "allow"}, "other_user": {"select": "allow"}, "admin": ALL},
        {"table": "orders", "owner": {"select": "allow", "insert": "allow"}, "admin": {"select": "allow", "update": "allow"}}]}})
TABLES = """CREATE TABLE IF NOT EXISTS public.dishes (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL, price numeric(8,2) NOT NULL CHECK (price > 0));
CREATE TABLE IF NOT EXISTS public.orders (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES auth.users(id),
  dish_id uuid NOT NULL REFERENCES public.dishes(id), status text NOT NULL DEFAULT 'new');
CREATE INDEX IF NOT EXISTS orders_owner ON public.orders (owner_id);
CREATE INDEX IF NOT EXISTS orders_dish ON public.orders (dish_id);
ALTER TABLE public.dishes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON public.dishes TO anon, authenticated;
GRANT SELECT, INSERT ON public.orders TO authenticated;
CREATE POLICY dishes_read ON public.dishes FOR SELECT USING (true);
CREATE POLICY orders_read ON public.orders FOR SELECT TO authenticated USING ((SELECT auth.uid()) = owner_id);
CREATE POLICY orders_add ON public.orders FOR INSERT TO authenticated WITH CHECK ((SELECT auth.uid()) = owner_id);
"""
ROWS = "INSERT INTO public.dishes (name, price) VALUES ('Soup', 4.50), ('Bread', 2);\n"
SEED = """INSERT INTO auth.users (id, email) VALUES ('00000000-0000-0000-0000-00000000000a', 'a@example.test'), ('00000000-0000-0000-0000-00000000000b', 'b@example.test');
INSERT INTO public.orders (owner_id, dish_id) SELECT u.id, d.id FROM auth.users u, public.dishes d WHERE d.name = 'Soup';
"""
HOME = """import { useEffect, useState } from "react";

import { supabase } from "@/integrations/supabase/client";
import type { Database } from "@/integrations/supabase/database.types";

type Dish = Database["public"]["Tables"]["dishes"]["Row"];
const FIELD = "block w-full rounded border border-foreground bg-background p-3";
const BUTTON = "min-h-11 rounded border border-foreground px-4";

export default function Home() {
  const [dishes, setDishes] = useState<Dish[] | null>(null); // null: still loading
  const [failed, setFailed] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [who, setWho] = useState("");
  const [said, setSaid] = useState("");
  const [wrong, setWrong] = useState("");

  const load = async () => {
    setFailed(false);
    if (!supabase) return setFailed(true);
    const { data, error } = await supabase.from("dishes").select("*").order("name");
    if (error) setFailed(true);
    else setDishes(data);
  };
  useEffect(() => {
    void load();
  }, []);

  const join = async () => {
    setWrong("");
    const { data, error } = supabase ? await supabase.auth.signUp({ email, password }) : { data: { user: null }, error: true };
    if (error || !data.user) return setWrong("Your account was not made. Please try again.");
    setWho(data.user.id);
  };
  const order = async (dish: Dish) => {
    if (!supabase) return;
    setWrong("");
    const { error } = await supabase.from("orders").insert({ owner_id: who, dish_id: dish.id });
    if (error) return setWrong("Your order was not saved. Please try again.");
    setSaid(`Thank you, we are making your ${dish.name}`);
  };

  return (
    <main className="mx-auto flex max-w-xl flex-col gap-4 p-6">
      <h1 className="text-3xl font-bold">Our kitchen</h1>
      {failed ? (
        <div role="alert">
          Could not load. Please try again. <button className={BUTTON} onClick={() => void load()}>Try again</button>
        </div>
      ) : !dishes ? (
        <p aria-busy="true">Loading</p>
      ) : !dishes.length ? (
        <p role="status">Nothing here yet</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {dishes.map((dish) => (
            <li key={dish.id}>
              <p>{`${dish.name} costs ${dish.price.toFixed(2)}`}</p>
              {who && <button className={BUTTON} onClick={() => void order(dish)}>Order {dish.name}</button>}
            </li>
          ))}
        </ul>
      )}
      <label>Email <input className={FIELD} type="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label>
      <label>Password <input className={FIELD} type="password" value={password} onChange={(event) => setPassword(event.target.value)} /></label>
      <button className={BUTTON} onClick={() => void join()}>Join</button>
      <p>{said}</p>
      {wrong && <p role="alert">{wrong}</p>}
    </main>
  );
}
"""
ORDER = datatest.DataTest(id="d1", name="A visitor orders a dish", covers=[], steps=[
    step("goto", "/"), step("expect_text", "Soup costs"), step("fill", "Email", "cara@example.com"), step("fill", "Password", "long-enough-1"), step("click", "Join"),
    step("click", "Order Soup"), step("expect_text", "Thank you"), step("expect_data", "orders", "added", "new")])
TODO = ("plan", {"steps": ["do it"], "criteria": [{"id": "c1", "text": "it works"}]})
DONE = [say("", ("check", {})), say("", ("complete", {"summary": "Your kitchen takes orders.", "criteria_met": ["c1"]}))]


def files(**texts):
    return [say("", TODO), *(say("", ("write", {"path": path, "content": text})) for path, text in texts.items()), *DONE]


@pytest.fixture
def models(monkeypatch):
    """Every model call is answered here. `wants` is what the Router makes of the next message."""
    asked = []

    def answer(task, schema, system, user, *rest, **more):
        asked.append((schema.__name__, system))
        if issubclass(schema, planner.Route):
            found = schema(kind=models.kind, needs_backend=models.kind == "new_site")
        elif schema is datatest.DataTests:
            found = datatest.DataTests(tests=[ORDER.model_copy(update={"covers": [line.removeprefix("- ") for line in user.splitlines() if line.endswith("(src/pages/Home.tsx)")]})])
        else:
            found = {planner.Spec: test_pipeline.SPEC.model_copy(update={"acceptance": [planner.Test(id="t1", name="The menu is there", steps=[
                         planner.Step(action="goto", path="/"), planner.Step(action="expect_text", text="Soup costs")])]}),
                     planner.BackendPlan: PLAN.model_copy(deep=True), qa.Review: qa.Review(), qa.Verdict: qa.Verdict(score=4)}[schema]
        return found, gateway.CallUsage()
    monkeypatch.setattr(gateway, "call_structured", answer)
    monkeypatch.setattr(gateway, "call_vision", answer)

    def builder(*script):
        model = ScriptedModel(*script)
        monkeypatch.setattr(gateway, "_agent_once", model)
        return model
    models.kind, models.asked, models.builder = "new_site", asked, builder
    return models


@pytest.fixture
def forge(tmp_path, library, live, monkeypatch):                                      # noqa: F811
    """FORGE as it runs, with its own settings, on throwaway folders. Signed in as its first user."""
    for (module, name), real in REAL.items():                                         # the other tests' stand-ins are not wanted here
        monkeypatch.setattr(module, name, real)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    for name, value in {"DB_PATH": tmp_path / "t.db", "RUNS": tmp_path / "runs", "SANDBOX": "local", "PREVIEW_DOMAIN": f"localhost:{port}"}.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(api.gateway, "key_problem", lambda: "")
    api.auth._recent.clear()
    server = uvicorn.Server(uvicorn.Config(preview.app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    until = time.monotonic() + 10
    while not server.started and time.monotonic() < until:
        time.sleep(0.05)
    client = TestClient(api.app)
    assert sign_up(client).status_code == 200
    yield client
    server.should_exit = True
    thread.join(10)
    for site in db.rows("SELECT id FROM projects"):
        previews.remove(site["id"])
        if (packages := settings.PROJECTS / site["id"] / "node_modules").is_symlink() or packages.is_junction():                              # the link only
            packages.unlink() if packages.is_symlink() else packages.rmdir()


@pytest.fixture
def browser():
    """A visitor's browser. What a page asks of the site's Supabase address is answered by the stand-in."""
    allow = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*", "access-control-expose-headers": "*"}

    def as_supabase(route):
        sent = route.request
        if sent.method == "OPTIONS":
            return route.fulfill(status=204, headers={**allow, "access-control-allow-headers": sent.headers.get("access-control-request-headers", "*")})
        at, known = urlsplit(sent.url), {k: v.replace("sb_publishable_owner", testdb.KEY) for k, v in sent.headers.items()}       # a project knows its own key
        status, headers, content = previews.answer(test_move.LIVE, sent.method, f"{at.path}?{at.query}" if at.query else at.path, known, sent.post_data_buffer or b"")
        return route.fulfill(status=status, headers={**headers, **allow}, body=content)
    with sync_playwright() as p:
        chromium = qa._launch(p)
        errors = []

        def visitor():
            context = chromium.new_context()
            context.route(f"https://{test_connect.REF}.supabase.co/**", as_supabase)
            page = context.new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            return page
        yield visitor
        chromium.close()
        assert errors == []


def press(page, name):
    page.get_by_role("button", name=name, exact=True).click()


def see(page, text):
    expect(page.get_by_text(text).first).to_be_visible(timeout=8000)


def order_soup(page, email):
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password").fill("visitor-pass-1")
    press(page, "Join")
    press(page, "Order Soup")
    see(page, "Thank you, we are making your Soup")


def set_price(page, price):
    press(page, "Dishes")
    press(page, "Open: Soup")
    page.get_by_label("Price").fill(price)
    press(page, "Save")
    see(page, "Saved.")


def last_run(project_id):
    return db.one("SELECT * FROM runs WHERE project_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1", project_id)


def work():
    """The queue, in a thread of its own as in FORGE: this test's browser already has this one."""
    with ThreadPoolExecutor(1) as pool:
        pool.submit(drain).result()


def told(project_id):
    """What the tools and checks of the last request answered, for a failed test."""
    return "\n".join(f"{e['kind']} {e['name']}: {json.dumps(e['payload'])[:1500]}" for e in db.events_of(last_run(project_id)["id"])
                     if e["kind"] in ("tool", "qa_round", "data_check", "review", "preview_database"))


def test_from_a_request_to_a_price_changed_on_the_live_site(forge, models, live, browser, monkeypatch):        # noqa: F811
    # A. built: the plan is approved, the database is written first, then the page, and every check passes the first time
    site = forge.post("/api/projects", json={"message": "A kitchen that takes orders", "questions": False}).json()["project"]["id"]
    work()
    assert last_run(site)["waiting"] == "plan", last_run(site)
    database = files(**{"supabase/migrations/20260101000000_kitchen.sql": TABLES, "supabase/content/20260101000000_kitchen.sql": ROWS, "supabase/seed.sql": SEED})
    script = models.builder(*database, *files(**{"src/pages/Home.tsx": HOME}))
    assert forge.post(f"/api/runs/{last_run(site)['id']}/plan", json={"approved": True}).status_code == 200
    work()
    run, events = last_run(site), db.events_of(last_run(site)["id"])
    assert run["status"] == "done" and not script.script, (run["failure"], told(site))
    assert [e["ok"] for e in events if e["kind"] in ("qa_round", "data_check", "review")] == [True] * 3, told(site)
    assert "does not work" not in run["summary"] and "Not tested" not in run["summary"]

    # B. the preview: a visitor orders, and the owner changes a price in the admin panel without a password
    address, root = settings.preview_url(site), settings.PROJECTS / site
    page = browser()
    page.goto(address)
    see(page, "Soup costs 4.50")
    order_soup(page, "try@example.com")
    assert page.locator("a[href*=admin]").count() == 0
    admin = browser()
    admin.goto(forge.post(f"/api/projects/{site}/admin").json()["url"])
    set_price(admin, "5.25")
    page.reload()
    see(page, "Soup costs 5.25")
    assert forge.post(f"/api/projects/{site}/publish").status_code == 409

    # C. live: one button, with the login the owner wants
    approve(forge, site)
    shown = card(forge, site)
    assert shown["sql"][-1]["rows"] == {"dishes": 2} and shown["login"] == "needed"
    done = forge.post(f"/api/projects/{site}/database/push", json={"approval": shown["approval"], **OWNER}).json()
    assert done.get("connected") and done["login"] == "set" and not done["pending"], done
    assert live.sql("SELECT name, price::text FROM public.dishes ORDER BY name") == [("Bread", "2.00"), ("Soup", "5.25")]
    assert live.sql("SELECT (SELECT count(*) FROM public.orders), (SELECT count(*) FROM auth.users)") == [(0, 1)]

    # D. the pages and the admin panel use the live database, with the owner's own login
    page.goto(address)
    see(page, "Soup costs 5.25")
    order_soup(page, "ann@example.com")
    assert live.sql("SELECT count(*) FROM public.orders") == [(1,)]
    page.goto(f"{address}/admin")                                                     # Ann is signed in here, and is no admin
    see(page, "this account is not an admin")
    admin = browser()
    admin.goto(f"{address}/admin")
    admin.get_by_label("Email").fill(OWNER["email"])
    admin.get_by_label("Password").fill(OWNER["password"])
    press(admin, "Sign in")
    press(admin, "Orders")
    expect(admin.get_by_role("button", name="Open: ")).to_have_count(1)
    set_price(admin, "6")
    page.goto(address)
    see(page, "Soup costs 6.00")

    # E. a change asked for in the chat waits for the owner, and then counts from what the owner set by hand
    models.kind = "edit"
    script = models.builder(*files(**{"supabase/content/20260301000000_dearer.sql": "UPDATE public.dishes SET price = price * 1.5 WHERE name = 'Soup';"}))
    forge.post(f"/api/projects/{site}/runs", json={"message": "Make the soup cost half as much again"})
    work()
    run = last_run(site)
    assert run["status"] == "done" and not script.script, (run["failure"], told(site))
    assert "it waits for you" in run["summary"] and json.loads(run["state"])["buttons"] == ["open_details"] and "does not work" not in run["summary"]
    page.reload()
    see(page, "Soup costs 6.00")
    assert "changes are waiting" in forge.post(f"/api/projects/{site}/publish").json()["detail"]
    done = forge.post(f"/api/projects/{site}/database/push", json={"approval": card(forge, site)["approval"]}).json()
    assert done.get("just_applied") == ["20260301000000_dearer_content.sql"], done
    page.reload()
    see(page, "Soup costs 9.00")

    # what is published is the build that visitors just used, with the live address in it and without the preview's
    def upload(project):
        code = "".join(f.read_text(encoding="utf-8") for f in (settings.PROJECTS / project / "dist").rglob("*.js"))
        assert f"https://{test_connect.REF}.supabase.co" in code and address not in code and OWNER["password"] not in code
        return "https://kitchen.pages.dev"
    monkeypatch.setattr(publish, "publish", upload)
    assert forge.post(f"/api/projects/{site}/publish").json()["published_url"] == "https://kitchen.pages.dev"
    assert OWNER["password"] not in json.dumps([db.rows(f"SELECT * FROM {t}") for t in ("runs", "events", "supabase_sites", "projects")], default=str)
    assert not [f for f in root.rglob("*") if "node_modules" not in f.parts and f.is_file() and OWNER["password"].encode() in f.read_bytes()]
