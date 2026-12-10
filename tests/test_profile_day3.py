"""Nothing silently dropped (clarification quality plan, Day 3). Recorded model answers, no paid call."""
import dataclasses
import json
import re
from pathlib import Path

from agents.catalogue import load_catalogue
from agents.clarification import brief as briefs
from agents.clarification import grounding, profile, prompts, slots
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


# ---------------------------------------------------------------- (c) branches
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
def test_plan_check_31_wants_the_field_in_the_plan():
    brief, plan = built_plan(salon_brief())
    brief.covered = [CoveredRequest(asked="hide an item", field="listings.visible", how="x")]
    assert any(p.startswith("31:") for p in checks._data_model(plan, brief, LIMITS))
    entities, _ = data_patterns.expand([{"pattern": "catalogue", "switches": {}}], {})
    plan.data_entities += entities
    assert not any(p.startswith("31:") for p in checks._data_model(plan, brief, LIMITS))


# ---------------------------------------------------------------- (b) the review form
# The question kind "R" (a wish met halfway, with two choices) is kept for capabilities that FORGE can really meet
# in both ways. The review form is not one yet (live fix round 1): it is tested here with a made-up choice.
OLD_ASK = {"text": "Visitors can't post reviews straight onto your site. How should reviews work?",
           "options": [{"id": "inbox", "label": "Customers send me a review through a form, and I choose which ones to show",
                        "recommended": True, "add": ["contact-form", "testimonials"]},
                       {"id": "owner", "label": "Only reviews I add myself", "add": ["testimonials"]}]}
ASK_CAT = dataclasses.replace(CAT, capabilities={
    **CAT.capabilities, "user-generated-content": dataclasses.replace(CAT.capabilities["user-generated-content"], ask=OLD_ASK)})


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


def test_the_switch_is_on_in_the_catalogue_now_that_the_review_form_is_built():       # Day 4 flipped it
    cap = CAT.capabilities["visitor-reviews"]
    assert cap.ask and cap.held_ask is None and [o["id"] for o in cap.ask["options"]] == ["approve", "owner"]

