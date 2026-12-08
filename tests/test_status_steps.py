"""
Forge-chatbot Day 4 (D-314): status steps are built into the dashboard's data. The orders recipe has steps for delivery
and for pick-up, and the owner's own steps (saved by the chat agent) replace the recipe's. Offline, no model.
"""
import pytest

from agents.database_generator.compile import compile_schema
from agents.planning import data_patterns as dp


def orders(fulfilment: str = "both", steps: dict | None = None, names: dict | None = None):
    inst = {"pattern": "orders", "switches": {"fulfilment": fulfilment}, "names": names or {}}
    entities, problems = dp.expand([inst])
    problems += dp.apply_status_steps(entities, steps or {}, names or {})
    dp.finish(entities)
    return {e.name: e for e in entities}, problems


def status(e):
    return next(f for f in e.fields if f.name == "status")


def flow(e):
    return next(r for r in e.rules if r.kind == "status_flow")


@pytest.mark.parametrize("fulfilment", ["delivery", "both"])
def test_delivered_orders_have_delivery_steps(fulfilment):
    e, problems = orders(fulfilment)
    assert not problems
    assert status(e["orders"]).options == ["New", "Confirmed", "Preparing", "Out for delivery", "Delivered", "Cancelled"]
    assert flow(e["orders"]).params["moves"]["Preparing"] == ["Out for delivery", "Cancelled"]
    assert flow(e["orders"]).params["moves"]["Out for delivery"] == ["Delivered"]


def test_picked_up_orders_have_pickup_steps_and_one_flow_rule():
    e, _ = orders("pickup")
    assert status(e["orders"]).options == ["New", "Confirmed", "Ready for pickup", "Collected", "Cancelled"]
    assert [r.kind for r in e["orders"].rules].count("status_flow") == 1
    assert flow(e["orders"]).params["moves"] == {"New": ["Confirmed", "Cancelled"], "Confirmed": ["Ready for pickup", "Cancelled"],
                                                "Ready for pickup": ["Collected"]}


def test_every_flow_move_uses_a_real_step_for_every_variant_and_compiles():
    for fulfilment in ("pickup", "delivery", "both"):
        entities, _ = dp.expand([{"pattern": "orders", "switches": {"fulfilment": fulfilment}}])
        assert not dp.problems_in(entities)
        sql = compile_schema(entities, "check_test").schema_sql
        assert "Out for delivery" in sql if fulfilment != "pickup" else "Ready for pickup" in sql


def test_the_owners_steps_replace_the_recipes_and_cancelled_stays_reachable():
    e, problems = orders("delivery", {"orders": ["New", "Baking", "Out for delivery", "Delivered", "Cancelled"]})
    assert not problems
    assert status(e["orders"]).options == ["New", "Baking", "Out for delivery", "Delivered", "Cancelled"]
    assert status(e["orders"]).default == "New"
    moves = flow(e["orders"]).params["moves"]
    assert moves == {"New": ["Baking", "Cancelled"], "Baking": ["Out for delivery", "Cancelled"],
                     "Out for delivery": ["Delivered", "Cancelled"]}
    assert flow(e["orders"]).locked and "Baking" in flow(e["orders"]).label
    assert not dp.problems_in(list(e.values()))
    assert "Baking" in compile_schema(list(e.values()), "check_test").schema_sql


def test_steps_without_cancelled_have_no_cancel_move():
    e, _ = orders("pickup", {"orders": ["New", "Packed", "Collected"]})
    assert flow(e["orders"]).params["moves"] == {"New": ["Packed"], "Packed": ["Collected"]}


def test_a_renamed_record_type_takes_the_steps_saved_under_its_recipe_name():
    e, problems = orders("pickup", {"orders": ["New", "Packed", "Collected"]}, names={"orders": "cake_orders"})
    assert not problems and status(e["cake_orders"]).options == ["New", "Packed", "Collected"]


def test_steps_for_a_record_type_the_site_does_not_have_are_skipped_quietly():
    e, problems = orders("both", {"appointments": ["New", "Seen"]})
    assert not problems and status(e["orders"]).options[0] == "New" and len(status(e["orders"]).options) == 6


def test_wrong_steps_are_reported_and_leave_the_recipe_steps_alone():
    e, problems = orders("pickup", {"orders": ["Baking", "New"]})
    assert problems and "starting with 'New'" in problems[0]
    assert status(e["orders"]).options[1] == "Confirmed"
    _, problems = orders("pickup", {"orders": ["New"]})
    assert problems
    _, problems = orders("pickup", {"orders": ["New", "A", "A"]})
    assert problems


def test_a_status_the_public_site_reads_must_be_kept():
    entities, _ = dp.expand([{"pattern": "reviews"}])
    reviews = next(e for e in entities if e.public_status)
    problems = dp.apply_status_steps(entities, {reviews.name: ["New", "Hidden"]}, {})
    assert problems and reviews.public_status in problems[0]
    assert dp.apply_status_steps(entities, {reviews.name: ["New", reviews.public_status, "Hidden"]}, {}) == []


def test_build_passes_the_steps_through_the_plan_builder():
    from agents.planning.schemas import DataDesign
    design = DataDesign(recipes=[{"pattern": "orders", "switches": [{"switch": "fulfilment", "value": "delivery"}],
                                  "feature_ids": ["order-request"]}])
    entities, _, problems = dp.build(design, {}, {"orders": ["New", "Baking", "Delivered"]})
    assert not problems
    assert status(next(e for e in entities if e.name == "orders")).options == ["New", "Baking", "Delivered"]
