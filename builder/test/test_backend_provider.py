"""The per-project database on a real Postgres: migrations run, the live checks see a missing rule, the access
replay passes a correct backend and catches every weakened policy (the mutation check). Skips with no database."""
import pytest

from lib import settings
from lib.backend import provider
from lib.backend.access_matrix import DataModel, load_matrix
from lib.backend.authz_replay import failures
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
    assert database.query_readonly("SELECT count(*) FROM notes")[0][0] == 2          # the replay changed nothing


def test_sql_errors_come_back_as_plain_lines(database):
    problems = database.apply_migrations({"20260101000000_bad.sql": "CREATE TABLE t (id int REFERENCES nowhere(id));"})
    assert len(problems) == 1 and problems[0].startswith("20260101000000_bad.sql:") and "nowhere" in problems[0]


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
    problems, access = provider.check_project(tmp_path, "test_folder")
    assert problems == [] and access == ["notes: another signed-in user could read rows they do not own (expected deny)"]
