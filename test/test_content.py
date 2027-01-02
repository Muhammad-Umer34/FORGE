"""A site that starts with rows: which tables they go in, what the files may hold, and the admin rules FORGE writes. Real Postgres."""
import psycopg
import pytest

from lib.agents import datatest, planner, prompts
from lib.backend import access_matrix, admin, provider, sql_safety
from lib.backend.access_matrix import DataModel, load_matrix
from lib.backend.prompts import ADMIN_PAGE_RULES
from lib.sandbox.sandbox import LocalSandbox
from lib.verify import gate

needs_db = pytest.mark.skipif(bool(provider.available()), reason=provider.available() or "no check database")
ALL = "{select: allow, insert: allow, update: allow, delete: allow}"
MATRIX = f"""tables:
  - {{table: dishes, anon: {{select: allow}}, owner: {{select: allow}}, other_user: {{select: allow}}, admin: {ALL}}}
  - {{table: orders, owner: {{select: allow, insert: allow}}, admin: {{select: allow, update: allow}}}}
  - {{table: diaries, owner: {ALL}}}
"""
MODEL = {"content": True, "tables": [{"name": "dishes"}, {"name": "orders", "owner_column": "owner_id"}, {"name": "diaries", "owner_column": "owner_id"}]}
TABLES = """
CREATE TABLE IF NOT EXISTS public.dishes (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL);
CREATE TABLE IF NOT EXISTS public.orders (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES auth.users(id),
  dish_id uuid NOT NULL REFERENCES public.dishes(id), status text NOT NULL DEFAULT 'new');
CREATE TABLE IF NOT EXISTS public.diaries (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES auth.users(id), body text);
ALTER TABLE public.dishes ENABLE ROW LEVEL SECURITY; ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY; ALTER TABLE public.diaries ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON public.dishes TO anon; GRANT SELECT ON public.dishes TO authenticated; GRANT SELECT, INSERT ON public.orders TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.diaries TO authenticated;
CREATE POLICY dishes_read ON public.dishes FOR SELECT USING (true);
CREATE POLICY orders_read ON public.orders FOR SELECT TO authenticated USING (auth.uid() = owner_id);
CREATE POLICY orders_add ON public.orders FOR INSERT TO authenticated WITH CHECK (auth.uid() = owner_id);
CREATE POLICY diaries_read ON public.diaries FOR SELECT TO authenticated USING (auth.uid() = owner_id);
CREATE POLICY diaries_add ON public.diaries FOR INSERT TO authenticated WITH CHECK (auth.uid() = owner_id);
CREATE POLICY diaries_change ON public.diaries FOR UPDATE TO authenticated USING (auth.uid() = owner_id) WITH CHECK (auth.uid() = owner_id);
CREATE POLICY diaries_delete ON public.diaries FOR DELETE TO authenticated USING (auth.uid() = owner_id);
"""
ROWS = "INSERT INTO public.dishes (name) VALUES ('Soup'), ('Bread');\n"
A, B = "00000000-0000-0000-0000-00000000000a", "00000000-0000-0000-0000-00000000000b"
SEED = f"""INSERT INTO auth.users (id, email) VALUES ('{A}', 'a@example.test'), ('{B}', 'b@example.test');
INSERT INTO public.orders (owner_id, dish_id) SELECT u.id, d.id FROM auth.users u, public.dishes d;
INSERT INTO public.diaries (owner_id, body) VALUES ('{A}', 'a'), ('{B}', 'b');"""
TABLES_FILE, ROWS_FILE = "supabase/migrations/20260101000000_shop.sql", "supabase/content/20260101000000_dishes.sql"


@pytest.fixture
def box(tmp_path):
    found = LocalSandbox("content", tmp_path / "site")
    found.root.mkdir(parents=True)
    found.git("init", "-q")
    for rel, text in {TABLES_FILE: TABLES, ROWS_FILE: ROWS, "supabase/seed.sql": SEED, "spec/access-matrix.yaml": MATRIX,
                      "spec/data-model.json": DataModel.model_validate(MODEL).model_dump_json()}.items():
        found.write_file(rel, text)
    return found


def check(box):
    admin.write(box)
    assert gate.migration_issues(box) == [] and gate.content_issues(box) == []
    return provider.check_project(box.root, "test_content")


def admin_files(box):
    return sorted(rel for rel in box.list_files() if rel.endswith(admin.END))


def test_the_access_rules_decide_which_tables_start_with_rows():
    found = load_matrix(MATRIX + "  - {table: posts, anon: {select: allow}, owner: {select: allow, insert: allow}, other_user: {select: allow}}\n"
                        "  - {table: lessons, owner: {select: allow}, other_user: {select: allow}, admin: {insert: allow}}\n"
                        "  - {table: messages, anon: {insert: allow}, admin: {select: allow}}\n")
    assert access_matrix.content_tables(found) == ["dishes", "lessons"]            # posts are the visitors' own, messages nobody reads


