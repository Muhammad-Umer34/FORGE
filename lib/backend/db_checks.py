"""
Checks that read a live Postgres (the site's Supabase database, after migrations and seeding) and report what
is unsafe: tables without Row Level Security, privileges handed to visitors, views and functions that bypass RLS.

The caller passes an open psycopg 3 connection. Nothing here writes to the database. Connect as the tables'
owner (on Supabase, the postgres role): a role that RLS applies to would see every protected table as empty.

Privileges are read from the catalog's own access lists (pg_class.relacl, pg_proc.proacl) instead of
information_schema.role_table_grants: that view only shows grants the connected role gave or received, so it can
miss one silently. Reading the lists also means a role that does not exist here is simply never found.
"""
from dataclasses import dataclass

from psycopg import sql
from psycopg.rows import tuple_row

from lib.backend.access_matrix import AccessMatrix, allowed_ops, find_table

ROW_OPS = ("select", "insert", "update", "delete")
SIGNED_IN = ("owner", "other_user", "admin")
_ON = {"true", "on", "1", "yes"}


@dataclass(frozen=True)
class Problem:
    check: str
    level: str  # "error" or "warning"
    message: str


def _rows(conn, query, params=()) -> list[tuple]:
    with conn.cursor(row_factory=tuple_row) as cur:
        return cur.execute(query, params).fetchall()


def _tables(conn, schema: str) -> list[tuple]:
    """(name, rls on, number of policies) for every ordinary table in the schema."""
    return _rows(conn, """
        SELECT c.relname, c.relrowsecurity,
               (SELECT count(*) FROM pg_policies p WHERE p.schemaname = n.nspname AND p.tablename = c.relname)
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relkind IN ('r', 'p')
        ORDER BY c.relname
    """, (schema,))


def rls_status(conn, schema: str = "public") -> list[Problem]:
    problems = []
    for table, rls_on, policies in _tables(conn, schema):
        if not rls_on:
            problems.append(Problem("rls_status", "error", (
                f"Row Level Security is off for '{table}', so anyone who can reach the table can read "
                "and change every row."
            )))
        elif policies == 0:
            problems.append(Problem("rls_status", "warning", (
                f"'{table}' has Row Level Security on but no policies. It denies everything to visitors; "
                "safe, but the app may not work yet."
            )))
    return problems


def _visitor_problem(table: str, role: str, privilege: str, matrix: AccessMatrix | None) -> Problem | None:
    who = "everyone (PUBLIC)" if role == "PUBLIC" else f"the '{role}' role"
    op = privilege.lower()
    if op not in ROW_OPS:
        level = "error" if privilege == "TRUNCATE" else "warning"
        return Problem("grants_to_public_roles", level, f"{who} holds {privilege} on '{table}'. Revoke it.")
    if matrix is None:
        return Problem("grants_to_public_roles", "warning", (
            f"{who} holds {privilege} on '{table}', and there is no access matrix to compare it with."
        ))
    entry = find_table(matrix, table)
    if entry is None or op not in allowed_ops(entry, "anon"):
        return Problem("grants_to_public_roles", "error", (
            f"{who} holds {privilege} on '{table}', but the access matrix does not let visitors {op} there."
        ))
    return None


def _signed_in_problem(table: str, privilege: str, matrix: AccessMatrix | None) -> Problem | None:
    op = privilege.lower()
    entry = find_table(matrix, table) if matrix else None
    if matrix is None or op not in ROW_OPS or (entry and any(op in allowed_ops(entry, a) for a in SIGNED_IN)):
        return None
    return Problem("grants_to_public_roles", "warning", (
        f"The 'authenticated' role holds {privilege} on '{table}', but the access matrix lets no signed-in user "
        f"{op} there."
    ))


