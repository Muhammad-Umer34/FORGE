"""The business profile answers questions (clarification quality plan, Day 2). Recorded model answers, no paid call."""
from types import SimpleNamespace

from agents.catalogue import load_catalogue
from agents.clarification import brief as briefs
from agents.clarification import grounding, nodes, profile, slots
from agents.clarification.schemas import AnswerInterpretation, IntakeFact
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


def test_the_how_do_customers_get_it_question_is_not_asked_when_the_owner_said_it():
    c = owner(R1, R1_FACTS)
    asked = []
    for _ in range(4):
        gap = slots.data_gap(c, LIMITS)
        if not gap:
            break
        asked.append(gap.key)
        c.questions.append(slots.build_question(gap, c, CAT, LIMITS))
    assert "data:orders.fulfilment" not in asked and "data:orders.pickup_time" in asked


def test_it_is_still_asked_when_nothing_was_said():
    c = owner("I run a restaurant", [])
    assert slots.data_gap(c, LIMITS).key == "data:orders.fulfilment"


def test_a_half_sure_fact_is_asked_but_recommends_the_owners_words():
    c = owner(R1, [fact("fulfilment", "delivery", "delivery within radius of 5KM", certain=False)])
    gap = slots.data_gap(c, LIMITS)
    q = slots.build_question(gap, c, CAT, LIMITS)
    assert gap.key == "data:orders.fulfilment"
    assert [(o.option_id, o.recommended) for o in q.options] == [("pickup", False), ("delivery", True), ("both", False)]


def test_the_brief_locks_what_was_said_and_the_owners_answer_wins():
    c = owner(R1, R1_FACTS)
    assert briefs.draft_brief(c, CAT).data_choices == {"orders.fulfilment": "both", "catalogue.categories": "yes"}
    c.data_choices["orders.fulfilment"] = "pickup"
    assert briefs.draft_brief(c, CAT).data_choices["orders.fulfilment"] == "pickup"


def test_choosing_an_option_adds_the_answer_to_the_profile():
    c = owner("I run a restaurant", [])
    q = slots.build_question(slots.data_gap(c, LIMITS), c, CAT, LIMITS)
    c.questions.append(q)
    slots.apply_option_answer(c, q, ["delivery"], CAT)
    assert [(f.key, f.value, f.source, f.sure) for f in c.profile] == [("fulfilment", "delivery", "answered", True)]


def test_a_later_answer_replaces_an_older_single_value_fact():
    c = owner(R1, R1_FACTS)
    new, _ = profile.facts_from_model([fact("branches", "3", "three branches")], "we now have three branches")
    profile.merge(c, new)
    assert [f.value for f in c.profile if f.key == "branches"] == ["3"]
    item, _ = profile.facts_from_model([fact("item", "pizza", "pizza")], "we sell pizza")
    profile.merge(c, item + item)
    assert [f.value for f in c.profile if f.key == "item"] == ["pizza"]


def test_a_typed_answer_adds_facts_with_its_own_words(monkeypatch):
    c = owner("I want a website for my bakery", [], "bakery")
    q = slots.build_question(slots.data_gap(c, LIMITS), c, CAT, LIMITS)
    q.allow_other_text, q.answer_kind, q.answer_text = True, "other", "We need 48 hours notice and we deliver"
    c.questions.append(q)
    c.pending_question_id = q.question_id
    asked = []

    def call(state, c_, schema, system, user):
        asked.append(user)
        out = AnswerInterpretation(understood=True, option_ids=["delivery"], facts=[
            IntakeFact(key="notice_hours", value="48", evidence="48 hours notice"),
            IntakeFact(key="branches", value="9", evidence="nine branches")])          # made up: dropped
        return out, CallUsage(calls=1)
    monkeypatch.setattr(nodes, "_call", call)
    c = nodes.interpret_answer({"clarification": c, "run_config": RunConfig()})["clarification"]
    assert {(f.key, f.value, f.source) for f in c.profile} >= {("notice_hours", "48", "answered"), ("fulfilment", "delivery", "answered")}
    assert "dropped_unverified_fact:branches" in c.input_flags and "FACT KEYS" in asked[0]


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


def test_the_draft_step_tells_the_owner_that_distances_are_not_checked():
    c = owner(R1, R1_FACTS)
    update = nodes.draft_brief({"clarification": c, "run_config": RunConfig()})
    notes = [(a.text, a.reason) for a in update["clarification"].assumptions]
    assert notes == [("We deliver within 5 km", "Shown on your site and order form. FORGE does not check distances: you decide each order.")]
    again = nodes.draft_brief({"clarification": update["clarification"], "run_config": RunConfig()})
    assert len(again["clarification"].assumptions) == 1                    # not added twice


def test_a_request_the_plan_already_holds_is_not_missing():
    c = owner(R1, R1_FACTS)
    assert profile.covered(c, "delivery within radius of 5KM")
    assert profile.covered(c, "takeaway")
    assert not profile.covered(c, "online payments")
    assert not profile.covered(owner(R1, [fact("fulfilment", "both", "delivery within radius of 5KM and takeaway", certain=False)]),
                               "takeaway")                                 # a half-sure fact does not settle anything
