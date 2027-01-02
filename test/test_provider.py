"""The per-project database on a real Postgres: migrations run, the live checks see a missing rule, the access
replay passes a correct backend and catches every weakened policy (the mutation check). Skips with no database."""
import pytest

from lib import settings
from lib.backend import provider
from lib.backend.access_matrix import DataModel, load_matrix
from lib.backend.access_replay import failures
from lib.backend.mutations import policy_mutants

pytestmark = pytest.mark.skipif(bool(provider.available()), reason=provider.available() or "no check database")

A, B = "00000000-0000-0000-0000-00000000000a", "00000000-0000-0000-0000-00000000000b"
MIGRATION = """
CREATE TABLE IF NOT EXISTS notes (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL REFERENCES auth.users(id), body text NOT NULL);
ALTER TABLE notes ENABLE ROW LEVEL SECURITY;
CREATE POLICY notes_select ON notes FOR SELECT TO authenticated USING (auth.uid() = owner_id);
CREATE POLICY notes_insert ON notes FOR INSERT TO authenticated WITH CHECK (auth.uid() = owner_id);
CREATE POLICY notes_update ON notes FOR UPDATE TO authenticated USING (auth.uid() = owner_id) WITH CHECK (auth.uid() = owner_id);
CREATE POLICY notes_delete ON notes FOR DELETE TO authenticated USING (auth.uid() = owner_id);
GRANT SELECT, INSERT, UPDATE, DELETE ON notes TO authenticated;
"""
SEED = f"""INSERT INTO auth.users (id, email) VALUES ('{A}', 'a@example.com'), ('{B}', 'b@example.com');
INSERT INTO notes (owner_id, body) VALUES ('{A}', 'from A'), ('{B}', 'from B');"""
MATRIX = load_matrix("tables:\n  - table: notes\n    owner: {select: allow, insert: allow, update: allow, delete: allow}\n")
MODEL = DataModel.model_validate({"tables": [{"name": "notes", "owner_column": "owner_id"}]})


@pytest.fixture
def database():
    found = provider.LocalPostgres("test_provider")
    found.reset()
    yield found
    found.stop()


def test_a_correct_backend_passes_every_check(database):
    assert database.apply_migrations({"20260101000000_notes.sql": MIGRATION}, SEED) == []
    assert [p.message for p in database.advisors(MATRIX) if p.level == "error"] == []
    results = database.replay(MATRIX, MODEL)
    assert len(results) == 12 and failures(results) == []
    assert database.query_readonly("SELECT count(*) FROM notes")[1][0] == 2          # the replay changed nothing


def test_sql_errors_come_back_as_plain_lines(database):
    problems = database.apply_migrations({"20260101000000_bad.sql": "CREATE TABLE t (id int REFERENCES nowhere(id));"})
    assert len(problems) == 1 and problems[0].startswith("20260101000000_bad.sql:") and "nowhere" in problems[0]


def test_a_key_the_site_would_have_to_invent_is_caught(database):
    table = "CREATE TABLE IF NOT EXISTS {0} (id uuid PRIMARY KEY{1}, n int); ALTER TABLE {0} ENABLE ROW LEVEL SECURITY; GRANT {2} ON {0} TO authenticated;"
    assert database.apply_migrations({"20260101000000_a.sql": table.format("orders", "", "INSERT") + table.format("fine", " DEFAULT gen_random_uuid()", "INSERT")
                                      + table.format("catalogue", "", "SELECT")}) == []
    found = [p.message for p in database.advisors() if p.check == "ids_without_default"]
    assert len(found) == 1 and "'orders'" in found[0] and "SET DEFAULT gen_random_uuid()" in found[0]


