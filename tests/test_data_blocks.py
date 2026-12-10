"""General data blocks (docs/data-building-blocks.md): any combination rule, who fills a field, on lists no recipe makes.
The driving school from req_cf0718ef9756 is the worked example."""
import pytest

from agents.backend_generator.agent import worked_out
from agents.database_generator.compile import compile_schema
from agents.planning import data_patterns as dp
from agents.state import DataEntity, DataField, DataRule
from pg_support import requires_db


def field(name, type="text", **kw):
    return DataField(name=name, type=type, label=name.replace("_", " ").capitalize(), **kw)


def rule(entity, kind, n="", **params):
    return DataRule(rule_id=f"{entity}.{kind}{n}", kind=kind, params=params)


def driving_school() -> list[DataEntity]:
    lists = [
        DataEntity(name="branches", label="Branches", role="catalogue", pattern="custom", fields=[field("name")]),
        DataEntity(name="cars", label="Cars", role="catalogue", pattern="custom",
                   fields=[field("name"), field("car_fee", "money", required=False),
                           field("branch", "reference", reference="branches")]),
        DataEntity(name="instructors", label="Instructors", role="catalogue", pattern="custom",
                   fields=[field("name"), field("fee", "money", required=False),
                           field("branch", "reference", reference="branches")]),
        DataEntity(name="slots", label="Slots", role="catalogue", pattern="custom",
                   fields=[field("date", "date"), field("starts", "time"), field("ends", "time"),
                           field("branch", "reference", reference="branches")]),
    ]
    lessons = DataEntity(
        name="lessons", label="Lessons", role="submission", pattern="custom",
        fields=[field("learner_name", personal=True), field("phone", "phone", personal=True),
                field("branch", "reference", reference="branches"), field("date", "date"),
                field("slot", "reference", reference="slots"), field("car", "reference", reference="cars"),
                field("instructor", "reference", reference="instructors"),
                field("lesson_fee", "money", required=False, filled_by="code"),
                field("notes", "long_text", required=False, filled_by="owner"),
                field("status", "choice", options=["New", "Confirmed", "Done", "Cancelled"], default="New")],
        rules=[rule("lessons", "unique_together", fields=["slot", "instructor"], ignore_statuses=["Cancelled"]),
               rule("lessons", "unique_together", ".2", fields=["slot", "car"], ignore_statuses=["Cancelled"]),
               rule("lessons", "computed", target="lesson_fee", op="sum", terms=["instructor.fee", "car.car_fee"]),
               rule("lessons", "narrows", field="slot", by="date", match="date"),
               rule("lessons", "narrows", ".2", field="slot", by="branch", match="branch"),
               rule("lessons", "narrows", ".3", field="car", by="branch", match="branch"),
               rule("lessons", "narrows", ".4", field="instructor", by="branch", match="branch"),
               rule("lessons", "status_flow", field="status",
                    moves={"New": ["Confirmed", "Cancelled"], "Confirmed": ["Done", "Cancelled"]})])
    return lists + [lessons]


def lessons(entities):
    return next(e for e in entities if e.name == "lessons")


# ---------------------------------------------------------------- who fills a field
def test_fields_the_owner_or_code_fill_are_never_taken_from_a_visitor():
    e = lessons(driving_school())
    assert {"status", "lesson_fee", "notes"} <= e.not_from_visitor() == worked_out(e)
    columns = {c["name"]: c for c in compile_schema(driving_school(), "site_s1").schema_json["tables"][-1]["columns"]}
    assert not columns["lesson_fee"]["visitor"] and columns["lesson_fee"]["filled_by"] == "code"
    assert columns["car"]["visitor"] and columns["car"]["filled_by"] == "visitor"


def test_a_required_field_nobody_fills_on_a_visitors_row_is_refused():
    entities = driving_school()
    next(f for f in lessons(entities).fields if f.name == "notes").required = True
    assert any("'lessons.notes' is filled by the owner" in p for p in dp.problems_in(entities))


