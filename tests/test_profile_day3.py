"""Nothing silently dropped (clarification quality plan, Day 3). Recorded model answers, no paid call."""
import dataclasses
import json
import re
from pathlib import Path

from agents.catalogue import load_catalogue
from agents.clarification import brief as briefs
from agents.clarification import grounding, profile, prompts, slots
from agents.clarification.schemas import IntakeItem
from agents.planning import checks, data_patterns
from agents.planning.content_schema import needs_of
from agents.state import ClarificationState, CoveredRequest, Limits, PlannedComponent

from test_profile import R1, R1_FACTS, fact
from test_planning import built_plan, salon_brief

CAT = load_catalogue()
LIMITS = Limits()
HIDE = ("each menu item can be made unavailable so it does not show on my site",
        "an option to make it unavailable so then it will not appear on my site")


def owner(raw, text=R1, business="restaurant") -> ClarificationState:
    c = ClarificationState(slots=slots.init_slots(), business_type=business)
    c.profile, _ = profile.facts_from_model(raw, text)
    slots.get_slot(c, "purpose").status = "answered"
    return c


def item(text, evidence, **kw) -> IntakeItem:
    return IntakeItem(text=text, kind="feature", evidence=evidence, **{"fit_decision": "fits", **kw})


# ---------------------------------------------------------------- (c) branches
def test_two_branches_make_the_location_map_part_of_the_site():
    c = owner(R1_FACTS)
    grounding.ground_items(c, CAT)
    assert "location-map" in {m.feature_id for m in c.matches}
    assert dict(grounding.site_feature_ids(c, CAT))["location-map"] == "user_stated"
    assert "location-map" not in {e.feature_id for e in c.proposed_extras}


def test_one_branch_or_a_half_sure_one_does_not():
    for facts in ([fact("branches", "1", "two branches")], [fact("branches", "2", "two branches", certain=False)]):
        c = owner(facts)
        grounding.ground_items(c, CAT)
        assert "location-map" not in {m.feature_id for m in c.matches}


def test_the_branches_list_is_asked_on_the_business_details_form():
    section = PlannedComponent(section_id="home.location-map", page="home", feature_id="location-map", component_id="location-map")
    branches = next(n for n in needs_of(section, {}) if n["name"] == "branches")
    assert branches["kind"] == "list" and not branches["required"]
    assert [f["name"] for f in branches["item_fields"]] == ["name", "address", "cityStateZip", "phone", "hours"]
    source = (Path(__file__).resolve().parents[1] / "components" / "LocationMap.tsx").read_text(encoding="utf-8")
    assert "branches?: BranchItem[]" in source and "branchList.length >= 2" in source and "address = " in source   # old props stay


def test_the_nearest_branch_note_is_in_owner_words_and_branches_are_not_unsupported():
    cap = CAT.capabilities["nearest-branch-finder"]
    assert "Confirm" not in cap.reason and "multiple-branches-locator" not in CAT.capabilities
    assert "multiple branches" not in " ".join(cap.phrases)


def test_no_internal_note_reaches_owner_facing_text():
    """Reasons and alternatives of the unsupported list are shown to owners: no component ids, no notes to developers."""
    ids = set(CAT.components) | set(CAT.features)
    bad = []
    for cap in CAT.capabilities.values():
        texts = [cap.reason, cap.alternative_text] + [o["label"] for o in (cap.ask or {}).get("options", [])] \
                + [(cap.ask or {}).get("text", "")]
        for text in texts:
            if re.search(r"\b(confirm how|todo|tbd|component|tier|library)\b", text, re.I) or any(
                    re.search(rf"\b{re.escape(i)}\b", text) for i in ids if "-" in i):
                bad.append((cap.capability_id, text))
    assert bad == []


def test_the_model_sees_more_phrases_of_each_capability():
    assert max(len(c.phrases) for c in CAT.capabilities.values()) > 4
    line = next(l for l in CAT.unsupported_summary().splitlines() if l.startswith("- admin-dashboard-cms"))
    assert "staff login" in line                                           # the eighth phrase


# ---------------------------------------------------------------- (d) suggestions follow the request
def test_social_links_are_not_suggested_without_an_account_and_name_it_when_given():
    c = owner([], business="restaurant")
    grounding.propose_extras(c, CAT, Limits(max_extras_shown=20))
    assert "social-links" not in {e.feature_id for e in c.proposed_extras}
    text = "Our Instagram is @spicehouse"
    c = owner([fact("instagram", "@spicehouse", "Instagram is @spicehouse")], text)
    grounding.propose_extras(c, CAT, Limits(max_extras_shown=20))
    extra = next(e for e in c.proposed_extras if e.feature_id == "social-links")
    assert extra.reason == 'You mentioned "Instagram is @spicehouse", so we can link it'


