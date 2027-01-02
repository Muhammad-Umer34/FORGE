"""Going live with a site that keeps its content in the database: the rows of the preview move, the owner gets a login for the admin page, and later
changes wait for approval. A second local PostgreSQL database with PostgREST plays the owner's Supabase; nothing leaves this computer. No model."""
import json
from types import SimpleNamespace

import httpx
import psycopg
import pytest

import test_api
import test_connect
from lib import db, settings
from lib.api import publish
from lib.backend import admin, connect, previews, provider, testdb
from lib.backend.access_matrix import allowed_ops, can_move, of_site
from lib.orchestrator import pipeline
from lib.queue import worker
from lib.sandbox.sandbox import LocalSandbox
from test_connect import approve, card
from test_content import MATRIX, MODEL
from test_datatest import library                                                    # noqa: F401  (also finds PostgREST)
from test_previews import project

pytestmark = pytest.mark.skipif(bool(testdb.problem()), reason=testdb.problem() or "no check database")
ID, LIVE = "stestmove", "stestlive"
ME = {"email": "owner@example.com", "password": "test-pass-2468"}
studio, supabase = test_api.studio, test_connect.supabase
# Everything that is hard to copy: rows that point at each other, a counter, a computed column, lists, JSON, quotes, and a person of the preview.
HARD = """
CREATE TABLE IF NOT EXISTS public.rooms (id int GENERATED ALWAYS AS IDENTITY PRIMARY KEY, name text NOT NULL, best int, tags text[] NOT NULL DEFAULT '{}',
  facts jsonb, price numeric(8,2), twice numeric GENERATED ALWAYS AS (price * 2) STORED, seen timestamptz, added_by uuid REFERENCES auth.users(id));
CREATE TABLE IF NOT EXISTS public.beds (id serial PRIMARY KEY, room int NOT NULL REFERENCES public.rooms(id), note text);
ALTER TABLE public.rooms ADD CONSTRAINT rooms_best FOREIGN KEY (best) REFERENCES public.beds(id);
ALTER TABLE public.rooms ENABLE ROW LEVEL SECURITY; ALTER TABLE public.beds ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON public.rooms TO anon, authenticated; GRANT SELECT ON public.beds TO anon, authenticated;
CREATE POLICY r ON public.rooms FOR SELECT USING (true); CREATE POLICY b ON public.beds FOR SELECT USING (true);
"""
HARD_ROWS = """INSERT INTO public.rooms (name, tags, facts, price, seen) VALUES ('O''Hara \\ "blue"', '{sea,"a, b"}', '{"wifi": true}', 80.5, '2026-05-01 10:00+02');
INSERT INTO public.rooms (name) VALUES ('Attic');
INSERT INTO public.beds (room, note) SELECT id, 'wide' FROM public.rooms;
UPDATE public.rooms SET best = (SELECT min(id) FROM public.beds) WHERE name = 'Attic';
"""


@pytest.fixture
def box(studio, monkeypatch):                                                             # noqa: F811
    found = LocalSandbox(ID, settings.PROJECTS / ID)
    found.root.mkdir(parents=True)
    found.git("init", "-q")
    project(found)
    all_admin = "{select: allow, insert: allow, update: allow, delete: allow}"
    found.write_file("spec/access-matrix.yaml", MATRIX + "".join(
        f"  - {{table: {t}, anon: {{select: allow}}, owner: {{select: allow}}, other_user: {{select: allow}}, admin: {all_admin}}}\n" for t in ("rooms", "beds")))
    found.write_file("spec/data-model.json", json.dumps({**MODEL, "tables": [*MODEL["tables"], {"name": "rooms"}, {"name": "beds"}]}))
    found.write_file("supabase/migrations/20260102000000_rooms.sql", HARD)
    found.write_file("supabase/content/20260102000000_rooms.sql", HARD_ROWS)
    for path in found.root.glob(f"supabase/migrations/*{admin.END}"):
        path.unlink()
    admin.write(found)
    monkeypatch.setattr(admin, "has_page", lambda root: True)
    monkeypatch.setattr(test_api.api.auth, "user_of", lambda cookie: db.one("SELECT * FROM users WHERE id = 'u'"))
    previews.update(ID)
    yield found
    previews.remove(ID)


