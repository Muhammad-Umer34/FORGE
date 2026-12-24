"""
The live-database checks, on the test PostgreSQL. Everything is created inside one throwaway schema that is
dropped afterwards; no other schema and no role is touched. Skips when the database is not set or not reachable.
"""
import uuid

import psycopg
import pytest
from psycopg import sql

from agents.agentic.backend import db_checks
from agents.agentic.backend.access_matrix import load_matrix
from agents.database_generator.provision import plain_url
from backend.core.config import settings
from pg_support import requires_db

pytestmark = requires_db

SETUP = """
CREATE TABLE {s}.open_table (id int PRIMARY KEY, owner_id uuid);
CREATE TABLE {s}.locked_table (id int PRIMARY KEY);
ALTER TABLE {s}.locked_table ENABLE ROW LEVEL SECURITY;
CREATE TABLE {s}.good_table (id int PRIMARY KEY, owner_id uuid);
ALTER TABLE {s}.good_table ENABLE ROW LEVEL SECURITY;
CREATE POLICY good_read ON {s}.good_table FOR SELECT USING (true);
INSERT INTO {s}.good_table VALUES (1, NULL);
GRANT SELECT, INSERT ON {s}.good_table TO PUBLIC;
CREATE VIEW {s}.leaky_view AS SELECT id FROM {s}.good_table;
CREATE VIEW {s}.safe_view WITH (security_invoker = true) AS SELECT id FROM {s}.good_table;
CREATE FUNCTION {s}.open_definer() RETURNS int LANGUAGE sql SECURITY DEFINER AS 'SELECT 1';
CREATE FUNCTION {s}.closed_definer() RETURNS int LANGUAGE sql SECURITY DEFINER AS 'SELECT 1';
REVOKE EXECUTE ON FUNCTION {s}.closed_definer() FROM PUBLIC;
CREATE FUNCTION {s}.plain_function() RETURNS int LANGUAGE sql AS 'SELECT 1';
"""
MATRIX = load_matrix("tables:\n  - table: good_table\n    anon: {select: allow}\n")


def _connect():
    return psycopg.connect(plain_url(settings.TEST_DATABASE_URL), connect_timeout=5, prepare_threshold=None)


@pytest.fixture(scope="module")
def reachable():
    """Try the database once for the whole file, so an unreachable one costs one timeout, not one per test."""
    try:
        _connect().close()
    except psycopg.OperationalError as error:
        return str(error).splitlines()[0]
    return ""


@pytest.fixture
def schema_conn(reachable):
    """(schema name, connection) with the test objects in place. The schema is dropped whatever happens."""
    if reachable:
        pytest.skip(f"the test database cannot be reached: {reachable}")
    conn = _connect()
    schema = f"forge_p2_test_{uuid.uuid4().hex[:12]}"
    name = sql.Identifier(schema)
    try:
        try:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(name))
        except psycopg.errors.InsufficientPrivilege as error:
            conn.rollback()
            pytest.skip(f"the test database user may not create a schema: {error}")
        conn.execute(sql.SQL(SETUP).format(s=name))
        conn.commit()
        yield schema, conn
    finally:
        conn.rollback()
        conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(name))
        conn.commit()
        conn.close()


def _messages(problems, level=None) -> list[str]:
    return [problem.message for problem in problems if level in (None, problem.level)]


def test_rls_status(schema_conn):
    schema, conn = schema_conn
    problems = db_checks.rls_status(conn, schema)
    errors, warnings = _messages(problems, "error"), _messages(problems, "warning")
    assert len(errors) == 1 and "'open_table'" in errors[0]
    assert len(warnings) == 1 and "'locked_table'" in warnings[0]
    assert "safe, but the app may not work yet" in warnings[0]


def test_grants_to_public_roles_compares_with_the_matrix(schema_conn):
    schema, conn = schema_conn
    problems = db_checks.grants_to_public_roles(conn, schema, MATRIX)
    assert [p.level for p in problems] == ["error"]
    assert "everyone (PUBLIC) holds INSERT on 'good_table'" in problems[0].message  # SELECT is allowed by the matrix

    without_matrix = db_checks.grants_to_public_roles(conn, schema)
    assert sorted(p.level for p in without_matrix) == ["warning", "warning"]


def test_unsafe_views(schema_conn):
    schema, conn = schema_conn
    problems = db_checks.unsafe_views(conn, schema)
    if conn.info.server_version < 150000:  # security_invoker arrived in PostgreSQL 15
        pytest.skip("this PostgreSQL has no security_invoker views")
    assert [p.level for p in problems] == ["error"] and "'leaky_view'" in problems[0].message


def test_security_definer_functions(schema_conn):
    schema, conn = schema_conn
    problems = db_checks.security_definer_functions(conn, schema)
    assert [p.level for p in problems] == ["error"] and "'open_definer()'" in problems[0].message


def test_empty_tables(schema_conn):
    schema, conn = schema_conn
    problems = db_checks.empty_tables(conn, schema)
    assert {p.level for p in problems} == {"warning"}
    assert sorted(p.message.split("'")[1] for p in problems) == ["locked_table", "open_table"]


def test_run_all_collects_every_check_and_leaves_other_schemas_alone(schema_conn):
    schema, conn = schema_conn
    problems = db_checks.run_all(conn, schema, MATRIX)
    assert {p.check for p in problems} == {
        "rls_status", "grants_to_public_roles", "unsafe_views", "security_definer_functions", "empty_tables"}
    assert all(schema not in p.message for p in problems)
    assert db_checks.run_all(conn, f"{schema}_missing") == []