def test_the_restaurant_request_is_not_offered_the_map_it_already_needs():
    c = owner(R1_FACTS)
    grounding.add_implied(c, CAT)
    grounding.propose_extras(c, CAT, Limits(max_extras_shown=20))
    assert "location-map" not in {e.feature_id for e in c.proposed_extras}
    assert "location-map" in {f for f, _ in grounding.site_feature_ids(c, CAT)}


# ---------------------------------------------------------------- (a) a request an existing field already does
def covered(c, ids=("menu-catalog",)):
    c.requested_items = []
    grounding.items_from_model(c, [item("hide an unavailable item", HIDE[1], candidate_feature_id=ids[0],
                                         candidate_capability_id="admin-dashboard-cms", covered_by="listings.visible")], R1)
    grounding.items_from_model(c, [], R1)
    grounding.ground_items(c, CAT)
    return c.requested_items[0]


def test_a_request_that_a_real_field_covers_is_not_marked_unsupported():
    c = owner(R1_FACTS)
    c.requested_items = []
    flags = grounding.items_from_model(c, [item("hide an unavailable item", "make it unavailable so then it will not appear",
                                                candidate_capability_id="admin-dashboard-cms", covered_by="listings.visible")], R1)
    assert flags == []
    c.requested_items[0].candidate_feature_id = "menu-catalog"
    grounding.ground_items(c, CAT)
    got = c.requested_items[0]
    assert (got.resolution, got.resolved_to) == ("covered", "listings.visible")
    brief = briefs.draft_brief(c, CAT)
    assert brief.unsupported == []
    assert brief.covered[0].asked == "hide an unavailable item" and "Shown on the site" in brief.covered[0].how
    assert "Already covered by your site: hide an unavailable item." in brief.clarified_text
    shown = briefs.confirmation_payload(brief, c, LIMITS, True)
    assert shown["covered_notice"] == [{"asked": "hide an unavailable item", "how": brief.covered[0].how}]
    assert "hide an unavailable item" in str(briefs.brief_view_for_model(brief)["ALREADY COVERED"])


def test_a_field_the_site_does_not_have_is_not_accepted():
    for field in ("listings.shiny", "ghosts.visible", "", None):
        c = owner(R1_FACTS)
        c.requested_items = []
        grounding.items_from_model(c, [item("hide it", "make it unavailable so then it will not appear",
                                            candidate_feature_id="menu-catalog", candidate_capability_id="admin-dashboard-cms",
                                            covered_by=field)], R1)
        grounding.ground_items(c, CAT)
        assert c.requested_items[0].resolution == "unsupported"            # the old path, never a guess


def test_a_field_of_a_recipe_the_site_does_not_use_is_not_accepted():
    c = owner(R1_FACTS)
    c.requested_items = []
    grounding.items_from_model(c, [item("hide it", "make it unavailable so then it will not appear",
                                        candidate_feature_id="booking", covered_by="listings.visible")], R1)
    grounding.ground_items(c, CAT)
    assert c.requested_items[0].resolution == "feature"                     # built as the booking, never "covered"


def test_plan_check_31_wants_the_field_in_the_plan():
    brief, plan = built_plan(salon_brief())
    brief.covered = [CoveredRequest(asked="hide an item", field="listings.visible", how="x")]
    assert any(p.startswith("31:") for p in checks._data_model(plan, brief, LIMITS))
    entities, _ = data_patterns.expand([{"pattern": "catalogue", "switches": {}}], {})
    plan.data_entities += entities
    assert not any(p.startswith("31:") for p in checks._data_model(plan, brief, LIMITS))


def test_the_prompt_lists_the_existing_fields():
    help_text = data_patterns.switch_help()
    assert '- listings.visible: "Shown on the site"' in help_text and "- catalogue_items.available:" in help_text
    user = prompts.intake_user("hello", "", "", "", help_text)
    assert "EXISTING FIELDS" in user and "EXISTING FIELDS" not in prompts.intake_user("hello", "", "")
    assert "covered_by" in prompts.INTAKE_SYSTEM