def test_a_content_table_may_not_need_a_person(box, monkeypatch):
    matrix, model = load_matrix(MATRIX), DataModel.model_validate(MODEL)
    assert access_matrix.check_against_model(matrix, model) == []
    model.tables[0].owner_column = "owner_id"
    assert "must be there before anybody signs up" in access_matrix.check_against_model(matrix, model)[0]
    model.content = False                                                          # a site from before is left alone
    assert access_matrix.check_against_model(matrix, model) == []

    asked, answers = [], [model, DataModel.model_validate(MODEL)]
    monkeypatch.setattr(planner.gateway, "call_structured", lambda task, schema, system, user, budget=None: (
        asked.append((system, user)) or planner.BackendPlan(data_model=answers.pop(0), access=matrix), None))
    planner.write_backend_plan(box, "A restaurant", content=True)
    assert "must be there before anybody signs up" in asked[1][1] and prompts.PLANNER_CONTENT in asked[0][0]
    assert access_matrix.filled(box.root) == ["dishes"]
    answers[:] = [DataModel.model_validate(MODEL)]
    planner.write_backend_plan(box, "A restaurant")                                # switched off: as before, whatever the model answers
    assert access_matrix.filled(box.root) == [] and prompts.PLANNER_CONTENT not in asked[-1][0]


def test_content_files_change_rows_and_nothing_else(box):
    ok = "-- the menu; all of it\nINSERT INTO public.dishes (name) VALUES ('Soup; hot');\nUPDATE public.dishes SET name = 'x' WHERE name = 'y';"
    assert sql_safety.content_rule_problems("20260101000001_menu.sql", ok) == []
    for bad in ("CREATE TABLE IF NOT EXISTS t (id int);", "GRANT SELECT ON dishes TO anon;", "DO $$ BEGIN DELETE FROM dishes WHERE true; END $$;",
                "UPDATE dishes SET name = 'x';", "DELETE FROM dishes;", "SELECT 1;"):
        assert len(sql_safety.content_rule_problems("20260101000001_menu.sql", bad)) == 1, bad
    assert sql_safety.content_rule_problems("menu.sql", ok)
    assert gate.content_issues(box) == []
    box.commit("first")
    box.write_file(ROWS_FILE, ROWS.replace("Soup", "Stew"))
    assert "already saved" in gate.content_issues(box)[0].message


@needs_db
def test_a_right_site_passes_and_the_admin_can_do_what_the_matrix_says(box):
    assert check(box)[:2] == ([], [])
    text = box.read_file(admin_files(box)[0])
    assert 'ON public."orders" FOR UPDATE' in text and 'ON public."orders" FOR DELETE' not in text and "diaries" not in text
    assert "Soup" in provider.query_project(box.root, "test_content", "select name from dishes")


@needs_db
@pytest.mark.parametrize("rel, old, new, says", [
    (ROWS_FILE, ROWS, "-- later\n", "'dishes' holds what the site's owner writes, and it starts empty"),
    (ROWS_FILE, ROWS, ROWS + "INSERT INTO auth.users (email) VALUES ('boss@example.test');", "makes user accounts"),
    (TABLES_FILE, "dish_id uuid NOT NULL", "dish_id uuid", "'orders' is filled by the site's visitors"),
    (ROWS_FILE, "(name)", "(title)", "the database refused 20260101000000_dishes.sql (content)"),
])
def test_wrong_starting_rows_are_found(box, rel, old, new, says):
    box.write_file(rel, box.read_file(rel).replace(old, new))
    if "'orders'" in says:
        box.write_file(TABLES_FILE, box.read_file(TABLES_FILE).replace("owner_id uuid NOT NULL", "owner_id uuid"))
        box.write_file(ROWS_FILE, ROWS + "INSERT INTO public.orders (status) VALUES ('made up');")
    assert any(says in line for line in check(box).problems)


@needs_db
def test_admin_rules_that_do_not_follow_the_matrix_are_caught(box):
    admin.write(box)
    [rel] = admin_files(box)
    right = box.read_file(rel)
    box.write_file(rel, right.replace('CREATE POLICY forge_admin_update ON public."orders"', '-- '))
    assert provider.check_project(box.root, "test_content").access == ["orders: an admin could not change other people's rows (expected allow; the API said: no row was touched)"]
    box.write_file(rel, right + 'GRANT DELETE ON public.orders TO authenticated; CREATE POLICY x ON public.orders FOR DELETE TO authenticated USING (private.is_admin());')
    assert provider.check_project(box.root, "test_content").access == ["orders: an admin could delete other people's rows (expected deny)"]