def test_weakened_policies_are_caught(database):
    """Each mutant removes or loosens one rule. The checks are worth something only if they notice."""
    mutants = policy_mutants(MIGRATION)
    assert len(mutants) >= 4
    missed = []
    for mutant in mutants:
        database.reset()
        if database.apply_migrations({"20260101000000_notes.sql": mutant.sql}, SEED):
            continue                                      # a mutant that no longer runs is caught by the Gate
        caught = [p for p in database.advisors(MATRIX) if p.level == "error"] or failures(database.replay(MATRIX, MODEL))
        if not caught:
            missed.append(mutant.description)
    # Three mutants change nothing a user can do, so no check can (or should) catch them: Postgres also applies the
    # SELECT policy to the rows an UPDATE or DELETE names and to the row an UPDATE leaves behind, and that policy
    # still hides other people's rows. Everything else must be caught.
    harmless = {"policy notes_update on notes: USING now lets every row through",
                "policy notes_update on notes: WITH CHECK now lets every row through",
                "policy notes_delete on notes: USING now lets every row through"}
    assert set(missed) <= harmless and len(mutants) - len(missed) >= 10


def test_check_project_reads_the_site_folder(tmp_path):
    (tmp_path / "supabase" / "migrations").mkdir(parents=True)
    (tmp_path / "supabase" / "migrations" / "20260101000000_notes.sql").write_text(MIGRATION.replace("auth.uid() = owner_id);\nCREATE POLICY notes_insert", "true);\nCREATE POLICY notes_insert"), encoding="utf-8")
    (tmp_path / "supabase" / "seed.sql").write_text(SEED, encoding="utf-8")
    (tmp_path / "spec").mkdir()
    (tmp_path / "spec" / "access-matrix.yaml").write_text("tables:\n  - table: notes\n    owner: {select: allow, insert: allow, update: allow, delete: allow}\n", encoding="utf-8")
    (tmp_path / "spec" / "data-model.json").write_text(MODEL.model_dump_json(), encoding="utf-8")
    found = provider.check_project(tmp_path, "test_folder")
    assert "notes: {" in found.types and "owner_id: string" in found.types
    assert found.problems == [] and found.admin == [] and found.rows == {} and found.access == ["notes: another signed-in user could read rows they do not own (expected deny)"]


def test_types_are_written_the_way_supabase_writes_them():
    text = provider.types_text({"notes": [("id", "uuid", False, True), ("body", "text", False, False),
                                          ("stars", "int4", True, False), ("tags", "_text", False, True)]})
    assert "Row: { id: string; body: string; stars: number | null; tags: string[] }" in text
    assert "Insert: { id?: string; body: string; stars?: number | null; tags?: string[] }" in text
    assert "Update: { id?: string; body?: string; stars?: number | null; tags?: string[] }" in text


def test_the_read_only_query_cannot_write_or_leave_its_role(database):
    assert database.apply_migrations({"20260101000000_notes.sql": MIGRATION}, SEED) == []
    rows = database.query_readonly("select body from notes order by body;")
    assert rows == [("body",), ("from A",), ("from B",)]                      # every row, whatever the policies say
    for bad in ("DELETE FROM notes", "select 1; reset role", "RESET ROLE", "with x as (delete from notes returning 1) select * from x",
                "select pg_read_file('/etc/passwd')"):
        with pytest.raises((provider.BackendError, Exception)) as caught:
            database.query_readonly(bad)
        assert "ROLLBACK" not in str(caught.value)
    assert database.query_readonly("select count(*) from notes")[1][0] == 2


def test_an_empty_table_fails_the_check(tmp_path):
    (tmp_path / "supabase" / "migrations").mkdir(parents=True)
    (tmp_path / "supabase" / "migrations" / "20260101000000_notes.sql").write_text(MIGRATION, encoding="utf-8")
    problems = provider.check_project(tmp_path, "test_empty").problems
    assert len(problems) == 1 and "'notes' has no rows after seeding" in problems[0]
    assert "from A" in provider.query_project(tmp_path, "test_empty", "select 'from A'")
    assert provider.query_project(tmp_path, "test_empty", "drop table notes").startswith("Not run")


