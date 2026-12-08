"""The business profile (clarification quality plan, Day 1): facts the owner stated, kept with their own words.
Recorded model answers only, no paid call. Record only: nothing else in the run changes."""
from datetime import datetime, timezone

from agents.catalogue import load_catalogue
from agents.clarification import brief as briefs
from agents.clarification import nodes, profile, prompts, slots
from agents.clarification.schemas import IntakeFact, IntakeItem, IntakeOutput
from agents.gateway import CallUsage
from agents.planning import assemble
from agents.state import BuildPlan, ClarificationState, RequestInfo, initial_state, msgpack_allowlist

R1 = ("I want a website for my restaurant; I have two branches and I want to offer delivery within radius of 5KM and "
      "takeaway; I want to display my menu, business hours and a form for customers where they will add their reviews "
      "and we have to show our customers reviews that we got so far; also my menu is based on different categories with "
      "multiple items in each category; I want that for each menu item there should be an option to make it unavailable "
      "so then it will not appear on my site as long as its status is not available.")
AYESHA = ("Ayesha's Cakes is a home bakery in Lahore. I deliver cakes to my customers and I need 48 hours notice for an "
          "order. My best sellers are chocolate cake and red velvet cake. Customers can pick a size.")


def fact(key, value, evidence, certain=True):
    return IntakeFact(key=key, value=value, evidence=evidence, certain=certain)


R1_FACTS = [fact("fulfilment", "both", "delivery within radius of 5KM and takeaway"),
            fact("delivery_radius_km", "5", "within radius of 5KM"),
            fact("branches", "2", "two branches"),
            fact("menu_categories", "yes", "my menu is based on different categories")]
AYESHA_FACTS = [fact("business_name", "Ayesha's Cakes", "Ayesha's Cakes"),
                fact("fulfilment", "delivery", "I deliver cakes to my customers"),
                fact("notice_hours", "48 hours", "48 hours notice"),
                fact("item", "chocolate cake", "chocolate cake"), fact("item", "red velvet cake", "red velvet cake"),
                fact("item_options", "yes", "pick a size")]


def kept(raw, text):
    facts, flags = profile.facts_from_model(raw, text)
    return {f.key: f for f in facts}, flags


def test_the_restaurant_request_gives_its_four_facts():
    facts, flags = kept(R1_FACTS, R1)
    assert flags == []
    assert facts["fulfilment"].value == "both" and facts["fulfilment"].owner_words == "delivery within radius of 5KM and takeaway"
    assert facts["delivery_radius_km"].value == "5" and facts["branches"].value == "2"
    assert facts["menu_categories"].value == "yes"
    assert all(f.source == "said" and f.sure for f in facts.values())


def test_the_bakery_case_gives_delivery_notice_and_items():
    facts, flags = profile.facts_from_model(AYESHA_FACTS, AYESHA)
    by_key = {}
    for f in facts:
        by_key.setdefault(f.key, []).append(f.value)
    assert flags == []
    assert by_key["fulfilment"] == ["delivery"] and by_key["notice_hours"] == ["48"]
    assert by_key["item"] == ["chocolate cake", "red velvet cake"] and by_key["item_options"] == ["yes"]
    assert by_key["business_name"] == ["Ayesha's Cakes"]


def test_made_up_evidence_values_and_keys_are_dropped():
    raw = [fact("delivery_radius_km", "10", "within 10 kilometres of my shop"),        # words not in the request
           fact("fulfilment", "drone", "delivery within radius of 5KM and takeaway"),  # not an allowed option
           fact("branches", "3.5", "two branches"),                                     # not a whole number
           fact("delivery_radius_km", "9999", "within radius of 5KM"),                  # out of range
           fact("favourite_colour", "red", "my restaurant"),                            # unknown key
           fact("item", "lasagne", "my menu"),                                          # value not in the request
           fact("phone", "0300 1234567", "my restaurant")]                              # number not in the request
    facts, flags = profile.facts_from_model(raw, R1)
    assert facts == [] and len(flags) == 7 and all(f.startswith("dropped_unverified_fact:") for f in flags)


