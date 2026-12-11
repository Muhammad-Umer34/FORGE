"""
D-477: the same rule twice on a record type (a recipe's own and the planner's extra one) is kept once, for any kind of
rule. Two copies made two triggers, and the database gate failed the build ("status_flow.2"). Offline, no model.
"""
from agents.database_generator.compile import compile_schema
from agents.planning import data_patterns as dp


def orders():
    entities, problems = dp.expand([{"pattern": "orders", "switches": {"fulfilment": "both"}, "names": {}}])
    dp.finish(entities)
    assert not problems
    return entities, next(e for e in entities if e.name == "orders")


def test_every_kind_of_rule_given_twice_is_kept_once():
    entities, e = orders()
    before = [(r.kind, r.params) for r in e.rules]
    e.rules += [r.model_copy(deep=True) for r in e.rules]
    dp.finish(entities)
    assert [(r.kind, r.params) for r in e.rules] == before
    assert not any(r.rule_id.endswith(".2") for r in e.rules if [x.kind for x in e.rules].count(r.kind) == 1)


def test_the_copy_kept_is_on_and_locked_when_either_copy_was():
    entities, e = orders()
    flow = next(r for r in e.rules if r.kind == "status_flow")
    flow.enabled, flow.locked = False, False
    e.rules.append(flow.model_copy(update={"enabled": True, "locked": True}))
    dp.finish(entities)
    kept = [r for r in e.rules if r.kind == "status_flow"]
    assert len(kept) == 1 and kept[0].enabled and kept[0].locked and kept[0].rule_id == "orders.status_flow"


def test_rules_of_one_kind_with_different_settings_are_both_kept():
    entities, e = orders()
    flow = next(r for r in e.rules if r.kind == "status_flow")
    other = flow.model_copy(deep=True)
    other.params["moves"] = {"New": ["Cancelled"]}
    e.rules.append(other)
    dp.finish(entities)
    assert [r.kind for r in e.rules].count("status_flow") == 2


def test_a_saved_plan_with_a_twin_rule_compiles_one_trigger():
    entities, e = orders()
    flow = next(r for r in e.rules if r.kind == "status_flow")
    e.rules.append(flow.model_copy(deep=True, update={"rule_id": "orders.status_flow.2"}))   # as saved before D-477
    dp.drop_duplicate_rules(e)                         # what the Database Agent does first
    sql = compile_schema(entities, "check_twins").schema_sql
    assert "status_flow.2" not in sql
