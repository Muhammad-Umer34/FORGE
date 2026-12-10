"""The capability sheet (forge-chatbot plan, Day 1): one honest list of what FORGE gives every site, what it can only
half do and what it cannot do. Recorded model answers and code checks only, no paid call."""
import re

import pytest

from agents.catalogue import load_catalogue
from agents.clarification import brief as briefs
from agents.clarification import grounding, prompts, slots
from agents.state import ClarificationState, Limits

CAT = load_catalogue()
LIMITS = Limits()


def owner(business="restaurant") -> ClarificationState:
    c = ClarificationState(slots=slots.init_slots(), business_type=business)
    slots.get_slot(c, "purpose").status = "answered"
    return c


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
    ("show where the rider is on a map, live delivery tracking", "inventory-delivery-tracking"),
    ("show stock levels for every product", "inventory-delivery-tracking"),
])
def test_what_is_really_not_built_still_matches_its_entry(words, capability):
    assert grounding._phrase_capability(words, CAT) == capability


def test_the_admin_panel_reason_says_where_the_owner_manages_things():
    admin = CAT.capabilities["admin-dashboard-cms"]
    assert "no admin panel" in admin.reason.lower() and "status" in admin.reason and "dashboard" in admin.reason
    assert "back office" not in admin.phrases and "manage orders in a dashboard" not in admin.phrases
    assert "customer-order-status-page" not in CAT.capabilities           # D-326: a visitor page is now provided
    assert "visitor-pages" in CAT.provided and "add_part (kind visitor_lookup)" in CAT.provided["visitor-pages"].what


# ---------------------------------------------------------------- a request for what FORGE already gives