# ---------------------------------------------------------------- (b) the review form
# The question kind "R" (a wish met halfway, with two choices) is kept for capabilities that FORGE can really meet
# in both ways. The review form is not one yet (live fix round 1): it is tested here with a made-up choice.
OLD_ASK = {"text": "Visitors can't post reviews straight onto your site. How should reviews work?",
           "options": [{"id": "inbox", "label": "Customers send me a review through a form, and I choose which ones to show",
                        "recommended": True, "add": ["contact-form", "testimonials"]},
                       {"id": "owner", "label": "Only reviews I add myself", "add": ["testimonials"]}]}
ASK_CAT = dataclasses.replace(CAT, capabilities={
    **CAT.capabilities, "user-generated-content": dataclasses.replace(CAT.capabilities["user-generated-content"], ask=OLD_ASK)})


def review_state() -> tuple[ClarificationState, str]:
    c = owner(R1_FACTS)
    c.requested_items = []
    grounding.items_from_model(c, [item("a form where customers add their reviews", "a form for customers where they will add their reviews",
                                        candidate_capability_id="user-generated-content")], R1)
    grounding.ground_items(c, ASK_CAT)
    return c, c.requested_items[0].item_id


def test_the_review_form_becomes_a_question_with_two_plain_choices():
    c, item_id = review_state()
    assert c.requested_items[0].resolution == "unsupported"
    gap = next(g for g in slots.open_gaps(c, ASK_CAT, LIMITS) if g.kind == "R")
    q = slots.build_question(gap, c, ASK_CAT, LIMITS)
    assert q.text == "Visitors can't post reviews straight onto your site. How should reviews work?"
    assert [(o.option_id, o.recommended) for o in q.options] == [("inbox", True), ("owner", False)]
    assert q.options[0].label.startswith("Customers send me a review through a form") and q.allow_you_decide


def test_choosing_the_inbox_keeps_the_review_form_and_the_testimonials():
    c, _ = review_state()
    q = slots.build_question(next(g for g in slots.open_gaps(c, ASK_CAT, LIMITS) if g.kind == "R"), c, ASK_CAT, LIMITS)
    c.questions.append(q)
    slots.apply_option_answer(c, q, ["inbox"], ASK_CAT)
    assert {"contact-form", "testimonials"} <= {m.feature_id for m in c.matches}
    brief = briefs.draft_brief(c, ASK_CAT)
    assert brief.unsupported == [] and not [g for g in slots.open_gaps(c, ASK_CAT, LIMITS) if g.kind == "R"]


def test_choosing_only_my_own_reviews_keeps_the_testimonials_and_no_form():
    c, _ = review_state()
    q = slots.build_question(next(g for g in slots.open_gaps(c, ASK_CAT, LIMITS) if g.kind == "R"), c, ASK_CAT, LIMITS)
    c.questions.append(q)
    slots.apply_option_answer(c, q, ["owner"], ASK_CAT)
    assert "testimonials" in {m.feature_id for m in c.matches} and "contact-form" not in {m.feature_id for m in c.matches}


def test_you_decide_and_the_question_limit_both_give_the_recommended_choice_with_a_note():
    c, _ = review_state()
    q = slots.build_question(next(g for g in slots.open_gaps(c, ASK_CAT, LIMITS) if g.kind == "R"), c, ASK_CAT, LIMITS)
    c.questions.append(q)
    slots.apply_you_decide(c, q, ASK_CAT)
    assert {"contact-form", "testimonials"} <= {m.feature_id for m in c.matches}
    assert c.assumptions[0].text.endswith("(chosen for you)")
    c, _ = review_state()
    slots.apply_defaults(c, ASK_CAT, LIMITS)
    assert {"contact-form", "testimonials"} <= {m.feature_id for m in c.matches}
    assert briefs.draft_brief(c, ASK_CAT).unsupported == []


def test_the_review_form_is_not_offered_as_a_choice_the_site_cannot_build():
    c = owner(R1_FACTS)
    c.requested_items = []
    grounding.items_from_model(c, [item("a form where customers add their reviews", "a form for customers where they will add their reviews",
                                        candidate_capability_id="user-generated-content")], R1)
    grounding.ground_items(c, CAT)
    assert c.requested_items[0].resolution == "unsupported"
    assert CAT.capabilities["user-generated-content"].ask is None
    assert not [g for g in slots.open_gaps(c, CAT, LIMITS) if g.kind == "R"]            # no question about it
    line = next(h for h in briefs.heard_lines(c, CAT, briefs.draft_brief(c, CAT)) if h.asked.startswith("a form where"))
    assert line.status == "Not possible" and "planned for later" in line.detail      # said plainly, with what you get


