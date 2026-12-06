"""The plan screen speaks the owner's language (live fix round 1). No model calls."""
import dataclasses

from agents.planning import data_patterns, nodes, owner_words

from agents.state import Limits, PlanningState

from test_planning import built_plan

LIVE_DETAILS = ["Business name", "Logo", "Photos", "Testimonials items", "Item availability", "About text", "About us stats",
                "About us features", "Hours", "Timezone note", "Emergency note", "Address", "Address city state zip",
                "Additional info", "Map embed url", "Branches", "Email", "Phone", "Social handles"]    # the live restaurant plan
LIVE_COLUMNS = ["customer_name", "phone", "fulfilment", "needed_at", "items", "status"]


def test_every_detail_the_live_plan_asked_for_is_in_plain_words():
    words = [owner_words.detail_label(label) for label in LIVE_DETAILS]
    assert not [w for w in words if owner_words.DEVELOPER_WORDS.search(w)], words
    assert "Testimonials items" not in words and "Customer reviews to show" in words
    assert owner_words.detail_label("Branches") == "Branches"            # a plain label stays as it is


def test_a_dashboard_column_is_the_fields_own_label_or_plain_words():
    labels = {"needed_at": "Needed on", "fulfilment": "Pickup or delivery"}
    columns = [owner_words.column_label(c, labels) for c in LIVE_COLUMNS]
    assert columns == ["Customer name", "Phone", "Pickup or delivery", "Needed on", "Items", "Status"]


def test_the_plan_screen_shows_no_field_names():
    brief, plan = built_plan()
    view = nodes.plan_view(plan, PlanningState(), Limits())
    shown = [c for v in view["stored"] for c in v["columns"]] + view["details_needed"]
    assert shown and not [c for c in shown if "_" in c], shown


def test_a_lead_time_with_a_default_number_is_not_called_the_owners_answer():
    only_the_choice = {"orders.pickup_time": "yes"}
    entities, _ = data_patterns.expand([{"pattern": "orders", "switches": {"pickup_time": "yes"}}], only_the_choice)
    rule = next(r for e in entities if e.name == "orders" for r in e.rules if r.kind == "lead_time")
    assert rule.locked is False                       # the 2 hours were ours
    both = {"orders.pickup_time": "yes", "orders.prep_hours": "48"}
    entities, _ = data_patterns.expand([{"pattern": "orders", "switches": {"pickup_time": "yes", "prep_hours": "48"}}], both)
    rule = next(r for e in entities if e.name == "orders" for r in e.rules if r.kind == "lead_time")
    assert rule.locked is True and rule.params["hours"] == 48         # the owner said 2 days
