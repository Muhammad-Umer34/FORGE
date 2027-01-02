"""The admin page of a site (templates/admin, lib/backend/admin.py): what FORGE reads from the database for it, the link that opens it, and the page
itself: every list in a real browser on a real database. No model."""
import json
import socket
import threading
import time
from urllib.parse import urlsplit

import pytest
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

import test_api
import test_datatest                                                                 # noqa: F401  (finds PostgREST)
from lib import db, settings
from lib.agents import codemap, datatest, qa
from lib.api import preview
from lib.backend import admin, previews, testdb
from lib.backend.access_matrix import DataModel
from lib.sandbox.sandbox import TEMPLATE, LocalSandbox, SandboxError
from lib.verify import gate

pytestmark = pytest.mark.skipif(bool(testdb.problem()), reason=testdb.problem() or "no check database")
ID = "sadminpage"
HOST = {"host": f"p-{ID}.localhost:8100"}
KEY = {**HOST, "apikey": testdb.KEY}
studio = test_api.studio
ALL = "{select: allow, insert: allow, update: allow, delete: allow}"
READ = "anon: {select: allow}, owner: {select: allow}, other_user: {select: allow}"
MATRIX = f"""tables:
  - {{table: dishes, {READ}, admin: {ALL}}}
  - {{table: categories, {READ}, admin: {ALL}}}
  - {{table: hours, {READ}, admin: {{select: allow, update: allow}}}}
  - {{table: events, {READ}, admin: {ALL}}}
  - {{table: orders, owner: {{select: allow, insert: allow}}, admin: {{select: allow, insert: allow, update: allow}}}}
  - {{table: order_items, owner: {{select: allow, insert: allow}}, admin: {{select: allow}}}}
  - {{table: diaries, owner: {ALL}}}
"""
NAMES = ("dishes", "categories", "hours", "events", "orders", "order_items", "diaries")
MODEL = {"content": True, "tables": [{"name": n, "owner_column": "owner_id" if n in ("orders", "order_items", "diaries") else None} for n in NAMES]}
MINE = "owner_id uuid NOT NULL REFERENCES auth.users(id)"
TABLES = f"""
CREATE TYPE public.spice AS ENUM ('mild', 'very_hot');
CREATE TABLE IF NOT EXISTS public.categories (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL UNIQUE, sort_order integer NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS public.dishes (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL, category_id uuid NOT NULL REFERENCES public.categories(id)
  ON DELETE CASCADE, description text, price numeric(10,2) NOT NULL CHECK (price > 0), image_url text, is_available boolean NOT NULL DEFAULT true, spice public.spice,
  tags text[] NOT NULL DEFAULT '{{}}', info jsonb);
CREATE TABLE IF NOT EXISTS public.hours (day integer PRIMARY KEY, label text NOT NULL, opens time, closes time);
CREATE TABLE IF NOT EXISTS public.events (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, title varchar(80) NOT NULL, held_on date NOT NULL,
  starts_at timestamptz, note text DEFAULT 'Free entry');
CREATE TABLE IF NOT EXISTS public.orders (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), {MINE}, customer_name text NOT NULL,
  status text NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'on_the_way', 'done')), created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS public.order_items (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), {MINE}, order_id uuid NOT NULL REFERENCES public.orders(id),
  dish_id uuid NOT NULL REFERENCES public.dishes(id), quantity integer NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS public.diaries (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), {MINE}, body text);
""" + "".join(f"ALTER TABLE public.{n} ENABLE ROW LEVEL SECURITY;\n" for n in NAMES) + "".join(
    f"GRANT SELECT ON public.{n} TO anon; GRANT SELECT ON public.{n} TO authenticated; CREATE POLICY {n}_read ON public.{n} FOR SELECT USING (true);\n"
    for n in ("categories", "dishes", "hours", "events")) + "".join(
    f"GRANT SELECT, INSERT ON public.{n} TO authenticated; CREATE POLICY {n}_read ON public.{n} FOR SELECT TO authenticated USING (auth.uid() = owner_id);\n"
    f"CREATE POLICY {n}_add ON public.{n} FOR INSERT TO authenticated WITH CHECK (auth.uid() = owner_id);\n" for n in ("orders", "order_items", "diaries")) + """
GRANT UPDATE, DELETE ON public.diaries TO authenticated;
CREATE POLICY diaries_change ON public.diaries FOR UPDATE TO authenticated USING (auth.uid() = owner_id) WITH CHECK (auth.uid() = owner_id);
CREATE POLICY diaries_delete ON public.diaries FOR DELETE TO authenticated USING (auth.uid() = owner_id);
"""
ROWS = """INSERT INTO public.categories (name, sort_order) VALUES ('Hot', 1), ('Cold', 2);
INSERT INTO public.dishes (name, price, category_id) SELECT v.name, v.price, c.id FROM (VALUES ('Soup', 4.50, 'Hot'), ('Salad, 50% "big"', 6, 'Cold')) v(name, price, c)
  JOIN public.categories c ON c.name = v.c;
INSERT INTO public.hours VALUES (1, 'Monday', '09:00', '17:00'), (2, 'Sunday', NULL, NULL);
INSERT INTO public.events (title, held_on) SELECT 'Evening ' || n, date '2027-02-01' + n FROM generate_series(101, 160) n;
"""
A, B = "00000000-0000-0000-0000-00000000000a", "00000000-0000-0000-0000-00000000000b"
SEED = f"""INSERT INTO auth.users (id, email) VALUES ('{A}', 'a@example.test'), ('{B}', 'b@example.test');
INSERT INTO public.orders (owner_id, customer_name) VALUES ('{A}', 'Ann'), ('{B}', 'Ben');
INSERT INTO public.order_items (owner_id, order_id, dish_id) SELECT o.owner_id, o.id, d.id FROM public.orders o, public.dishes d WHERE d.name = 'Soup';
INSERT INTO public.diaries (owner_id, body) VALUES ('{A}', 'a'), ('{B}', 'b');"""
APP = """import { Link } from "react-router-dom";

export default function App() {
  return <main><h1>Shop</h1><Link to="/admin">For the owner</Link></main>;
}
"""


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """The site after FORGE's own check, which writes the admin page and builds the site."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    patch = pytest.MonkeyPatch()
    patch.setattr(settings, "PROJECTS", tmp_path_factory.mktemp("projects"))
    patch.setattr(settings, "PREVIEW_DOMAIN", f"localhost:{port}")
    box = LocalSandbox(ID, settings.PROJECTS / ID).create()
    box.overlay(TEMPLATE.with_name("supabase"))
    for rel, text in {"supabase/migrations/20260101000000_shop.sql": TABLES, "supabase/content/20260101000000_rows.sql": ROWS, "supabase/seed.sql": SEED,
                      "spec/access-matrix.yaml": MATRIX, "spec/data-model.json": DataModel.model_validate(MODEL).model_dump_json(), "src/App.tsx": APP}.items():
        box.write_file(rel, text)
    previews.remove(ID)                                                              # left by a run that was stopped
    box.database = previews.values(ID)
    try:
        result = gate.run_gate(box)
        assert result.ok, gate.report(result)
        previews.update(ID)
        box.port = port
        yield box
    finally:
        box.stop()
        previews.remove(ID)
        if (packages := box.root / "node_modules").is_symlink() or packages.is_junction():                                # the link only
            packages.unlink() if packages.is_symlink() else packages.rmdir()
        patch.undo()


@pytest.fixture
def site(studio, built, monkeypatch):
    monkeypatch.setattr(settings, "PROJECTS", built.root.parent)
    monkeypatch.setattr(settings, "PREVIEW_DOMAIN", f"localhost:{built.port}")
    for uid in ("u", "v"):
        db.run("INSERT INTO users (id, email, name, password_hash, is_team, created_at) VALUES (?, ?, 'U', 'x', 0, '')", uid, f"{uid}@example.com")
    db.run("INSERT INTO projects (id, user_id, name, built, created_at, updated_at) VALUES (?, 'u', 'Shop', 1, '', '')", ID)
    return TestClient(preview.app)


def tables(box):
    return {t["name"]: t for t in json.loads(box.read_file(admin.TABLES))}


def test_the_page_is_drawn_from_the_real_tables(built):
    found = tables(built)
    assert list(found) == ["dishes", "categories", "hours", "events", "orders", "order_items"]                      # a diary is nobody else's business
    dishes = {c["name"]: c for c in found["dishes"]["columns"]}
    assert {n: c["kind"] for n, c in dishes.items()} == {
        "id": "other", "name": "text", "category_id": "other", "description": "long", "price": "number", "image_url": "image", "is_available": "bool", "spice": "other",
        "tags": "list", "info": "json"}
    assert dishes["id"]["auto"] and dishes["category_id"]["ref"] == {"table": "categories", "column": "id"} and dishes["spice"]["options"] == ["mild", "very_hot"]
    assert (found["dishes"]["title"], found["dishes"]["hide"], found["categories"]["goes_too"]) == ("name", "is_available", ["dishes"])
    orders = {c["name"]: c for c in found["orders"]["columns"]}
    assert orders["owner_id"]["kind"] == "person" and orders["status"]["options"] == ["new", "on_the_way", "done"] and orders["status"]["default"] == "new"
    assert orders["created_at"]["auto"] and found["orders"]["order"][0] == ["created_at", False] and found["orders"]["ops"] == ["select", "insert", "update"]
    assert found["categories"]["order"][0] == ["sort_order", True] and found["order_items"]["ops"] == ["select"]


def test_nobody_but_forge_writes_it_and_translated_words_stay(built):
    before = {rel: built.read_file(rel) for rel in ("src/main.tsx", admin.TABLES, admin.WORDS, "src/admin/Admin.tsx")}
    for rel in before.keys() - {admin.WORDS}:
        with pytest.raises(SandboxError):
            built.write_file(rel, "x")
    words = json.loads(before[admin.WORDS])
    assert words["names"]["dishes.is_available"] == "Available" and words["names"]["orders.status.on_the_way"] == "On the way"
    assert not any("owner_id" in name or "diaries" in name for name in words["names"])
    try:
        built.write_file(admin.WORDS, json.dumps({"save": "Speichern", "add": 5, "mine": "x", "names": {"dishes": "Gerichte", "old": "x"}}))
        admin.write_page(built, list(tables(built).values()))
        now = json.loads(built.read_file(admin.WORDS))
        assert (now["save"], now["add"], now["names"]["dishes"], now["names"]["events"]) == ("Speichern", "Add", "Gerichte", "Events")
        assert "mine" not in now and "old" not in now["names"] and now.keys() == words.keys()
        built.write_file(admin.WORDS, "{broken")
        admin.write_page(built, list(tables(built).values()))
        assert built.read_file(admin.WORDS) == "{broken"                              # the type check tells the Builder
    finally:
        built.write_file(admin.WORDS, before[admin.WORDS])
    assert datatest.places(built) == ([], [])                                        # FORGE's own page is not the site's code
    assert not [rel for rel in codemap.read(built).files if rel.startswith("src/admin/")]


def test_a_site_with_nothing_to_manage_gets_no_page(tmp_path):
    box = LocalSandbox("sempty", tmp_path / "s")
    box.root.mkdir()
    box.git("init", "-q")
    admin.write_page(box, [])
    assert box.list_files() == [] and not admin.has_page(box.root)


def enter(site, link, host=None):
    code = link.split("#open=")[1]
    return site.post("/auth/v1/verify", headers={**KEY, **(host or {})}, json={"token_hash": code, "type": "magiclink"})


def test_the_link_is_the_owners_and_works_once(site, studio, built, monkeypatch):
    def as_(uid):
        monkeypatch.setattr(test_api.api.auth, "user_of", lambda cookie: uid and db.one("SELECT * FROM users WHERE id = ?", uid))
        return studio.post(f"/api/projects/{ID}/admin")
    assert as_(None).status_code == 401 and as_("v").status_code == 404
    link = as_("u").json()["url"]
    assert urlsplit(link).path == "/admin" and link.startswith(settings.preview_url(ID))
    assert studio.get(f"/api/projects/{ID}").json()["project"]["admin"] is True

    session = enter(site, link).json()
    me = {**KEY, "authorization": f"Bearer {session['access_token']}"}
    assert site.post("/rest/v1/rpc/am_i_admin", headers=me).json() is True
    assert enter(site, link).status_code == 403                                      # used
    assert site.post("/auth/v1/verify", headers=KEY, json={"type": "magiclink"}).status_code == 403
    assert site.post("/auth/v1/verify", headers=KEY, content=b"[1]").status_code == 403
    assert enter(site, as_("u").json()["url"]).json()["user"]["id"] == session["user"]["id"]                         # the same admin again

    link = as_("u").json()["url"]
    previews._links[link.split("#open=")[1]] = ("another", time.monotonic() + 99)
    assert enter(site, link).status_code == 403                                      # the code of another site
    monkeypatch.setattr(previews, "LINK_SECONDS", -1)
    assert enter(site, as_("u").json()["url"]).status_code == 403                    # too late

    visitor = site.post("/auth/v1/signup", headers=KEY, json={"email": "ann@example.com", "password": "long-enough"}).json()
    assert site.post("/rest/v1/rpc/am_i_admin", headers={**KEY, "authorization": f"Bearer {visitor['access_token']}"}).json() is False
    env = built.root / ".env.local"
    env.write_text("VITE_SUPABASE_URL=https://live.supabase.co\n", encoding="utf-8")
    try:
        assert as_("u").status_code == 409                                           # live: only the real login
    finally:
        env.unlink()


@pytest.fixture
def served(site, built):
    server = uvicorn.Server(uvicorn.Config(preview.app, host="127.0.0.1", port=built.port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    until = time.monotonic() + 10
    while not server.started and time.monotonic() < until:
        time.sleep(0.05)
    yield settings.preview_url(ID)
    server.should_exit = True
    thread.join(10)


def sql(query, *values):
    with previews._place(ID)[0].connect() as conn:
        found = conn.execute(query, values)
        rows = found.fetchall() if found.description else []
        conn.commit()
        return rows


@pytest.mark.skipif(not (TEMPLATE / "node_modules" / "vite").is_dir(), reason="no template packages")
def test_every_list_in_a_real_browser(served, built):
    with sync_playwright() as p:
        browser = qa._launch(p)
        page = browser.new_page(locale="en-GB", timezone_id="Asia/Karachi")
        page.set_default_timeout(8000)
        errors, questions = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: (questions.append(d.message), d.accept()))
        button = lambda name: page.get_by_role("button", name=name, exact=True)

        def see(text, role=None):
            expect(page.get_by_role(role, name=text) if role else page.get_by_text(text).first).to_be_visible()

        def healthy(where):
            page.add_script_tag(path=str(TEMPLATE / "node_modules" / "axe-core" / "axe.min.js"))
            bad = page.evaluate("async () => (await axe.run()).violations.filter(v => ['serious','critical'].includes(v.impact)).map(v => v.id + ' ' + v.nodes[0].html)")
            assert not bad, (where, bad)

        try:
            # a visitor: the sign-in, and no way in with a wrong password or as somebody who is no admin
            page.goto(served)
            assert "src/admin" not in page.content() and not [u for u in page.evaluate("performance.getEntriesByType('resource').map(r => r.name)") if "Admin-" in u]
            page.get_by_role("link", name="For the owner").click()
            see("This is the preview.")
            healthy("sign in")
            page.get_by_label("Email").fill("nobody@example.com")
            page.get_by_label("Password").fill("wrong-password")
            button("Sign in").click()
            see("The email or the password is not right.")
            sql("DELETE FROM auth.users WHERE email = 'cara@example.com'")
            TestClient(preview.app).post("/auth/v1/signup", headers={**KEY, "host": urlsplit(served).netloc}, json={"email": "cara@example.com", "password": "long-enough"})
            page.get_by_label("Email").fill("cara@example.com")
            page.get_by_label("Password").fill("long-enough")
            button("Sign in").click()
            see("this account is not an admin")
            button("Sign out").click()

            # the link signs in, and its code is gone from the address
            link = previews.open_admin(ID)
            page.goto("about:blank")
            page.goto(link)
            see("Dishes", "heading")
            assert "#" not in page.url
            see("Soup")
            expect(page.get_by_role("cell", name="Hot")).to_be_visible()                                              # the category by its name
            healthy("list")

            # dishes: search with signs that mean something to the database, add, change, hide
            page.get_by_label("Search").fill('50% "b')
            expect(page.get_by_text("Soup")).to_have_count(0)
            see('Salad, 50% "big"')
            page.get_by_label("Search").fill("a,b)(")
            see("Nothing found.")
            page.get_by_label("Search").fill("")
            button("Add").click()
            expect(page.get_by_label("Id")).to_have_count(0)
            expect(page.get_by_label("Available")).to_be_checked()
            page.get_by_label("Name").fill("Curry")
            page.get_by_label("Category").select_option(label="Hot")
            page.get_by_label("Price").fill("-1")
            page.get_by_label("Spice").select_option(label="Very hot")
            page.get_by_label("Tags").fill("red\n\nnew dish")
            page.get_by_label("Info").fill("{oops")
            healthy("form")
            button("Save").click()
            see('"Info" is not written correctly.')
            page.get_by_label("Info").fill('{"kcal": 500}')
            button("Save").click()
            see("One of the values is not allowed.")                                                                   # the price, and nothing typed is lost
            page.get_by_label("Price").fill("9.95")
            button("Save").click()
            see("Saved.")
            assert sql("SELECT price::text, spice::text, tags, info, is_available, description, image_url FROM dishes WHERE name = 'Curry'") == [
                ("9.95", "very_hot", ["red", "new dish"], {"kcal": 500}, True, None, None)]
            button("Open: Curry").click()
            expect(page.get_by_label("Tags")).to_have_value("red\nnew dish")
            sql("UPDATE dishes SET description = 'by somebody else' WHERE name = 'Curry'")
            page.get_by_label("Price").fill("10")
            page.get_by_label("Spice").select_option("")
            page.get_by_label("Available").uncheck()
            button("Save").click()
            see("Saved.")
            assert sql("SELECT price::text, spice, is_available, description FROM dishes WHERE name = 'Curry'") == [("10.00", None, False, "by somebody else")]
            button("Open: Curry").click()
            see("Curry", "heading")
            page.reload()                                                                                            # the address knows the row
            see("Curry", "heading")
            button("Delete").click()
            see("Deleted.")
            assert questions == ['Delete "Curry"? This cannot be undone.'] and not sql("SELECT 1 FROM dishes WHERE name = 'Curry'")

            # categories: no two with one name, and the question says what goes with it
            button("Categories").click()
            button("Add").click()
            page.get_by_label("Name").fill("Hot")
            button("Save").click()
            see("Something with the same value is there already.")
            page.get_by_label("Name").fill("Sweet")
            button("Save").click()
            see("Saved.")
            button("Open: Sweet").click()
            button("Delete").click()
            see("Deleted.")
            assert questions[-1].endswith("Deleted with it: Dishes.")

            # hours: change only; an empty time is no time
            button("Hours").click()
            expect(button("Add")).to_have_count(0)
            button("Open: Monday").click()
            expect(button("Delete")).to_have_count(0)
            expect(page.get_by_role("spinbutton", name="Day")).to_be_disabled()
            page.get_by_label("Opens").fill("10:30")
            page.get_by_label("Closes").fill("")
            button("Save").click()
            see("Saved.")
            assert sql("SELECT opens::text, closes FROM hours WHERE day = 1") == [("10:30:00", None)]

            # events: pages, dates, and a time that is the same moment after saving
            button("Events").click()
            see("1 to 50 of 60")
            button("Next").click()
            see("51 to 60 of 60")
            button("Add").click()
            expect(page.get_by_label("Note")).to_have_value("Free entry")
            page.get_by_label("Title").fill("Opening")
            page.get_by_label("Held on").fill("2027-03-01")
            page.get_by_label("Starts at").fill("2027-03-01T18:00")
            page.get_by_label("Note").fill("")
            button("Save").click()
            see("Saved.")
            assert sql("SELECT held_on::text, starts_at AT TIME ZONE 'UTC' = '2027-03-01 13:00', note FROM events WHERE title = 'Opening'") == [("2027-03-01", True, None)]
            page.get_by_label("Search").fill("Opening")
            button("Open: Opening").click()
            expect(page.get_by_label("Starts at")).to_have_value("2027-03-01T18:00")
            button("Delete").click()
            see("Deleted.")

            # orders: what a customer saved, with its items; the admin changes the status
            uid = sql("SELECT id FROM auth.users WHERE email = 'cara@example.com'")[0][0]
            order = sql("INSERT INTO orders (owner_id, customer_name) VALUES (%s, 'Cara') RETURNING id", uid)[0][0]
            sql("INSERT INTO order_items (owner_id, order_id, dish_id, quantity) SELECT %s, %s, id, 3 FROM dishes WHERE name = 'Soup'", uid, order)
            button("Orders").click()
            button("Open: Cara").click()
            see("Order items", "heading")
            expect(page.get_by_role("cell", name="Soup", exact=True)).to_be_visible()
            page.get_by_label("Status").select_option(label="On the way")
            button("Save").click()
            see("Saved.")
            expect(page.get_by_role("cell", name="On the way")).to_be_visible()
            button("Add").click()
            page.get_by_label("Customer name").fill("By phone")
            button("Save").click()
            see("Saved.")
            assert sql("SELECT status FROM orders o JOIN private.site_admins a ON a.user_id = o.owner_id WHERE customer_name = 'By phone'") == [("new",)]
            button("Order items").click()
            page.get_by_role("button", name="Open: Order items").click()
            expect(button("Save")).to_have_count(0)                                                                  # to look at only

            # a dish that was ordered: it cannot go, so it is hidden
            button("Dishes").click()
            button("Open: Soup").click()
            button("Delete").click()
            see("something else still uses it")
            button("Hide it instead").click()
            see("Hidden.")
            assert sql("SELECT is_available FROM dishes WHERE name = 'Soup'") == [(False,)]

            # a phone: nothing wider than the screen
            page.set_viewport_size({"width": 390, "height": 800})
            assert page.evaluate("document.documentElement.scrollWidth") <= 390
            at = button("Open: Soup").bounding_box()
            assert at["x"] + at["width"] <= 390                                                                      # no need to scroll the list sideways
            expect(page.get_by_role("cell", name="4.50", exact=True)).to_be_visible()
            page.screenshot(path=str(built.root / "phone.png"))
            page.set_viewport_size({"width": 1280, "height": 800})
            page.screenshot(path=str(built.root / "list.png"))
            button("Open: Soup").click()
            see("Soup", "heading")
            page.screenshot(path=str(built.root / "form.png"), full_page=True)

            # somebody who is taken off the list can do nothing more, and a used link says so
            sql("DELETE FROM private.site_admins")
            page.get_by_label("Price").fill("1")
            button("Save").click()
            see("you may not change it")
            page.reload()
            see("this account is not an admin")
            button("Sign out").click()
            page.goto("about:blank")
            page.goto(link)
            see("This link was used before or is too old.")
            assert sql("SELECT price::text FROM dishes WHERE name = 'Soup'") == [("4.50",)] and not errors
        finally:
            browser.close()
