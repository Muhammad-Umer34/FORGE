"""General rule blocks (D-344): a rule names ANY fields, on ANY record types, in any combination. Nothing here knows
about a driving school: the same blocks run a slot booking, a salon or a rental, and these tests prove it on a real
PostgreSQL with 2, 3 and 4 fields."""
import uuid

import psycopg
import pytest

from agents.database_generator.compile import compile_schema
from agents.database_generator.gate import run_gate
from agents.planning import data_patterns as dp
from agents.planning.schemas import DataRuleOut, FieldPair
from agents.state import DataEntity, DataField, DataRule, overlap_resources
from backend.core.config import settings
from pg_support import requires_db


def _url() -> str:
    url = settings.TEST_DATABASE_URL or ""
    return url.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")


def _f(name, type_, **kw) -> DataField:
    return DataField(name=name, type=type_, label=name.replace("_", " ").title(), **kw)


STATUS = _f("status", "choice", options=["New", "Confirmed", "Cancelled"], default="New")


def _rule(entity: str, kind: str, n: int = 1, **params) -> DataRule:
    return DataRule(rule_id=f"{entity}.{kind}.{n}", kind=kind, params=params)


def _lessons(rules) -> list[DataEntity]:
    """Three lists a booking links to, and the booking: written the way a planner would, with no special code."""
    people = DataEntity(name="people", label="People", role="catalogue", fields=[_f("name", "text"), _f("fee", "money")])
    cars = DataEntity(name="cars", label="Cars", role="catalogue", fields=[_f("name", "text"), _f("fee", "money")])
    slots = DataEntity(name="slots", label="Slots", role="catalogue",
                       fields=[_f("starts_at", "datetime"), _f("ends_at", "datetime")])
    lessons = DataEntity(
        name="lessons", label="Lessons", role="submission",
        fields=[_f("slot_id", "reference", reference="slots"), _f("person_id", "reference", reference="people"),
                _f("car_id", "reference", reference="cars"), _f("starts_at", "datetime", required=False),
                _f("ends_at", "datetime", required=False), _f("fee", "money", required=False),
                _f("customer", "text"), STATUS],
        rules=rules)
    return [people, cars, slots, lessons]


BLOCKS = [
    _rule("lessons", "copy_from_reference", via="slot_id",
          pairs=[{"own": "starts_at", "parent": "starts_at"}, {"own": "ends_at", "parent": "ends_at"}]),
    _rule("lessons", "sum_from_references", field="fee",
          pairs=[{"own": "person_id", "parent": "fee"}, {"own": "car_id", "parent": "fee"}]),
    _rule("lessons", "unique_together", 1, fields=["slot_id", "person_id"], ignore_statuses=["Cancelled"]),
    _rule("lessons", "unique_together", 2, fields=["slot_id", "car_id"], ignore_statuses=["Cancelled"]),
]


def test_the_blocks_describe_themselves_in_plain_words():
    entities = _lessons(BLOCKS)
    by_name = {e.name: e for e in entities}
    said = [dp.describe(entities[3], r, by_name) for r in BLOCKS]
    assert said[0] == "Starts at and Ends at are taken from the chosen slot".replace("Starts at", '"Starts At"').replace("Ends at", '"Ends At"') or "taken from the chosen slot" in said[0]
    assert "worked out as" in said[1] and '"Fee"' in said[1]
    assert dp.problems_in(entities) == []


def test_a_block_naming_a_missing_or_wrong_field_is_refused_by_code():
    bad = [_rule("lessons", "copy_from_reference", via="slot_id", pairs=[{"own": "nope", "parent": "starts_at"}]),
           _rule("lessons", "copy_from_reference", via="customer", pairs=[{"own": "fee", "parent": "fee"}]),
           _rule("lessons", "sum_from_references", field="customer",
                 pairs=[{"own": "person_id", "parent": "fee"}]),
           _rule("lessons", "sum_from_references", field="fee", pairs=[{"own": "customer", "parent": "fee"}]),
           _rule("lessons", "copy_from_reference", via="slot_id", pairs=[]),
           _rule("lessons", "no_overlap", start="starts_at", end="ends_at", resources=["nope"])]
    for rule in bad:
        assert dp.problems_in(_lessons([rule])), rule.params


def test_the_menu_form_the_planner_writes_becomes_the_same_rule():
    out = DataRuleOut(kind="sum_from_references", field="fee", pairs=[FieldPair(own="car_id", parent="fee")])
    assert out.to_rule().params == {"field": "fee", "pairs": [{"own": "car_id", "parent": "fee"}]}
    many = DataRuleOut(kind="no_overlap", start="a", end="b", resources=["x", "y", "z"], resource="x").to_rule()
    assert overlap_resources(many.params) == ["x", "y", "z"] and "resource" not in many.params


def test_worked_out_fields_are_never_asked_of_a_visitor():
    lessons = _lessons(BLOCKS)[3]
    assert lessons.worked_out() == {"status", "starts_at", "ends_at", "fee"}


@requires_db
def test_the_database_gate_proves_every_new_block():
    result, _ = run_gate(_lessons(BLOCKS), _url(), "test-rule-blocks")
    assert result.ok, (result.message, [t for t in result.tests if not t["ok"]])
    assert len(result.tests) == len(BLOCKS)


# ------------------------------------------------------------------ the database itself, 2 / 3 / 4 fields
def _schema(entities):
    schema = f"check_{uuid.uuid4().hex[:12]}"
    return schema, compile_schema(entities, schema, "Asia/Karachi", gist=True)