def test_the_refusal_reason_is_in_owner_words():
    cap = CAT.capabilities["user-generated-content"]
    assert cap.reason == "Visitors cannot send reviews or post anything through a form on your site yet."
    assert json.loads((Path(__file__).resolve().parents[1] / "components" / "unsupported_capabilities.json")
                      .read_text(encoding="utf-8"))


# ---------------------------------------------------------------- visitor reviews behind one switch (agent-plumbing Day 3)
def _reviews_cat(available: bool):
    """The catalogue with the `available` switch of `visitor-reviews` on or off, as components/unsupported_capabilities.json sets it."""
    cap = CAT.capabilities["visitor-reviews"]
    ask = cap.ask or cap.held_ask
    return dataclasses.replace(CAT, capabilities={**CAT.capabilities, "visitor-reviews": dataclasses.replace(
        cap, ask=ask if available else None, held_ask=None if available else ask)})


def _review_wish(cat):
    c = owner(R1_FACTS)
    c.requested_items = []
    grounding.items_from_model(c, [item("a form where customers add their reviews", "a form for customers where they will add their reviews",
                                        candidate_capability_id="visitor-reviews")], R1)
    grounding.ground_items(c, cat)
    return c


def test_the_switch_is_on_in_the_catalogue_now_that_the_review_form_is_built():       # Day 4 flipped it
    cap = CAT.capabilities["visitor-reviews"]
    assert cap.ask and cap.held_ask is None and [o["id"] for o in cap.ask["options"]] == ["approve", "owner"]


def test_with_the_switch_off_the_owner_gets_the_honest_wording_and_no_question():
    off = _reviews_cat(False)
    assert off.capabilities["visitor-reviews"].ask is None
    c = _review_wish(off)
    assert not [g for g in slots.open_gaps(c, off, LIMITS) if g.kind == "R"]
    line = next(h for h in briefs.heard_lines(c, off, briefs.draft_brief(c, off)) if h.asked.startswith("a form where"))
    assert line.status == "Not possible" and "planned for later" in line.detail


def test_forum_and_comments_stay_not_possible_in_both_states():
    for cat in (_reviews_cat(False), _reviews_cat(True)):
        c = owner(R1_FACTS)
        c.requested_items = []
        grounding.items_from_model(c, [item("a form where customers add their reviews", "a form for customers where they will add their reviews",
                                            candidate_capability_id="user-generated-content")], R1)
        grounding.ground_items(c, cat)
        assert c.requested_items[0].resolution == "unsupported"
        assert not [g for g in slots.open_gaps(c, cat, LIMITS) if g.kind == "R"]


def test_with_the_switch_on_reviews_become_one_question_and_approval_is_recorded():
    cat = _reviews_cat(True)
    c = _review_wish(cat)
    q = slots.build_question(next(g for g in slots.open_gaps(c, cat, LIMITS) if g.kind == "R"), c, cat, LIMITS)
    assert [(o.option_id, o.recommended) for o in q.options] == [("approve", True), ("owner", False)]
    assert "approve" in q.options[0].label
    c.questions.append(q)
    slots.apply_option_answer(c, q, ["approve"], cat)
    assert "testimonials" in {m.feature_id for m in c.matches}
    assert grounding.fact_value(c, "visitor_reviews") == "approve"
    brief = briefs.draft_brief(c, cat)
    assert brief.unsupported == [] and data_patterns.wants_reviews(brief)
    line = next(h for h in briefs.heard_lines(c, cat, brief) if h.asked.startswith("a form where"))
    assert line.status != "Not possible"


def test_choosing_only_my_own_reviews_records_no_approval():
    cat = _reviews_cat(True)
    c = _review_wish(cat)
    q = slots.build_question(next(g for g in slots.open_gaps(c, cat, LIMITS) if g.kind == "R"), c, cat, LIMITS)
    c.questions.append(q)
    slots.apply_option_answer(c, q, ["owner"], cat)
    assert grounding.fact_value(c, "visitor_reviews") is None and not data_patterns.wants_reviews(briefs.draft_brief(c, cat))


def test_you_decide_gives_the_recommended_approval():
    cat = _reviews_cat(True)
    c = _review_wish(cat)
    slots.apply_defaults(c, cat, LIMITS)
    assert grounding.fact_value(c, "visitor_reviews") == "approve"
