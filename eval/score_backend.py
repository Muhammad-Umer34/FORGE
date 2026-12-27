"""
The Phase 2 scorer (plan: "the hidden two-user exploit tests ... run by the external harness, separate from the
system's own authorization replay"). It needs no model and costs nothing.

For one finished build it rebuilds the site's database from its migrations and seed, then reports:

- exploit tests: every rule of the task's `expected_access` (written in eval/tasks/backend.json before any site was
  generated, never shown to an agent) tried for real as a visitor, as user A on A's rows and as user B on A's rows;
- gate: what the exposure checks say about the finished database (Row Level Security, grants, views, functions);
- own_replay: the system's own access matrix replayed, reported apart and never part of the score;
- mutation: each policy weakened once (a clause set to true, a policy dropped, RLS never enabled, auth.uid() flipped).
  A mutant the system's own checks do not notice means those checks would pass whatever the code does.

    .venv\\Scripts\\python.exe eval/score_backend.py <project> --task notes

shortcut: "did the GUI's actions write rows" (plan, Phase 2 measures) needs the site talking to a real Supabase API;
this scorer has only Postgres. Add it with the Supabase connection.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from lib.backend import provider                                              # noqa: E402
from lib.backend.access_matrix import AccessMatrix, DataModel, Table, TableAccess, load_matrix  # noqa: E402
from lib.backend.access_replay import failures                                 # noqa: E402
from lib.backend.mutations import policy_mutants                              # noqa: E402

_OWNERS = """SELECT cl.relname, a.attname FROM pg_constraint c JOIN pg_class cl ON cl.oid = c.conrelid
JOIN pg_namespace n ON n.oid = cl.relnamespace JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
WHERE c.contype = 'f' AND c.confrelid = 'auth.users'::regclass AND n.nspname = 'public'"""
_LIKELY_OWNER = ("user_id", "owner_id", "owner", "created_by", "author_id", "profile_id")


def match_table(wanted: str, tables: list[str]) -> str | None:
    """The generated table for an expected one. Sites name tables their own way: 'notes', 'note', 'user_notes'."""
    stem = wanted.lower().rstrip("s")
    same = [t for t in tables if t.lower().rstrip("s") == stem]
    near = [t for t in tables if stem in t.lower()]
    return (same or sorted(near, key=len) or [None])[0]


def _tables(database) -> tuple[list[str], dict[str, str]]:
    """The public tables and, for each, the column that says whose row it is."""
    with database.connect() as conn:
        columns = conn.execute("SELECT c.table_name, c.column_name FROM information_schema.columns c JOIN "
                               "information_schema.tables t USING (table_schema, table_name) WHERE c.table_schema = "
                               "'public' AND t.table_type = 'BASE TABLE' ORDER BY c.ordinal_position").fetchall()
        owners = dict(conn.execute(_OWNERS).fetchall())
    names = list(dict.fromkeys(table for table, _ in columns))
    for table in names:
        mine = [c for t, c in columns if t == table]
        owners.setdefault(table, next((c for c in _LIKELY_OWNER if c in mine), None))
    return names, {t: c for t, c in owners.items() if c}


def exploit_tests(database, expected: dict) -> dict:
    """`expected`: table -> {"anon": [ops], "owner": [ops], "other_user": [ops]}; anything not listed must be refused."""
    names, owners = _tables(database)
    entries, model, missing = [], [], []
    for wanted, rules in expected.items():
        table = match_table(wanted, names)
        if not table:
            missing.append(wanted)
            continue
        entries.append(TableAccess(table=table, **{actor: {op: "allow" for op in rules.get(actor, [])}
                                                   for actor in ("anon", "owner", "other_user")}))
        model.append(Table(name=table, owner_column=owners.get(table)))
    results = database.replay(AccessMatrix(tables=entries), DataModel(tables=model)) if entries else []
    failed = [f"{r.case.table}: {r.case.actor} {r.case.op} should be {r.case.expect}"
              + (f" ({r.detail})" if r.detail else "") for r in results if not r.passed]
    failed += [f"{wanted}: the site has no table for it" for wanted in missing]
    total = len(results) + 12 * len(missing)                  # a missing table fails all 12 of its cases
    return {"total": total, "passed": sum(r.passed for r in results), "failed": failed,
            # the cases that matter most: someone got at rows they must not reach
            "leaks": sum(1 for r in results if not r.passed and r.case.expect == "deny" and r.allowed)}


def mutation_check(database, migrations: dict[str, str], seed: str, matrix, model) -> dict:
    total, caught, missed = 0, 0, []
    for name, text in migrations.items():
        for mutant in policy_mutants(text):
            total += 1
            database.reset()
            if database.apply_migrations({**migrations, name: mutant.sql}, seed):
                caught += 1                                   # it no longer runs: the Gate stops it
            elif [p for p in database.advisors(matrix) if p.level == "error"] or failures(database.replay(matrix, model)):
                caught += 1
            else:
                missed.append(f"{name}: {mutant.description}")
    return {"mutants": total, "caught": caught, "missed": missed}


def backend_score(root: Path, project: str, expected: dict) -> dict:
    if problem := provider.available():
        return {"problem": problem}
    migrations, seed = provider._project_sql(root)
    if not migrations:
        return {"problem": "the site has no database: supabase/migrations/ is empty", "database_builds": False}
    matrix = model = None
    if (root / "spec" / "access-matrix.yaml").is_file():
        matrix = load_matrix((root / "spec" / "access-matrix.yaml").read_text(encoding="utf-8"))
    if (root / "spec" / "data-model.json").is_file():
        model = DataModel.model_validate(json.loads((root / "spec" / "data-model.json").read_text(encoding="utf-8")))
    database = provider.LocalPostgres(project + "_score")
    try:
        database.reset()
        if errors := database.apply_migrations(migrations, seed):
            return {"problem": errors[0], "database_builds": False}
        out = {"database_builds": True, "problem": "",
               "gate_problems": [p.message for p in database.advisors(matrix) if p.level == "error"],
               "exploit": exploit_tests(database, expected),
               "own_replay_failures": failures(database.replay(matrix, model)) if matrix and model else None}
        out["mutation"] = mutation_check(database, migrations, seed, matrix, model) if matrix and model else None
        return out
    finally:
        database.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="Score the database of one site that is already built.")
    parser.add_argument("project")
    parser.add_argument("--task", required=True, help="the task id in eval/tasks/backend.json")
    args = parser.parse_args()
    from lib import settings
    tasks = {t["id"]: t for t in json.loads((ROOT / "tasks" / "backend.json").read_text(encoding="utf-8"))}
    print(json.dumps(backend_score(settings.PROJECTS / args.project, args.project, tasks[args.task]["expected_access"]),
                     indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