@needs_db
def test_nobody_makes_themselves_admin_and_a_removed_admin_is_none(box):
    admin.write(box)
    db = provider.LocalPostgres("test_admins")
    db.reset()
    try:
        assert db.apply_migrations(provider.site_files(box.root), SEED) == []

        def act(who, query, role="authenticated"):
            """What `who` gets, as the site's API would run it; None when the database refuses."""
            with db.connect() as conn:
                conn.execute("SELECT set_config('request.jwt.claims', %s, false)", (f'{{"sub": "{who}", "role": "{role}"}}' if who else '{"role": "anon"}',))
                conn.execute(f"SET ROLE {role}")
                try:
                    done = conn.execute(query)
                    conn.commit()
                    return done.fetchall()[0][0] if done.description else done.rowcount
                except psycopg.errors.InsufficientPrivilege:
                    return None

        def owner(query):
            with db.connect() as conn:
                conn.execute(query)
                conn.commit()
        change = "UPDATE public.dishes SET name = name || '!'"
        join = f"INSERT INTO private.site_admins (user_id) VALUES ('{B}')"
        assert act(B, join) is None and act(B, "SELECT count(*) FROM private.site_admins") is None and act(B, "SELECT am_i_admin()") is False
        assert act("", "SELECT am_i_admin()", "anon") is None and act(B, change) == 0
        owner(f"INSERT INTO private.site_admins (user_id) VALUES ('{A}')")
        assert act(A, "SELECT am_i_admin()") is True and act(A, change) == 2 and act(A, "SELECT count(*) FROM public.orders") == 4
        assert act(A, join) is None and act(A, "SELECT count(*) FROM public.diaries") == 1                   # private things stay private
        owner("DELETE FROM private.site_admins")
        assert act(A, change) == 0 and act(A, "SELECT count(*) FROM public.orders") == 2
    finally:
        db.stop()


@needs_db
def test_the_admin_file_follows_the_site_and_a_saved_one_is_kept(box):
    admin.write(box)
    [first] = admin_files(box)
    box.write_file("supabase/migrations/20260102000000_note.sql", "ALTER TABLE public.dishes ADD COLUMN IF NOT EXISTS note text;")
    admin.write(box)
    assert admin_files(box) == ["supabase/migrations/20260102000001_site_admin.sql"]              # a draft is written again, after the newest table
    box.commit("first")
    saved = box.read_file(admin_files(box)[0])
    admin.write(box)
    assert len(admin_files(box)) == 1
    box.write_file("supabase/migrations/20260103000000_hours.sql", "CREATE TABLE IF NOT EXISTS public.hours (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), "
                   "day text);\nALTER TABLE public.hours ENABLE ROW LEVEL SECURITY;\nGRANT SELECT ON public.hours TO anon, authenticated;\n"
                   "CREATE POLICY hours_read ON public.hours FOR SELECT USING (true);")
    box.write_file("supabase/content/20260103000001_hours.sql", "INSERT INTO public.hours (day) VALUES ('Monday');")
    box.write_file("spec/access-matrix.yaml", MATRIX + f"  - {{table: hours, anon: {{select: allow}}, owner: {{select: allow}}, other_user: {{select: allow}}, admin: {ALL}}}\n")
    assert check(box)[:2] == ([], [])
    assert box.read_file(admin_files(box)[0]) == saved and "hours" in box.read_file(admin_files(box)[1]) and "dishes" not in box.read_file(admin_files(box)[1])


def test_an_older_site_gets_no_admin_file(box):
    box.write_file("spec/data-model.json", DataModel.model_validate({**MODEL, "content": False}).model_dump_json())
    admin.write(box)
    assert admin_files(box) == []


def test_a_data_test_cannot_hide_a_missing_starting_row():
    test = datatest.DataTest(id="d1", name="x", covers=["read dishes"], steps=[datatest.DataStep(action="goto", path="/")],
                             given=[datatest.GivenRow(table="dishes", row="{}"), datatest.GivenRow(table="orders", row="{}")])
    assert datatest._usable(test, ["read dishes"], ["dishes", "orders"], ["dishes"]) and [g.table for g in test.given] == ["orders"]


def test_the_agents_know_the_habit_about_the_admin_link():
    for text in (prompts.PLANNER_SPEC, prompts.BUILDER):
        assert prompts.ADMIN_LINK in text
    assert "not a fixed rule" in prompts.ADMIN_LINK and "An admin page that no menu links to is right" in prompts.REVIEWER


def test_the_agents_leave_the_admin_page_to_forge(monkeypatch):
    asked = []
    def answer(task, schema, system, user, budget=None):
        asked.append(user)
        raise planner.gateway.ModelCallError("enough")
    monkeypatch.setattr(planner.gateway, "call_structured", answer)
    for ready in (True, False):
        with pytest.raises(planner.gateway.ModelCallError):
            planner.write_plan("A restaurant", has_database=True, admin_page=ready)
    assert prompts.ADMIN_READY in asked[0] and prompts.ADMIN_READY not in asked[1]
    assert prompts.ADMIN_READY in ADMIN_PAGE_RULES and "words.json" in ADMIN_PAGE_RULES