def test_two_answers_for_one_thing_keep_the_first_and_mark_it_not_sure():
    raw = [fact("fulfilment", "delivery", "delivery within radius of 5KM"), fact("fulfilment", "pickup", "takeaway")]
    facts, flags = profile.facts_from_model(raw, R1)
    assert [(f.key, f.value, f.sure) for f in facts] == [("fulfilment", "delivery", False)] and flags == ["conflicting_fact:fulfilment"]


def test_a_hinted_fact_is_kept_but_not_sure():
    facts, _ = profile.facts_from_model([fact("branches", "2", "two branches", certain=False)], R1)
    assert facts[0].sure is False


def test_masked_private_numbers_stay_masked():
    text = "My card number is 4111 1111 1111 1111 and my phone is 0300 1234567."
    masked = "My card number is [card number removed] and my phone is 0300 1234567."
    facts, _ = profile.facts_from_model([fact("phone", "0300 1234567", "my phone is 0300 1234567")], masked)
    assert facts[0].value == "0300 1234567"
    assert profile._clean(text).count("4111") == 0                                    # the value itself is masked too


def test_the_prompt_lists_the_keys_and_the_recipe_options():
    help_text = profile.key_help()
    assert "- fulfilment: one of pickup, delivery, both" in help_text and "- branches:" in help_text
    user = prompts.intake_user("hello", "", "", help_text)
    assert "FACT KEYS" in user and "FACT KEYS" not in prompts.intake_user("hello", "", "")
    assert "v6.17" == prompts.PROMPT_VERSIONS["intake"] and "facts:" in prompts.INTAKE_SYSTEM


# ---------------------------------------------------------------- through the intake step and into the brief and plan
def run_intake(monkeypatch, text, facts):
    out = IntakeOutput(message_kind="website_request", detected_language="en", romanized=False, purpose_known=True,
                       is_business=True, business_type="restaurant", goal="Show the menu",
                       items=[IntakeItem(fit_decision="fits", text="menu", kind="feature", evidence="display my menu", candidate_feature_id="menu-catalog")],
                       facts=facts)
    asked = []

    def call(task, schema, system, user, budget_usd=None):
        asked.append(user)
        return out, CallUsage(calls=1)
    monkeypatch.setattr(nodes, "call_structured", call)
    state = initial_state(RequestInfo(request_id="r", user_id="u", project_id="p", prompt=text,
                                      created_at=datetime.now(timezone.utc)))
    state["clarification"].slots = slots.init_slots()
    return nodes.intake(state)["clarification"], asked


def test_the_intake_step_keeps_the_profile_and_the_brief_and_plan_copy_it(monkeypatch):
    c, asked = run_intake(monkeypatch, R1, R1_FACTS + [fact("branches", "7", "invented seven")])
    assert {f.key for f in c.profile} == {"fulfilment", "delivery_radius_km", "branches", "menu_categories"}
    assert "dropped_unverified_fact:branches" in c.input_flags and "FACT KEYS" in asked[0]
    cat = load_catalogue()
    brief = briefs.draft_brief(c, cat)
    assert [(f.key, f.value) for f in brief.profile] == [(f.key, f.value) for f in c.profile]
    assert brief.profile[0] is not c.profile[0]                                           # a copy, not the same object
    for words in ("5KM", "two branches"):                                                  # values stay out of model views
        assert words not in str(briefs.brief_view_for_model(brief))
    assert BuildPlan().profile == []                                                       # empty by default


def test_the_plan_gets_an_exact_copy_of_the_brief_profile():
    from test_planning import built_plan, salon_brief
    brief = salon_brief()
    brief.profile, _ = profile.facts_from_model(R1_FACTS, R1)
    _, plan = built_plan(brief)
    assert [f.model_dump() for f in plan.profile] == [f.model_dump() for f in brief.profile] and plan.profile[0] is not brief.profile[0]
    assert "profile" not in nodes_planning_view(brief)


def nodes_planning_view(brief) -> dict:
    from agents.planning import nodes as planning_nodes
    return planning_nodes._brief_view({"brief": brief})


def test_old_saved_states_without_a_profile_still_load():
    old = ClarificationState().model_dump(mode="json")
    old.pop("profile")
    assert ClarificationState.model_validate(old).profile == []
    assert ("agents.state", "BusinessFact") in msgpack_allowlist()