def grants_to_public_roles(conn, schema: str = "public", matrix: AccessMatrix | None = None) -> list[Problem]:
    """Privileges on tables and views held by anon, authenticated or PUBLIC, compared with the access matrix."""
    grants = _rows(conn, """
        SELECT c.relname, CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE r.rolname END, a.privilege_type
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        CROSS JOIN LATERAL aclexplode(c.relacl) a
        LEFT JOIN pg_roles r ON r.oid = a.grantee
        WHERE n.nspname = %s AND c.relkind IN ('r', 'p', 'v', 'm')
          AND (a.grantee = 0 OR r.rolname IN ('anon', 'authenticated'))
        ORDER BY 1, 2, 3
    """, (schema,))
    problems = []
    for table, role, privilege in grants:
        if role == "authenticated":
            problem = _signed_in_problem(table, privilege, matrix)
        else:
            problem = _visitor_problem(table, role, privilege, matrix)
        if problem:
            problems.append(problem)
    return problems


def unsafe_views(conn, schema: str = "public") -> list[Problem]:
    views = _rows(conn, """
        SELECT c.relname, coalesce(c.reloptions, '{}')
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relkind = 'v'
        ORDER BY c.relname
    """, (schema,))
    problems = []
    for view, options in views:
        settings = dict(option.lower().split("=", 1) for option in options if "=" in option)
        if settings.get("security_invoker") not in _ON:
            problems.append(Problem("unsafe_views", "error", (
                f"The view '{view}' does not set security_invoker = true, so it reads its tables as the view's "
                "owner and bypasses their Row Level Security."
            )))
    return problems


def security_definer_functions(conn, schema: str = "public") -> list[Problem]:
    # A function with no access list (proacl IS NULL) has the default one: everyone may execute it.
    functions = _rows(conn, """
        SELECT p.proname, pg_get_function_identity_arguments(p.oid)
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = %s AND p.prosecdef
          AND (p.proacl IS NULL OR EXISTS (
                SELECT 1 FROM aclexplode(p.proacl) a LEFT JOIN pg_roles r ON r.oid = a.grantee
                WHERE a.privilege_type = 'EXECUTE' AND (a.grantee = 0 OR r.rolname = 'anon')))
        ORDER BY 1, 2
    """, (schema,))
    return [
        Problem("security_definer_functions", "error", (
            f"The function '{name}({args})' is SECURITY DEFINER and visitors can call it. It runs with its "
            "owner's rights and skips Row Level Security. Revoke EXECUTE from PUBLIC and anon."
        ))
        for name, args in functions
    ]


def empty_tables(conn, schema: str = "public") -> list[Problem]:
    problems = []
    for table, _, _ in _tables(conn, schema):
        query = sql.SQL("SELECT EXISTS (SELECT 1 FROM {}.{})").format(sql.Identifier(schema), sql.Identifier(table))
        if not _rows(conn, query)[0][0]:
            problems.append(Problem("empty_tables", "error", (
                f"'{table}' has no rows after seeding, so the access checks on it prove nothing. Add rows for it "
                "to supabase/seed.sql: one owned by test user A and one owned by test user B."
            )))
    return problems


def ids_without_default(conn, schema: str = "public") -> list[Problem]:
    """Tables the site adds rows to whose uuid key the database does not fill in, so every insert would fail."""
    tables = _rows(conn, """
        SELECT c.relname, a.attname
        FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = i.indkey[0]
        WHERE n.nspname = %s AND i.indisprimary AND i.indnatts = 1 AND a.atttypid = 'uuid'::regtype AND NOT a.atthasdef
          AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid = c.oid AND k.contype = 'f' AND a.attnum = ANY (k.conkey))
          AND EXISTS (SELECT 1 FROM aclexplode(c.relacl) g LEFT JOIN pg_roles r ON r.oid = g.grantee
                      WHERE g.privilege_type = 'INSERT' AND (g.grantee = 0 OR r.rolname IN ('anon', 'authenticated')))
        ORDER BY 1
    """, (schema,))
    return [Problem("ids_without_default", "error", (
        f"'{table}' has no default for its key '{column}', so the site cannot add a row to it. In a new migration: "
        f"ALTER TABLE {schema}.{table} ALTER COLUMN {column} SET DEFAULT gen_random_uuid();"
    )) for table, column in tables]


def run_all(conn, schema: str = "public", matrix: AccessMatrix | None = None) -> list[Problem]:
    return [
        *rls_status(conn, schema),
        *grants_to_public_roles(conn, schema, matrix),
        *unsafe_views(conn, schema),
        *security_definer_functions(conn, schema),
        *empty_tables(conn, schema),
        *ids_without_default(conn, schema),
    ]
