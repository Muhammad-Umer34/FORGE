"""The capability sheet (forge-chatbot plan, Day 1): one honest list of what FORGE gives every site, what it can only
half do and what it cannot do. Recorded model answers and code checks only, no paid call."""
import re

import pytest

from agents.catalogue import load_catalogue
from agents.clarification import brief as briefs
from agents.clarification import grounding, prompts, slots
from agents.clarification.schemas import IntakeItem
from agents.state import ClarificationState, Limits

CAT = load_catalogue()
LIMITS = Limits()


def owner(business="restaurant") -> ClarificationState:
    c = ClarificationState(slots=slots.init_slots(), business_type=business)
    slots.get_slot(c, "purpose").status = "answered"
    return c


def ground(text, evidence, **kw) -> tuple[ClarificationState, object]:
    c = owner()
    item = IntakeItem(text=text, kind="feature", evidence=evidence, **{"fit_decision": "fits", **kw})
    grounding.items_from_model(c, [item], evidence)
    grounding.ground_items(c, CAT)
    return c, c.requested_items[0]


# ---------------------------------------------------------------- the sheet itself
def test_the_sheet_has_the_three_groups_and_no_id_is_used_twice():
    assert {"owner-dashboard-status", "owner-dashboard-lists", "no-admin-panel", "special-part"} <= set(CAT.provided)
    assert len(CAT.halfway) >= 3
    ids = set(CAT.provided) | {h.halfway_id for h in CAT.halfway}
    assert not ids & set(CAT.capabilities)                       # one id never means can do and cannot do
    sheet = CAT.capability_sheet()
    assert sheet.index("FORGE ALSO GIVES EVERY SITE") < sheet.index("HALFWAY") < sheet.index("UNSUPPORTED LIST")
    assert CAT.unsupported_summary() in sheet                    # the cannot list is the same text, not a copy
    assert CAT.version.endswith(CAT.sheet_hash) and CAT.sheet_hash


def test_the_sheet_speaks_plain_words_to_the_owner():
    ids = set(CAT.features) | set(CAT.components)
    bad = []
    for text in [p.name + " " + p.what for p in CAT.provided.values()] + [h.need + " " + h.offer for h in CAT.halfway]:
        if re.search(r"\b(todo|tbd|component|tier|library|schema|api)\b", text, re.I) or any(
                re.search(rf"\b{re.escape(i)}\b", text) for i in ids if "-" in i):
            bad.append(text)
    assert bad == []


def test_only_requests_for_exactly_what_forge_gives_can_be_covered():
    assert grounding.covered_by_forge("owner-dashboard-status", CAT)
    assert grounding.covered_by_forge("owner-dashboard-lists", CAT)
    assert not grounding.covered_by_forge("no-admin-panel", CAT)        # information only
    assert not grounding.covered_by_forge("special-part", CAT)
    assert not grounding.covered_by_forge("made-up-id", CAT) and not grounding.covered_by_forge("", CAT)


def test_every_prompt_that_judges_fit_gets_the_sheet():
    _, features, sheet = prompts.fit_blocks(ClarificationState(), CAT)
    assert sheet == CAT.capability_sheet()
    for user in (prompts.intake_user("a salon", features, sheet),
                 prompts.wish_user("a salon", "a menu", [], 0, 2, [], "", features, sheet),
                 prompts.edit_user([], "add a map", features, sheet)):
        assert "FORGE ALSO GIVES EVERY SITE" in user and "HALFWAY" in user and "UNSUPPORTED LIST" in user
        assert user.count("UNSUPPORTED LIST (id: example phrases. Why FORGE cannot build it):") == 1
    assert "UNSUPPORTED LIST" not in prompts.edit_user([], "add a map", features)         # still left out when not given
    bare = prompts.intake_user("a salon", features, "- x: y. Why not: z")                   # an older caller
    assert "UNSUPPORTED LIST (id: example phrases. Why FORGE cannot build it):\n- x: y" in bare


# ---------------------------------------------------------------- the two entries that were wrong
@pytest.mark.parametrize("words", [
    "manage orders in a dashboard",
    "order tracking with status updates from a dashboard",
    "I want to update the status of each booking from my phone",
    "staff will mark every prescription order as ready in the dashboard",
])
def test_managing_orders_or_their_status_is_not_an_admin_panel_or_tracking_limit(words):
    assert grounding._phrase_capability(words, CAT) is None


@pytest.mark.parametrize("words,capability", [
    ("I want an admin panel for my website", "admin-dashboard-cms"),
    ("a CMS so I can edit the site myself", "admin-dashboard-cms"),
    ("customers should be able to track my order on a page", "customer-order-status-page"),
    ("an order status page for customers", "customer-order-status-page"),
    ("show where the rider is on a map, live delivery tracking", "inventory-delivery-tracking"),
    ("show stock levels for every product", "inventory-delivery-tracking"),
])
def test_what_is_really_not_built_still_matches_its_entry(words, capability):
    assert grounding._phrase_capability(words, CAT) == capability


def test_the_admin_panel_reason_says_where_the_owner_manages_things():
    admin = CAT.capabilities["admin-dashboard-cms"]
    assert "no admin panel" in admin.reason.lower() and "status" in admin.reason and "dashboard" in admin.reason
    assert "back office" not in admin.phrases and "manage orders in a dashboard" not in admin.phrases
    tracking = CAT.capabilities["customer-order-status-page"]
    assert "dashboard" in tracking.alternative_text and "WhatsApp" in tracking.alternative_text
    assert "status" in tracking.reason


# ---------------------------------------------------------------- a request for what FORGE already gives
def test_changing_order_status_in_the_dashboard_is_already_done_not_a_special_feature():
    c, item = ground("update the status of orders from a dashboard", "status updates from a dashboard",
                     covered_by="owner-dashboard-status")
    assert (item.resolution, item.resolved_to) == ("covered", "owner-dashboard-status")
    assert grounding.custom_items(c) == [] and "custom_item" not in c.risk_flags
    brief = briefs.draft_brief(c, CAT)
    assert brief.unsupported == []
    assert brief.covered[0].asked == "update the status of orders from a dashboard"
    assert "dashboard" in brief.covered[0].how
    line = next(h for h in briefs.heard_lines(c, CAT, brief) if h.asked.startswith("update the status"))
    assert line.status == "Included" and "Already part of your site" in line.detail


def test_the_same_holds_for_any_business():
    for business in ("pharmacy", "tailor", "tuition centre"):
        c = owner(business)
        grounding.items_from_model(c, [IntakeItem(text="see my bookings and mark them done", kind="feature",
                                                  evidence="mark them done", fit_decision="fits",
                                                  covered_by="owner-dashboard-status")], "mark them done")
        grounding.ground_items(c, CAT)
        assert c.requested_items[0].resolution == "covered", business


def test_an_information_only_entry_or_an_unknown_id_is_never_taken_as_covered():
    for wrong in ("no-admin-panel", "special-part", "not-an-id"):
        _, item = ground("an admin area", "an admin area", covered_by=wrong)
        assert item.resolution != "covered", wrong


def test_an_admin_panel_request_is_still_told_not_possible_with_the_dashboard_offer():
    c, item = ground("an admin panel", "an admin panel", candidate_capability_id="admin-dashboard-cms")
    assert (item.resolution, item.resolved_to) == ("unsupported", "admin-dashboard-cms")
    brief = briefs.draft_brief(c, CAT)
    line = next(h for h in briefs.heard_lines(c, CAT, brief) if h.asked == "an admin panel")
    assert line.status == "Not possible" and "FORGE dashboard" in line.detail
