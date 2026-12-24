"""The mutation check: each mutant is the migration with exactly one rule weakened."""
from agents.agentic.backend.mutations import policy_mutants

SQL = """\
create table if not exists notes (id uuid primary key, owner_id uuid not null, body text);
alter table notes enable row level security;
-- readers: using (auth.uid() = owner_id) is the whole rule
create policy "notes_select" on notes for select
  using ((select auth.uid()) = owner_id and (body is not null or coalesce(body, '') <> ')'));
create policy notes_insert on notes for insert with check (owner_id = auth.uid());
create policy notes_update on notes for update using (auth.uid() = owner_id) with check (auth.uid() = owner_id);
create policy notes_public on notes for select using (true);
create index if not exists notes_body on notes using gin (body);
"""


def _of(kind: str) -> list:
    return [mutant for mutant in policy_mutants(SQL) if mutant.kind == kind]


def test_one_mutant_per_site_of_each_kind():
    counts = {kind: len(_of(kind)) for kind in ("using_true", "check_true", "flip_uid", "drop_policy", "disable_rls")}
    assert counts == {"using_true": 2, "check_true": 2, "flip_uid": 4, "drop_policy": 4, "disable_rls": 1}


def test_every_mutant_differs_from_the_original_and_from_the_others():
    texts = [mutant.sql for mutant in policy_mutants(SQL)]
    assert SQL not in texts
    assert len(set(texts)) == len(texts)
    assert all(mutant.description for mutant in policy_mutants(SQL))


def test_using_true_replaces_the_whole_nested_expression():
    select, update = _of("using_true")
    assert 'create policy "notes_select" on notes for select\n  using (true);' in select.sql
    assert "-- readers: using (auth.uid() = owner_id) is the whole rule" in select.sql  # comments are not sites
    assert "for update using (true) with check (auth.uid() = owner_id);" in update.sql
    assert "using gin (body)" in update.sql  # an index's USING is not a policy
    assert '"notes_select"' in select.sql and "notes_select" in select.description


def test_check_true_replaces_only_the_with_check():
    insert, update = _of("check_true")
    assert "for insert with check (true);" in insert.sql
    assert "for update using (auth.uid() = owner_id) with check (true);" in update.sql


def test_flip_uid_changes_one_comparison_in_either_order():
    flipped = [mutant.sql for mutant in _of("flip_uid")]
    assert "using ((select auth.uid()) <> owner_id and" in flipped[0]
    assert "with check (owner_id <> auth.uid());" in flipped[1]
    assert "using (auth.uid() <> owner_id) with check (auth.uid() = owner_id);" in flipped[2]
    assert "using (auth.uid() = owner_id) with check (auth.uid() <> owner_id);" in flipped[3]
    assert all(sql.count("<>") == SQL.count("<>") + 1 for sql in flipped)


def test_drop_policy_removes_one_whole_statement():
    for mutant in _of("drop_policy"):
        assert mutant.sql.count("create policy") == 3
        assert mutant.sql.count(";") == SQL.count(";") - 1
    assert "notes_insert" not in _of("drop_policy")[1].sql


def test_disable_rls_removes_the_enable_statement():
    (mutant,) = _of("disable_rls")
    assert "enable row level security" not in mutant.sql
    assert "create table if not exists notes" in mutant.sql and "notes_public" in mutant.sql
    assert "notes" in mutant.description


def test_sql_without_policies_has_no_mutants():
    assert policy_mutants("create table if not exists a (id int); select 'using (auth.uid() = x)';") == []