# ---------------------------------------------------------------- combination rules
def test_the_driving_school_is_well_formed_and_compiles_two_combination_indexes():
    entities = driving_school()
    assert dp.problems_in(entities) == []
    sql = compile_schema(entities, "site_s1").schema_sql
    assert sql.count("CREATE UNIQUE INDEX") == 2 and '("slot", "car")' in sql and '("slot", "instructor")' in sql


@pytest.mark.parametrize("names, ok", [(["slot"], True), (["slot", "car", "instructor", "phone", "learner_name"], True),
                                       (["slot", "car", "instructor", "phone", "learner_name", "notes"], False),
                                       (["slot", "slot"], False), (["slot", "nope"], False), ([], False)])
def test_a_combination_names_one_to_five_different_fields(names, ok):
    entities = driving_school()
    lessons(entities).rules[0].params["fields"] = names
    assert (not any("unique_together" in p for p in dp.problems_in(entities))) == ok


# ---------------------------------------------------------------- proved on a real database
@requires_db
def test_the_driving_school_rules_hold_in_postgres():
    from agents.database_generator.gate import run_gate
    from test_db_gate import _url
    result, _ = run_gate(driving_school(), _url(), "test-driving")
    assert result.ok, (result.message, [t for t in result.tests if not t["ok"]])
    assert {t["rule_id"] for t in result.tests} == {"lessons.unique_together", "lessons.unique_together.2",
                                                    "lessons.computed", "lessons.status_flow", "lessons.narrows",
                                                    "lessons.narrows.2", "lessons.narrows.3", "lessons.narrows.4"}


# ---------------------------------------------------------------- worked-out values
@requires_db
@pytest.mark.parametrize("op, terms", [("difference", ["instructor.fee", "car.car_fee", "50"]),
                                       ("product", ["instructor.fee", "2"]), ("min", ["instructor.fee", "car.car_fee"]),
                                       ("max", ["instructor.fee", "car.car_fee", "1"])])
def test_every_kind_of_worked_out_value_holds_in_postgres(op, terms):
    from agents.database_generator.gate import run_gate
    from test_db_gate import _url
    entities = driving_school()
    next(r for r in lessons(entities).rules if r.kind == "computed").params.update(op=op, terms=terms)
    result, _ = run_gate(entities, _url(), f"test-computed-{op}")
    assert result.ok, [t for t in result.tests if not t["ok"]]


@pytest.mark.parametrize("terms, why", [(["instructor.fee"], "2 to 5"), (["instructor.name", "car.car_fee"], "not a number field"),
                                        (["phone", "1"], "not a number field"), (["lesson_fee", "1"], "own terms"),
                                        (["teacher.fee", "1"], "not a single link")])
def test_a_worked_out_value_names_two_to_five_number_terms(terms, why):
    entities = driving_school()
    next(r for r in lessons(entities).rules if r.kind == "computed").params["terms"] = terms
    assert any(why in p for p in dp.problems_in(entities))


def test_a_worked_out_value_reads_as_a_plain_sentence():
    entities = driving_school()
    by_name = {e.name: e for e in entities}
    r = next(r for r in lessons(entities).rules if r.kind == "computed")
    text = dp.describe(lessons(entities), r, by_name)
    assert text == "\"Lesson fee\" is worked out: the chosen instructor's \"Fee\" plus the chosen car's \"Car fee\"", text


# ---------------------------------------------------------------- one choice narrows another
@pytest.mark.parametrize("change, why", [({"by": "slot"}, "another field"), ({"match": "starts"}, "same kind of value"),
                                         ({"match": "nope"}, "does not have"), ({"field": "phone"}, "must be one of")])
def test_a_narrowing_compares_a_link_with_an_earlier_value_of_the_same_kind(change, why):
    entities = driving_school()
    next(r for r in lessons(entities).rules if r.kind == "narrows").params.update(change)
    assert any(why in p for p in dp.problems_in(entities)), dp.problems_in(entities)


def test_a_narrowing_reads_as_a_plain_sentence():
    entities = driving_school()
    r = next(r for r in lessons(entities).rules if r.rule_id == "lessons.narrows.3")
    assert dp.describe(lessons(entities), r, {e.name: e for e in entities}) == \
        'Only cars whose "Branch" is the chosen "Branch"'


