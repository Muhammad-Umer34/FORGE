"""The business profile answers questions (clarification quality plan, Day 2). Recorded model answers, no paid call."""
from types import SimpleNamespace

from agents.catalogue import load_catalogue
from agents.clarification import brief as briefs
from agents.clarification import grounding, nodes, profile, slots
from agents.clarification.schemas import IntakeFact
from agents.gateway import CallUsage
from agents.planning import data_patterns
from agents.state import ClarificationState, Limits, RunConfig

from test_profile import AYESHA, AYESHA_FACTS, R1, R1_FACTS, fact

CAT = load_catalogue()
LIMITS = Limits()


def owner(text, raw, business="restaurant") -> ClarificationState:
    c = ClarificationState(slots=slots.init_slots(), business_type=business)
    c.profile, _ = profile.facts_from_model(raw, text)
    slots.get_slot(c, "purpose").status = "answered"
    grounding.add_match(c, CAT, "order-request", "user_stated")
    slots.fill_slots_from_items(c)
    return c


def test_sure_facts_settle_the_recipe_answers():
    locked, used = profile.locked_choices(owner(R1, R1_FACTS))
    assert locked == {"orders.fulfilment": "both", "catalogue.categories": "yes"}
    assert {f.key for f in used} == {"fulfilment", "menu_categories"}
    locked, _ = profile.locked_choices(owner(AYESHA, AYESHA_FACTS, "bakery"))
    assert locked == {"orders.fulfilment": "delivery", "orders.prep_hours": "48", "orders.item_options": "yes"}


def test_a_notice_time_without_a_matching_option_is_not_locked():
    c = owner("I need 3 days notice for cakes", [fact("notice_hours", "3", "3 days notice")], "bakery")
    assert "orders.prep_hours" not in profile.locked_choices(c)[0]


def test_the_brief_locks_what_was_said_and_the_owners_answer_wins():
    c = owner(R1, R1_FACTS)
    assert briefs.draft_brief(c, CAT).data_choices == {"orders.fulfilment": "both", "catalogue.categories": "yes"}
    c.data_choices["orders.fulfilment"] = "pickup"
    assert briefs.draft_brief(c, CAT).data_choices["orders.fulfilment"] == "pickup"


def test_a_later_answer_replaces_an_older_single_value_fact():
    c = owner(R1, R1_FACTS)
    new, _ = profile.facts_from_model([fact("branches", "3", "three branches")], "we now have three branches")
    profile.merge(c, new)
    assert [f.value for f in c.profile if f.key == "branches"] == ["3"]
    item, _ = profile.facts_from_model([fact("item", "pizza", "pizza")], "we sell pizza")
    profile.merge(c, item + item)
    assert [f.value for f in c.profile if f.key == "item"] == ["pizza"]


def test_the_delivery_radius_is_kept_shown_and_never_checked():
    c = owner(R1, R1_FACTS)
    assert profile.delivery_radius(c) == "5"
    brief = briefs.draft_brief(c, CAT)
    assert "Delivers within 5 km of the business." in brief.clarified_text
    entities, _ = data_patterns.expand([{"pattern": "orders", "switches": {"fulfilment": "delivery"}}], {})
    plan = SimpleNamespace(data_entities=entities, api_routes=[SimpleNamespace(method="POST", entity="orders")])
    data_patterns.hold_radius(plan, "5")
    data_patterns.hold_radius(plan, "5")                                  # twice changes nothing more
    address = next(f for e in entities if e.name == "orders" for f in e.fields if f.name == "address")
    assert address.label == "Delivery address (we deliver within 5 km)"


def test_the_owners_own_radius_is_not_a_choice_we_made_for_them():
    c = owner(R1, R1_FACTS)
    update = nodes.draft_brief({"clarification": c, "run_config": RunConfig()})
    assert update["clarification"].assumptions == []       # said by the owner: it is under "What we heard", not "Choices"


def test_a_request_the_plan_already_holds_is_not_missing():
    c = owner(R1, R1_FACTS)
    assert profile.covered(c, "delivery within radius of 5KM")
    assert profile.covered(c, "takeaway")
    assert not profile.covered(c, "online payments")
    assert not profile.covered(owner(R1, [fact("fulfilment", "both", "delivery within radius of 5KM and takeaway", certain=False)]),
                               "takeaway")                                 # a half-sure fact does not settle anything