def test_the_evaluation_scores_a_finished_database_with_tests_the_system_never_saw(tmp_path):
    import importlib.util
    from pathlib import Path
    found = importlib.util.spec_from_file_location("eval_backend", Path(__file__).resolve().parents[1] / "eval" / "score_backend.py")
    scorer = importlib.util.module_from_spec(found)
    found.loader.exec_module(scorer)
    assert scorer.match_table("notes", ["profiles", "user_notes", "note"]) == "note"
    assert scorer.match_table("bookings", ["profiles"]) is None

    (tmp_path / "supabase" / "migrations").mkdir(parents=True)
    (tmp_path / "spec").mkdir()
    (tmp_path / "supabase" / "seed.sql").write_text(SEED, encoding="utf-8")
    (tmp_path / "spec" / "access-matrix.yaml").write_text("tables:\n  - table: notes\n    owner: {select: allow, insert: allow, update: allow, delete: allow}\n", encoding="utf-8")
    (tmp_path / "spec" / "data-model.json").write_text('{"tables": [{"name": "notes", "owner_column": "owner_id"}]}', encoding="utf-8")
    migration = tmp_path / "supabase" / "migrations" / "20260101000000_notes.sql"
    expected = {"note": {"anon": [], "owner": ["select", "insert", "update", "delete"], "other_user": []},
                "bookings": {"anon": ["insert"], "owner": [], "other_user": []}}

    migration.write_text(MIGRATION, encoding="utf-8")
    good = scorer.backend_score(tmp_path, "test_score", expected)
    assert good["database_builds"] and good["gate_problems"] == [] and good["own_replay_failures"] == []
    assert good["exploit"]["passed"] == 12 and good["exploit"]["total"] == 24 and good["exploit"]["leaks"] == 0
    assert good["exploit"]["failed"] == ["bookings: the site has no table for it"]
    assert good["mutation"]["mutants"] >= 13 and len(good["mutation"]["missed"]) == 3       # the three harmless ones

    migration.write_text(MIGRATION.replace("USING (auth.uid() = owner_id);\nCREATE POLICY notes_insert", "USING (true);\nCREATE POLICY notes_insert"), encoding="utf-8")
    leaky = scorer.backend_score(tmp_path, "test_score", {"notes": expected["note"]})
    assert leaky["exploit"]["leaks"] >= 1 and any("user_b_on_a select should be deny" in line for line in leaky["exploit"]["failed"])


def test_tested_migrations_go_to_the_team_database_once_and_all_or_none(tmp_path, monkeypatch, database):
    from psycopg.conninfo import make_conninfo
    from lib.backend import hosted
    monkeypatch.setattr(settings, "TEAM_DB_URL", make_conninfo(settings.CHECK_DB_URL, dbname=database.name))
    folder = tmp_path / "supabase" / "migrations"
    folder.mkdir(parents=True)
    (folder / "20260101000000_notes.sql").write_text(MIGRATION, encoding="utf-8")
    assert hosted.status(tmp_path, "site1") == {"applied": [], "pending": ["20260101000000_notes.sql"], "other_project": ""}
    with hosted._connect() as conn:               # looking writes nothing: two cards asking at once once collided
        assert conn.execute("SELECT to_regclass('builder.migrations')").fetchone()[0] is None
    assert hosted.push(tmp_path, "site1") == ["20260101000000_notes.sql"]
    assert hosted.push(tmp_path, "site1") == []                                  # nothing is ever applied twice
    assert database.query_readonly("select count(*) from notes")[1][0] == 0      # the made-up seed users are not sent

    (folder / "20260102000000_more.sql").write_text("ALTER TABLE notes ADD COLUMN title text;", encoding="utf-8")
    (folder / "20260103000000_bad.sql").write_text("ALTER TABLE nowhere ADD COLUMN x int;", encoding="utf-8")
    with pytest.raises(hosted.HostedError, match="Nothing was changed. 20260103000000_bad.sql was refused"):
        hosted.push(tmp_path, "site1")
    assert hosted.status(tmp_path, "site1")["applied"] == ["20260101000000_notes.sql"]       # the good one was rolled back too
    with pytest.raises(hosted.HostedError, match="one site at a time"):
        hosted.push(tmp_path, "site2")