def test_sample_rows_keep_every_narrowing():
    from agents.database_generator.seed import seed_rows
    rows = seed_rows(driving_school())
    slots = {r["id"]: r for r in rows["slots"]}
    cars = {r["id"]: r for r in rows["cars"]}
    for lesson in rows["lessons"]:
        assert slots[lesson["slot"]]["date"] == lesson["date"] and slots[lesson["slot"]]["branch"] == lesson["branch"]
        assert cars[lesson["car"]]["branch"] == lesson["branch"]


# ---------------------------------------------------------------- the site: taken options, the fee, plain refusals
@pytest.fixture(scope="module")
def school():
    """The driving school provisioned for a real project on the local PostgreSQL; dropped afterwards."""
    import uuid
    import psycopg
    from agents.database_generator import provision
    from backend.core.config import settings
    from backend.services import site_data
    from pg_support import migrate_test_database
    if not settings.TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    url = provision.plain_url(settings.TEST_DATABASE_URL)
    migrate_test_database()
    site_data.use_pool(None)
    site_data.pool(url)
    with psycopg.connect(url, autocommit=True) as conn:
        user = conn.execute("INSERT INTO users (email, password_hash, display_name) VALUES (%s, 'x', 'T') RETURNING id",
                            (f"t{uuid.uuid4().hex[:8]}@example.com",)).fetchone()[0]
        project = str(conn.execute("INSERT INTO projects (owner_id, name) VALUES (%s, 'Driving') RETURNING id",
                                   (user,)).fetchone()[0])
    made = provision.provision(driving_school(), url, project)
    storage = site_data.Storage(project, made["schema"], made["role"], made["contract"])
    yield storage
    provision.drop(url, project)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DELETE FROM users WHERE id = %s", (user,))
    site_data.pool().close()
    site_data.use_pool(None)