@pytest.fixture
def db():
    with psycopg.connect(_url(), autocommit=False) as conn:
        yield conn
        conn.rollback()


def _try(conn, sql, args=()):
    conn.execute("SAVEPOINT s")
    try:
        conn.execute(sql, args)
        conn.execute("RELEASE SAVEPOINT s")
        return True
    except psycopg.Error:
        conn.execute("ROLLBACK TO SAVEPOINT s")
        return False


@requires_db
def test_two_resources_need_the_same_slot_and_the_same_one_to_clash(db):
    schema, compiled = _schema(_lessons(BLOCKS))
    db.execute(compiled.schema_sql)
    one = db.execute(f"INSERT INTO {schema}.people (name, fee) VALUES ('A', 1000) RETURNING id").fetchone()[0]
    two = db.execute(f"INSERT INTO {schema}.people (name, fee) VALUES ('B', 1500) RETURNING id").fetchone()[0]
    car1 = db.execute(f"INSERT INTO {schema}.cars (name, fee) VALUES ('C1', 200) RETURNING id").fetchone()[0]
    car2 = db.execute(f"INSERT INTO {schema}.cars (name, fee) VALUES ('C2', 300) RETURNING id").fetchone()[0]
    slot = db.execute(f"INSERT INTO {schema}.slots (starts_at, ends_at) VALUES "
                      f"(now() + interval '2 days', now() + interval '2 days 1 hour') RETURNING id").fetchone()[0]
    book = (f"INSERT INTO {schema}.lessons (slot_id, person_id, car_id, customer) VALUES (%s, %s, %s, 'x')")
    assert _try(db, book, (slot, one, car1))
    assert not _try(db, book, (slot, one, car2)), "same slot, same person"
    assert not _try(db, book, (slot, two, car1)), "same slot, same car"
    assert _try(db, book, (slot, two, car2)), "same slot but a different person and a different car"
    row = db.execute(f"SELECT l.fee, l.starts_at = s.starts_at FROM {schema}.lessons l JOIN {schema}.slots s ON s.id = l.slot_id "
                     f"ORDER BY l.created_at LIMIT 1").fetchone()
    assert row == (1200, True), "the fee is worked out and the times are copied from the slot"
    db.execute(f"UPDATE {schema}.lessons SET status = 'Cancelled' WHERE person_id = %s", (one,))
    assert _try(db, book, (slot, one, car1)), "a cancelled booking frees the place"


def _entity_with_fields(n: int, rules_for) -> DataEntity:
    names = [f"k{i}" for i in range(n)]
    fields = [_f(x, "text") for x in names] + [_f("starts_at", "datetime"), _f("ends_at", "datetime"), STATUS]
    return DataEntity(name="things", label="Things", role="submission", fields=fields, rules=rules_for(names))


@requires_db
@pytest.mark.parametrize("n", [2, 3, 4])
def test_unique_together_over_n_fields_clashes_only_when_all_n_match(db, n):
    entity = _entity_with_fields(n, lambda names: [_rule("things", "unique_together", fields=names)])
    schema, compiled = _schema([entity])
    db.execute(compiled.schema_sql)
    cols = ", ".join(f"k{i}" for i in range(n))
    marks = ", ".join(["%s"] * n)
    insert = f"INSERT INTO {schema}.things ({cols}, starts_at, ends_at) VALUES ({marks}, now(), now() + interval '1 hour')"
    same = [f"v{i}" for i in range(n)]
    assert _try(db, insert, same)
    assert not _try(db, insert, same)
    for i in range(n):                                    # change ONE field: no clash
        other = list(same)
        other[i] = "different"
        assert _try(db, insert, other), f"field {i} differs, so it is not a double booking"


@requires_db
@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_no_overlap_over_n_resources_clashes_only_when_all_n_match(db, n):
    entity = _entity_with_fields(n, lambda names: [_rule("things", "no_overlap", start="starts_at", end="ends_at",
                                                         resources=names, ignore_statuses=["Cancelled"])])
    for gist in (True, False):                            # the constraint version and the trigger version
        schema = f"check_{uuid.uuid4().hex[:12]}"
        db.execute(compile_schema([entity], schema, "Asia/Karachi", gist=gist).schema_sql)
        cols = ", ".join(f"k{i}" for i in range(n))
        marks = ", ".join(["%s"] * n)
        insert = (f"INSERT INTO {schema}.things ({cols}, starts_at, ends_at) VALUES ({marks}, "
                  f"now() + interval '1 day', now() + interval '1 day 1 hour')")
        same = [f"v{i}" for i in range(n)]
        assert _try(db, insert, same)
        assert not _try(db, insert, same), "same resources, same time"
        for i in range(n):
            other = list(same)
            other[i] = "different"
            assert _try(db, insert, other), f"gist={gist}: resource {i} differs, no clash"


@requires_db
def test_the_old_single_resource_form_still_works(db):
    entity = _entity_with_fields(1, lambda names: [_rule("things", "no_overlap", start="starts_at", end="ends_at",
                                                         resource="k0")])
    schema, compiled = _schema([entity])
    db.execute(compiled.schema_sql)
    insert = (f"INSERT INTO {schema}.things (k0, starts_at, ends_at) VALUES (%s, now() + interval '1 day', "
              f"now() + interval '1 day 1 hour')")
    assert _try(db, insert, ("a",)) and not _try(db, insert, ("a",)) and _try(db, insert, ("b",))