@pytest.fixture
def live(supabase, monkeypatch):                                                          # noqa: F811
    """The pretend Supabase of test_connect, with a real database behind its SQL calls and behind the site's own address."""
    previews.remove(LIVE)
    place = previews._place(LIVE)[0]
    place.create()
    with place.connect() as conn:
        conn.execute(previews._OWN)
        conn.execute(f"INSERT INTO forge.secret VALUES ('{'live' * 10}')")
        conn.commit()
    out = SimpleNamespace(fake=supabase, queries=[], broken=False)

    def run(query):
        try:
            with place.connect() as conn:
                conn.execute(query)
                conn.commit()
        except psycopg.Error as error:
            return httpx.Response(400, json={"message": str(error)})
        return None

    def answer(request):
        path = request.url.path
        if request.url.host == f"{test_connect.REF}.supabase.co":
            status, headers, content = previews.answer(LIVE, request.method, request.url.raw_path.decode(), dict(request.headers), request.content)
            return httpx.Response(status, headers=headers, content=content)
        body = json.loads(request.content) if request.content and "json" in request.headers.get("content-type", "") else {}
        if path.endswith("/database/query"):
            out.queries.append(body["query"])
            return httpx.Response(500, json={}) if out.broken else run(body["query"]) or httpx.Response(201, json=[])
        if path.endswith("/database/migrations") and request.method == "POST":
            previews._stop(LIVE)                                                          # PostgREST reads the tables when it starts
            if refused := run(body["query"]):
                return refused
        return supabase(request)

    web = httpx.Client(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(connect.httpx, "request", web.request)
    monkeypatch.setattr(connect.httpx, "post", web.post)

    def rows(query, where=place):
        with where.connect() as conn:
            found = conn.execute(query)
            conn.commit()
            return found.fetchall() if found.description else []
    out.sql, out.preview = rows, lambda query: rows(query, previews._place(ID)[0])
    yield out
    previews.remove(LIVE)


def push(studio, approval, **login):                                                      # noqa: F811
    return studio.post(f"/api/projects/{ID}/database/push", json={"approval": approval, **login})


def is_admin(who) -> bool:
    session = connect.httpx.post(f"https://{test_connect.REF}.supabase.co/auth/v1/token?grant_type=password", json=who, headers={"apikey": "k"}).json()
    return bool(session.get("access_token")) and connect.httpx.post(
        f"https://{test_connect.REF}.supabase.co/rest/v1/rpc/am_i_admin", json={},
        headers={"apikey": "k", "Authorization": f"Bearer {session['access_token']}"}).json() is True


def test_what_the_owner_sees_in_the_preview_is_what_goes_live(studio, box, live, monkeypatch):  # noqa: F811
    person = "00000000-0000-0000-0000-00000000000c"
    live.preview("UPDATE public.dishes SET name = 'Our soup' WHERE name = 'Soup'")
    live.preview(f"INSERT INTO auth.users (id, email) VALUES ('{person}', 'try@example.com')")
    live.preview(f"INSERT INTO public.orders (owner_id, dish_id) SELECT '{person}', id FROM public.dishes")
    live.preview(f"UPDATE public.rooms SET added_by = '{person}'")
    approve(studio, ID)
    seen = card(studio, ID)
    assert not seen["problem"] and seen["trial"] and seen["login"] == "needed" and seen["can_push"]
    assert seen["pending"][-1] == connect.STARTING and not [n for n in seen["pending"] if "content" in n]
    assert seen["sql"][-1]["rows"] == {"dishes": 2, "rooms": 2, "beds": 2} and card(studio, ID)["approval"] == seen["approval"]

    # nothing is made before there is a good login, and a preview that changed since then must be looked at again
    for login in ({}, {**ME, "password": "short"}, {**ME, "email": "me"}, {**ME, "password": "x" * 73}):
        assert push(studio, seen["approval"], **login).status_code == 400
    live.preview("UPDATE public.dishes SET name = 'Our bread' WHERE name = 'Bread'")
    assert "not the ones you were shown" in push(studio, seen["approval"], **ME).json()["detail"] and not live.fake.projects

    done = push(studio, card(studio, ID)["approval"], **ME).json()
    assert done["connected"] and not done["pending"] and not done["trial"] and done["login"] == "set" and not done["login_problem"], done
    assert live.sql("SELECT name FROM public.dishes ORDER BY name") == [("Our bread",), ("Our soup",)]
    same = "SELECT to_jsonb(r) - 'added_by' FROM public.{} r ORDER BY id"
    assert all(live.sql(same.format(t)) == live.preview(same.format(t)) for t in ("dishes", "rooms", "beds"))
    assert live.sql("SELECT count(added_by), (SELECT count(*) FROM public.orders) FROM public.rooms") == [(0, 0)]
    assert live.sql("SELECT email FROM auth.users") == [(ME["email"],)]
    assert live.sql("INSERT INTO public.rooms (name) VALUES ('New') RETURNING id") == [(3,)]
    assert live.sql("INSERT INTO public.beds (room) VALUES (3) RETURNING id") == [(3,)]
    assert is_admin(ME)
    kept = json.dumps([live.fake.sent, live.queries, [db.rows(f"SELECT * FROM {t}") for t in ("supabase_sites", "supabase_links", "events", "runs")]], default=str)
    assert ME["password"] not in kept

    # later: a new price asked for in the chat waits, counts from what the owner set by hand, and nothing is sent twice
    monkeypatch.setattr(publish, "publish", lambda project: "https://site.pages.dev")
    box.write_file("supabase/content/20260301000000_price.sql", "UPDATE public.rooms SET price = price * 2 WHERE name = 'Attic';")
    live.sql("UPDATE public.rooms SET price = 10 WHERE name = 'Attic'")
    assert card(studio, ID)["pending"] == ["20260301000000_price_content.sql"]
    assert "changes are waiting" in studio.post(f"/api/projects/{ID}/publish").json()["detail"]
    later = push(studio, card(studio, ID)["approval"]).json()
    assert later["just_applied"] == ["20260301000000_price_content.sql"] and not later["pending"]
    assert live.sql("SELECT price FROM public.rooms WHERE name = 'Attic'")[0][0] == 20 and live.sql("SELECT count(*) FROM public.dishes") == [(2,)]
    assert studio.post(f"/api/projects/{ID}/publish").json()["published_url"] == "https://site.pages.dev"
    studio.post("/api/supabase/disconnect")
    assert "could not check" in studio.post(f"/api/projects/{ID}/publish").json()["detail"]


def test_the_login_can_be_made_later_and_replaced_and_is_nobody_elses(studio, box, live):  # noqa: F811
    approve(studio, ID)
    live.broken = True                                                                    # the last step fails: the database is live all the same
    done = push(studio, card(studio, ID)["approval"], **ME).json()
    assert done["connected"] and done["login"] == "needed" and "there is no login for the admin panel yet" in done["login_problem"]
    live.broken = False

    def save(**login):
        test_api.api.auth._recent.clear()
        return studio.post(f"/api/projects/{ID}/database/admin", json=login)
    assert save(**ME).json()["login"] == "set" and is_admin(ME)
    forgot = {**ME, "password": "another-pass-1"}
    assert save(**forgot).json()["login"] == "set" and is_admin(forgot) and not is_admin(ME)

    visitor = {"email": "ann@example.com", "password": "visitor-pass"}
    connect.httpx.post(f"https://{test_connect.REF}.supabase.co/auth/v1/signup", json=visitor, headers={"apikey": "k"})
    taken = save(email=visitor["email"], password="guess-pass-1")
    assert taken.status_code == 409 and "another password" in taken.json()["detail"] and not is_admin(visitor) and is_admin(forgot)
    other = {"email": "new@example.com", "password": "third-pass-1"}
    assert save(**other).status_code == 200 and is_admin(other) and not is_admin(forgot)   # one login: the old one is off the list

    test_api.api.auth._recent.clear()
    bad = [studio.post(f"/api/projects/{ID}/database/admin", json={"email": "x", "password": "y"}).status_code for _ in range(6)]
    assert bad == [409] * 5 + [429]


def test_nothing_is_sent_when_the_rows_would_not_fit_or_the_preview_is_behind(studio, box, live):  # noqa: F811
    approve(studio, ID)
    live.preview("ALTER TABLE public.dishes DROP CONSTRAINT dishes_pkey CASCADE; INSERT INTO public.dishes SELECT * FROM public.dishes")
    refused = push(studio, card(studio, ID)["approval"], **ME)
    assert refused.status_code == 409 and "rows do not fit" in refused.json()["detail"] and not live.fake.projects
    with pytest.raises(psycopg.OperationalError), provider.LocalPostgres(f"{ID}_m").connect():
        pass                                                                              # the place they were tried in is gone
    box.write_file("supabase/content/20260301000000_more.sql", "INSERT INTO public.dishes (name) VALUES ('Tea');")
    behind = card(studio, ID)
    assert "not up to date" in behind["problem"] and not behind["can_push"]


def test_a_try_that_broke_off_never_sends_the_rows_twice(studio, box, live):              # noqa: F811
    approve(studio, ID)
    assert push(studio, card(studio, ID)["approval"], **ME).json()["connected"]
    (box.root / ".env.local").unlink()                                                    # stopped before the site got its address
    late = card(studio, ID)
    assert late["trial"] and late["pending"] == [] and late["can_push"]
    assert push(studio, late["approval"]).json()["connected"] and live.sql("SELECT count(*) FROM public.dishes") == [(2,)]


def old_form(box, old: bool) -> None:
    box.write_file("spec/data-model.json", json.dumps({**json.loads(box.read_file("spec/data-model.json")), "content": not old}))


@pytest.mark.parametrize("by_hand", [False, True])
def test_a_site_that_was_live_before_gets_its_content_only_in_empty_tables(studio, box, live, by_hand):  # noqa: F811
    approve(studio, ID)
    old_form(box, True)
    before = card(studio, ID)
    assert before["can_move"] and before["login"] == "" and not any("content" in p or p == connect.STARTING for p in before["pending"])
    assert push(studio, before["approval"]).json()["connected"] and live.sql("SELECT count(*) FROM public.dishes") == [(0,)]
    if by_hand:
        live.sql("INSERT INTO public.dishes (name) VALUES ('Mine')")

    old_form(box, False)                                                                  # the content was moved
    now = card(studio, ID)
    assert now["pending"] == [connect.STARTING] and "Only if these tables are still empty: dishes, rooms, beds" in now["sql"][0]["sql"] and not now["can_move"]
    assert push(studio, now["approval"], **ME).json()["login"] == "set"
    assert live.sql("SELECT (SELECT count(*) FROM public.dishes), (SELECT count(*) FROM public.rooms)") == [(1, 0) if by_hand else (2, 2)]
    assert card(studio, ID)["pending"] == []
    box.write_file("supabase/content/20260301000000_more.sql", "INSERT INTO public.dishes (name) VALUES ('Tea');")
    assert card(studio, ID)["pending"] == ["20260301000000_more_content.sql"]              # later changes go one by one, as on every site


def test_moving_the_content_is_one_change_that_is_put_back_when_it_fails(studio, box, monkeypatch):  # noqa: F811
    assert studio.post(f"/api/projects/{ID}/database/move").status_code == 409             # it is there already
    old_form(box, True)
    box.write_file("spec/access-matrix.yaml", MATRIX.replace("delete: allow", "delete: deny", 1))
    first, plan = box.commit("old"), box.read_file("spec/access-matrix.yaml")
    monkeypatch.setattr(test_api.api.gateway, "key_problem", lambda: "")
    monkeypatch.setattr(worker, "open_sandbox", lambda kind, project: box)
    monkeypatch.setattr(box, "exec", lambda command, timeout=0: SimpleNamespace(ok=True, seconds=0, output=""))
    seen = {}

    def breaks(state, context, save):
        state.update(pipeline.move_content(state, context), next="build")
        save(state)
        matrix, model = of_site(box.root)
        seen.update(content=model.content, admin=allowed_ops(matrix.tables[0], "admin"), orders=allowed_ops(matrix.tables[1], "admin"))
        box.write_file("src/App.tsx", "broken")
        box.commit("half")
        raise RuntimeError("the model is away")
    monkeypatch.setattr(worker, "advance", breaks)
    run = studio.post(f"/api/projects/{ID}/database/move").json()
    test_api.drain()
    state = json.loads(db.one("SELECT state FROM runs WHERE id = ?", run["id"])["state"])
    assert seen == {"content": True, "admin": ["select", "insert", "update", "delete"], "orders": ["select", "update"]}
    assert state["base"] == first and db.one("SELECT status FROM runs WHERE id = ?", run["id"])["status"] == "failed"
    assert box.read_file("spec/access-matrix.yaml") == plan and not box.path("src/App.tsx").exists() and can_move(box.root)
    assert pipeline.go_on(state) == {"message": run["message"], "move": True, "next": "move_content"}     # "Try again" does the same again


def test_a_changed_list_says_where_it_is_or_that_it_waits(box):
    first = box.commit("first")
    state = {"kind": "edit", "base": first, "summary": "The soup costs 9 now."}
    assert worker._what_next(state, box) is state
    box.write_file("supabase/content/20260301000000_price.sql", "UPDATE public.rooms SET price = 9 WHERE name = 'Attic';")
    box.commit("price")
    assert worker._what_next(state, box) == {**state, "buttons": ["open_admin"]}
    (box.root / ".env.local").write_text("VITE_SUPABASE_URL=x\n", encoding="utf-8")
    after = worker._what_next(state, box)
    assert after["buttons"] == ["open_details"] and "it waits for you" in after["summary"]


def test_an_older_database_of_forge_gets_the_new_columns(tmp_path, monkeypatch):
    import sqlite3
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as old:
        old.execute("CREATE TABLE supabase_sites (project_id TEXT PRIMARY KEY, ref TEXT NOT NULL, key TEXT NOT NULL DEFAULT '', configured INTEGER NOT NULL DEFAULT 0)")
        old.execute("INSERT INTO supabase_sites VALUES ('p', 'r', 'k', 1)")
    old.close()
    monkeypatch.setattr(settings, "DB_PATH", path)
    row = db.one("SELECT * FROM supabase_sites")
    assert row["covered"] == "[]" and row["admin"] == 0
