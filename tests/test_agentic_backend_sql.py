"""Destructive SQL, the migration file rules, and the append-only rule for old migrations."""
import pytest

from agents.agentic.backend.sql_safety import changed_old_migrations, destructive_findings, migration_rule_problems

GOOD = """
-- notes: one row per note. We never DROP TABLE here.
create table if not exists public.notes (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users (id) on delete cascade,
  body text not null default 'delete from nothing; truncate'
);
alter table public.notes enable row level security;
create policy "notes_select_own" on public.notes for select using (auth.uid() = owner_id);
create policy "notes_update_own" on public.notes for update using (auth.uid() = owner_id)
  with check (auth.uid() = owner_id);
create policy "notes_delete_own" on public.notes for delete using (auth.uid() = owner_id);
grant select, insert, update, delete on public.notes to authenticated;
/* update notes set body = '' */
create trigger notes_touch before update or delete on public.notes for each row execute function touch();
insert into public.notes (body) values ('x') on conflict (id) do update set body = excluded.body;
update public.notes set body = 'y' where id is not null;
delete from public.notes where body = 'y';
"""


def _kinds(sql: str) -> list[str]:
    return [finding.kind for finding in destructive_findings(sql)]


def test_a_safe_migration_has_no_findings():
    assert destructive_findings(GOOD) == []


@pytest.mark.parametrize("sql, kind", [
    ("DROP TABLE notes", "drop"),
    ("drop   policy if exists p on notes", "drop"),
    ("DROP SCHEMA app CASCADE", "drop"),
    ("truncate\n  table notes", "truncate"),
    ("ALTER TABLE notes\n DROP COLUMN body", "drop_column"),
    ("alter table notes drop body", "drop_column"),
    ("alter table notes DISABLE  ROW LEVEL\nSECURITY", "disable_rls"),
    ("GRANT SELECT ON notes TO anon", "grant_anon"),
    ("grant all on notes to authenticated, \"anon\"", "grant_anon"),
    ("grant select on notes to PUBLIC with grant option", "grant_anon"),
    ("DELETE FROM notes", "delete_without_where"),
    ("update notes set body = ''", "update_without_where"),
    ("UPDATE public.notes AS n SET body = ''", "update_without_where"),
])
def test_each_kind_is_found(sql, kind):
    assert _kinds(sql + ";") == [kind]


@pytest.mark.parametrize("sql", [
    "alter table notes drop constraint notes_pkey",
    "alter table notes alter column body drop not null",
    "grant select on notes to authenticated",
    "grant usage on schema public to authenticated",
    "grant truncate on notes to service_role",
    "revoke all on notes from anon",
    "select '; drop table notes; --'",
])
def test_lookalikes_are_not_reported(sql):
    assert destructive_findings(sql + ";") == []


def test_findings_carry_the_statement_and_its_line():
    sql = "create table if not exists a (id int);\n\n-- tidy up\nDROP TABLE\n  a;\ndelete from b;\n"
    findings = destructive_findings(sql)
    assert [(f.kind, f.line) for f in findings] == [("drop", 4), ("delete_without_where", 6)]
    assert findings[0].statement == "DROP TABLE a"


def test_one_statement_can_have_two_kinds_but_each_only_once():
    assert _kinds("alter table a drop column x, drop column y, disable row level security;") == [
        "drop_column", "disable_rls"]


def test_statements_inside_a_function_or_do_block_are_checked_one_by_one():
    sql = """
    create function wipe() returns void language plpgsql as $fn$
    begin
      delete from notes where owner_id = auth.uid();  -- fine; has a where
      delete from audit;
    end
    $fn$;
    do $$ begin drop table notes; end $$;
    """
    assert _kinds(sql) == ["delete_without_where", "drop"]


def test_a_semicolon_inside_a_function_body_does_not_split_the_outer_statement():
    sql = "create function f() returns int language sql as $$ select 1; select 2; $$;\nselect 3;"
    assert destructive_findings(sql) == []
    assert migration_rule_problems("20260101120000_add_f.sql", sql) == []


def test_good_migration_follows_the_rules():
    assert migration_rule_problems("20260101120000_create_notes.sql", GOOD) == []


@pytest.mark.parametrize("name", [
    "create_notes.sql", "2026_create_notes.sql", "20260101120000-create-notes.sql", "20260101120000_CreateNotes.sql",
    "20260101120000_create_notes.txt", "20260101120000_.sql",
])
def test_bad_migration_names(name):
    assert any("not a valid migration name" in p for p in migration_rule_problems(name, "select 1;"))


def test_explicit_transactions_are_reported_but_plpgsql_begin_is_not():
    sql = "BEGIN;\nselect 1;\nCOMMIT;\nstart  transaction;\nrollback;\ndo $$ begin perform 1; end $$;"
    problems = migration_rule_problems("20260101120000_x.sql", sql)
    assert [p.split("'")[1] for p in problems] == ["BEGIN", "COMMIT", "START TRANSACTION", "ROLLBACK"]


def test_create_table_needs_if_not_exists_and_rls_in_the_same_file():
    sql = """
    create table notes (id int);
    alter table notes enable row level security;
    create table if not exists "public"."orders" (id int);
    create table if not exists items (id int);
    alter table public.items enable row level security;
    """
    assert migration_rule_problems("20260101120000_x.sql", sql) == [
        "20260101120000_x.sql: CREATE TABLE notes must use IF NOT EXISTS.",
        '20260101120000_x.sql: the table "public"."orders" is created without ENABLE ROW LEVEL SECURITY in this file.',
    ]


def test_changed_old_migrations_lists_edits_and_deletions_only():
    before = {"1_a.sql": "select 1;\n", "2_b.sql": "select 2;\n", "3_c.sql": "select 3;\n"}
    after = {"1_a.sql": "select 1;\r\n", "2_b.sql": "select 22;\n", "4_d.sql": "select 4;\n"}
    assert changed_old_migrations(before, after) == ["2_b.sql", "3_c.sql"]