def _owner_row(storage, table, **values) -> str:
    """A row the owner adds in the dashboard (straight into the site's schema)."""
    import psycopg
    from agents.database_generator import provision
    from agents.database_generator.compile import ident
    from backend.core.config import settings
    cols = list(values)
    with psycopg.connect(provision.plain_url(settings.TEST_DATABASE_URL), autocommit=True) as conn:
        return str(conn.execute(f"INSERT INTO {ident(storage.schema)}.{ident(table)} ({', '.join(ident(c) for c in cols)}) "
                                f"VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(values.values())).fetchone()[0])


def _new_lesson(storage, **change):
    """A lesson in a slot, with a car and an instructor, that no sample row uses."""
    from datetime import date, time, timedelta
    branch = _owner_row(storage, "branches", name="Johar Town")
    day = date.today() + timedelta(days=5)
    slot = _owner_row(storage, "slots", date=day, starts=time(9), ends=time(10), branch=branch)
    car = _owner_row(storage, "cars", name="Corolla", car_fee=1500, branch=branch)
    teacher = _owner_row(storage, "instructors", name="Usman", fee=2000, branch=branch)
    return {"learner_name": "Ali", "phone": "0300 1234567", "branch": branch, "date": day.isoformat(),
            "slot": slot, "car": car, "instructor": teacher, **change}


def _saved(storage, row_id):
    import psycopg
    from psycopg.rows import dict_row
    from agents.database_generator import provision
    from agents.database_generator.compile import ident
    from backend.core.config import settings
    with psycopg.connect(provision.plain_url(settings.TEST_DATABASE_URL), row_factory=dict_row) as conn:
        return conn.execute(f"SELECT * FROM {ident(storage.schema)}.lessons WHERE id = %s", [row_id]).fetchone()


def test_a_booked_car_or_instructor_is_taken_for_that_slot_only(school):
    from backend.services import site_data
    from backend.services.site_data import SiteDataError
    lesson = _new_lesson(school)
    assert site_data.taken(school, "lessons", "car", {"slot": lesson["slot"]}) == []
    site_data.submit(school, "lessons", lesson)
    assert site_data.taken(school, "lessons", "car", {"slot": lesson["slot"]}) == [lesson["car"]]
    assert site_data.taken(school, "lessons", "instructor", {"slot": lesson["slot"]}) == [lesson["instructor"]]
    assert site_data.taken(school, "lessons", "car", {}) == []                     # nothing known until the slot is picked
    with pytest.raises(SiteDataError) as clash:
        site_data.submit(school, "lessons", {**lesson, "learner_name": "Sara"})
    assert clash.value.status == 409 and clash.value.message.startswith("That slot and ") and "already taken together" in clash.value.message
    with pytest.raises(SiteDataError):
        site_data.taken(school, "lessons", "phone", {})                           # not a field anything can take


def test_the_fee_is_worked_out_and_a_typed_fee_is_ignored(school):
    from backend.services import site_data
    saved = site_data.submit(school, "lessons", _new_lesson(school, lesson_fee=1))
    assert float(_saved(school, saved["id"])["lesson_fee"]) == 3500


def test_a_car_from_another_branch_is_refused_in_plain_words(school):
    from backend.services import site_data
    from backend.services.site_data import SiteDataError
    lesson = _new_lesson(school)
    other = _new_lesson(school)["car"]
    with pytest.raises(SiteDataError) as wrong:
        site_data.submit(school, "lessons", {**lesson, "car": other})
    assert wrong.value.message == "That car doesn't go with the branch you chose. Please choose another."


def test_the_form_gets_the_narrowings_the_taken_checks_and_the_worked_fee():
    from agents.backend_generator.agent import _blocks, _field
    entities = driving_school()
    by_name = {e.name: e for e in entities}
    e = lessons(entities)
    fields = [_field(f, by_name) for f in e.fields if f.name not in worked_out(e)]
    worked = _blocks(e, fields, by_name)
    spec = {f["name"]: f for f in fields}
    assert spec["slot"]["narrow"] == [{"by": "date", "match": "date"}, {"by": "branch", "match": "branch"}]
    assert spec["car"]["free"] == ["slot"] and spec["instructor"]["free"] == ["slot"] and spec["slot"]["free"] == ["car", "instructor"]
    assert "lesson_fee" not in spec and worked == [{"field": "lesson_fee", "label": "Lesson fee", "kind": "money", "op": "sum",
        "terms": [{"field": "instructor", "table": "instructors", "column": "fee"},
                  {"field": "car", "table": "cars", "column": "car_fee"}]}]


def test_the_owner_fills_their_own_notes_but_never_the_worked_out_fee(school):
    from backend.services import site_data
    from backend.services.site_data import SiteDataError
    saved = site_data.submit(school, "lessons", _new_lesson(school))
    site_data.owner_update(school, "lessons", saved["id"], {"notes": "Bring the learner licence"})
    assert _saved(school, saved["id"])["notes"] == "Bring the learner licence"
    for change in ({"lesson_fee": 1}, {"car": _new_lesson(school)["car"]}):
        with pytest.raises(SiteDataError):
            site_data.owner_update(school, "lessons", saved["id"], change)


# ---------------------------------------------------------------- step 4: a recipe is a first draft
def test_the_planner_can_reshape_the_booking_recipe_into_the_driving_school():
    """The refused change from the driving-school run: no working hours or days off, no date-and-time fields, a
    slot list instead, and no two lessons with the same slot and car."""
    from agents.planning.schemas import DataDesign
    design = DataDesign.model_validate({
        "recipes": [{"pattern": "appointments"}],
        "drop_entities": ["working_hours", "days_off"],
        "remove_fields": [{"entity": "appointments", "field": "start_at"}, {"entity": "appointments", "field": "end_at"}],
        "entities": [{"name": "slots", "label": "Slots", "role": "catalogue",
                      "fields": [{"name": "date", "label": "Date", "type": "date", "required": True},
                                 {"name": "starts", "label": "Starts", "type": "time", "required": True}]}],
        "extra_fields": [{"entity": "appointments", "field": {"name": "slot", "label": "Slot", "type": "reference",
                                                               "reference": "slots", "required": True}}],
        "extra_rules": [{"entity": "appointments", "rule": {"kind": "unique_together", "fields": ["slot", "staff_id"],
                                                             "ignore_statuses": ["Cancelled"]}}],
    })
    entities, _, problems = dp.build(design, {})
    assert problems == []
    names = {e.name: e for e in entities}
    assert "working_hours" not in names and "days_off" not in names
    a = names["appointments"]
    assert {"start_at", "end_at"}.isdisjoint(f.name for f in a.fields)
    kinds = {r.kind for r in a.rules}
    assert {"no_overlap", "within_hours", "lead_time", "max_advance", "end_from_duration"}.isdisjoint(kinds)
    assert {"unique_together", "status_flow"} <= kinds
    assert dp.problems_in(entities) == []


def test_reshaping_names_what_is_not_there():
    from agents.planning.schemas import DataDesign
    design = DataDesign.model_validate({"recipes": [{"pattern": "appointments"}], "drop_entities": ["ghosts"],
                                        "remove_fields": [{"entity": "appointments", "field": "shoe_size"}],
                                        "remove_rules": ["appointments.capacity"]})
    _, _, problems = dp.build(design, {})
    assert len(problems) == 3 and all("which the plan does not have" in p for p in problems)


def test_a_refused_change_names_the_rule_it_would_break():
    from agents.planning.nodes import refusal_reason
    entities = driving_school()
    dp.finish(entities)
    reason = refusal_reason(["22: rule 'lessons.computed' on 'lessons': 'terms' names 'fee', which is not a field"], entities)
    assert reason.startswith('the rule "') and "Lesson fee" in reason and "would no longer work" in reason


# ---------------------------------------------------------------- step 5: the plan screen
def test_the_owner_adds_a_combination_rule_and_a_broken_one_is_refused_in_words():
    from types import SimpleNamespace
    from agents.planning import data_edits as de
    limits = SimpleNamespace(max_fields_per_entity=25, max_rules_per_entity=12)
    entities = driving_school()
    dp.finish(entities)
    de.apply_one(entities, de.DataEdit(op="add_rule", entity="lessons", kind="unique_together",
                                       params={"fields": ["date", "phone"]}), limits)
    assert lessons(entities).rules[-1].label == 'Only one lesson per "Date" and "Phone"'
    for kind, params in (("unique_together", {"fields": ["shoe_size"]}), ("narrows", {"field": "car", "by": "date", "match": "nope"}),
                         ("range", {"field": "lesson_fee"})):
        with pytest.raises(de.EditRefused):
            de.apply_one(entities, de.DataEdit(op="add_rule", entity="lessons", kind=kind, params=params), limits)


def test_the_plan_screen_says_who_fills_each_field():
    from agents.planning import data_edits as de
    entities = driving_school()
    dp.finish(entities)
    view = {t["name"]: {f["name"]: f["who"] for f in t["fields"]} for t in de.view(entities)}
    assert view["lessons"]["phone"] == "visitors fill it in" and view["lessons"]["notes"] == "you fill it in"
    assert view["lessons"]["lesson_fee"] == "worked out" and view["cars"]["name"] == ""


# ---------------------------------------------------------------- step 6: the owner's own rules
def test_every_owner_rule_is_built_or_told_as_not_possible():
    from agents.planning.schemas import OwnerRuleOut
    entities = driving_school()
    dp.finish(entities)
    asked = ["A car is booked once per slot", "Refund half the fee when cancelled", "Learners pick a colour"]
    built = [OwnerRuleOut(text=asked[0], entity="lessons", kinds=["unique_together"]),
             OwnerRuleOut(text=asked[1], not_possible="FORGE takes no payments, so it gives no refunds.")]
    problems = dp.owner_rules_kept(entities, built, asked)
    assert problems == ["the owner's rule 'Learners pick a colour' is not in owner_rules: build it with rules, or give not_possible"]
    wrong = [OwnerRuleOut(text=asked[0], entity="lessons", kinds=["capacity"])]
    assert "which the plan does not have" in dp.owner_rules_kept(entities, wrong, asked[:1])[0]
