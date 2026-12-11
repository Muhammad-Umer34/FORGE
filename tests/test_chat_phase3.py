"""
Plan B phase 3 (D-458 to D-462): one chat path, a readiness check instead of fixed slots, refusals only for what FORGE
never builds, custom parts that keep their structure, free facts and the business's locale. Plain code, no model.
"""
import pytest

from agents.clarification import brief as briefs
from agents.clarification.graph import build_clarification_graph
from test_chat_tools import CAT, box, call, refused

# Wishes that FORGE builds (ready or custom). None of them may be refused.
MUST_NOT_REFUSE = [
    "a countdown to our grand opening", "a fee calculator for maths tuition", "a quiz that suggests a course",
    "a 360 tour of the showroom", "a list of upcoming classes", "show our branches on a map",
    "a price list with filters", "a timetable for each batch", "a page about our teachers", "an FAQ section",
    "a gallery of finished projects", "a form to request a quote", "let parents book a trial class",
    "a menu with photos", "show our opening hours", "a newsletter signup box", "a careers page with openings",
    "a testimonials section", "a size guide table", "a BMI calculator", "a loan repayment calculator",
    "a checklist for new students", "a list of past results", "a team page with photos", "an events calendar page",
    "a downloadable brochure link", "show prices in a table", "a contact form for bulk orders",
    "a branch finder by city name", "a page per service",
]
# Wishes FORGE never builds.
MUST_REFUSE = [
    "take card payments online", "a shopping cart and checkout", "customer login accounts",
    "an AI chatbot on the site", "a mobile app for customers", "sync with our POS system",
    "automatic WhatsApp messages to customers", "live delivery tracking for riders", "show our Google reviews",
    "an admin panel inside the website",
]


@pytest.mark.parametrize("wish", MUST_NOT_REFUSE)
def test_buildable_wishes_are_never_refused(wish):
    b = box(f"I run a small business. I want {wish}.")
    assert b._cannot(wish) is None
    out = call(b, "add_part", kind="custom", owner_words=wish, name=wish[:40], shows=wish, visitor_action="Visitors use it",
               page="Home")
    assert not refused(out), out.content


@pytest.mark.parametrize("wish", MUST_REFUSE)
def test_impossible_wishes_are_refused(wish):
    b = box(f"I run a small business. I want {wish}.")
    cap = b._cannot(wish)
    assert cap is not None and cap.capability_id in CAT.impossible_capabilities(), wish


def test_custom_ok_capability_is_offered_as_a_custom_part_not_refused():
    out = call(box("We want a countdown timer to the sale."), "look_up", kind="limit", need="countdown timer")
    assert "CUSTOM PART" in out.content and "CANNOT: countdown" not in out.content


def test_custom_part_keeps_page_action_and_data_in_the_brief():
    b = box("I teach maths. I want a fee calculator on the Fees page.")
    out = call(b, "add_part", kind="custom", owner_words="a fee calculator on the Fees page", name="Fee calculator",
               shows="monthly fee by subject count", visitor_action="Parents pick subjects and see the fee", page="Fees",
               needs_data=False)
    assert not refused(out)
    call(b, "save_business", owner_words="I teach maths", what="maths tuition", goal="Show fees and take enquiries")
    f = next(x for x in briefs.draft_brief(b.c, CAT).features if x.tier == "custom")
    assert (f.page, f.visitor_action, f.needs_data) == ("Fees", "Parents pick subjects and see the fee", False)


def test_a_free_fact_is_saved_with_its_label_and_shown_on_the_summary():
    b = box("We have free parking behind the shop.")
    out = call(b, "record", kind="fact", key="parking", label="Parking", value="Free, behind the shop",
               owner_words="free parking behind the shop")
    assert not refused(out) and any(p.key == "parking" and p.label == "Parking" for p in b.c.profile)
    assert refused(call(b, "record", kind="fact", key="Bad Key", label="x", value="y", owner_words="free parking"))
    call(b, "save_business", owner_words="the shop", what="shop", goal="Show the shop")
    brief = briefs.draft_brief(b.c, CAT)
    assert any(h.asked.startswith("Parking:") for h in brief.heard)


def test_locale_is_checked_and_reaches_the_brief():
    b = box("Our bakery is in Manchester.")
    out = call(b, "save_business", owner_words="Our bakery is in Manchester", what="bakery", goal="Show cakes",
               country_code="+44", currency="£", time_zone="Europe/London", language="en")
    assert "Not saved" not in out.content
    assert b.c.locale.country_code == "44" and b.c.locale.time_zone == "Europe/London"
    bad = call(b, "save_business", owner_words="Our bakery", time_zone="Mars/Base")
    assert "time_zone must be" in bad.content and b.c.locale.time_zone == "Europe/London"
    assert briefs.draft_brief(b.c, CAT).locale.currency == "£"


def test_readiness_needs_only_a_purpose():
    b = box("I run a small business. I want a page about my work.")
    assert "what the site is for" in call(b, "reply", kind="summary").content
    call(b, "save_business", owner_words="I run a small business", what="small business", goal="Show my work",
         visitors_only_read=False)
    assert briefs.readiness_gaps(b.c, briefs.draft_brief(b.c, CAT)) == []


def test_the_graph_has_only_the_chat_path():
    nodes = set(build_clarification_graph().get_graph().nodes) if callable(build_clarification_graph) else set()
    assert "agent_turn" in nodes and not {"intake", "select_question", "ask_user", "interpret_answer"} & nodes


def test_draft_notes_never_reach_the_owner():                                   # SL-14
    from agents.clarification.policy import owner_reason
    assert owner_reason("Forms store submissions. Confirm whether email notifications exist.") == "Forms store submissions."
    b = box("Send every form to my Google Sheet automatically.")
    cap = CAT.capabilities["automation-webhooks-spreadsheet-sync"]
    assert "Confirm" not in b._cannot_text(cap)


def test_a_refusal_says_why_the_nearest_thing_and_that_the_rest_is_built():
    b = box("I run a bakery. Customers should pay by card online.")
    call(b, "save_business", owner_words="I run a bakery", what="bakery", goal="Show cakes")
    call(b, "flag", kind="not_included", text="card payments", reason="", owner_words="pay by card online",
         capability_id="online-payments")
    line = next(h for h in briefs.draft_brief(b.c, CAT).heard if h.asked == "card payments")
    assert line.status == "Not possible" and "rest of your site is built" in line.detail


def test_a_custom_part_can_be_removed():                                        # KI-13
    b = box("I want a fee calculator. Actually remove the fee calculator.")
    call(b, "add_part", kind="custom", owner_words="I want a fee calculator", name="Fee calculator", shows="fees",
         visitor_action="Visitors pick subjects", page="Fees")
    assert not refused(call(b, "remove_part", id="Fee calculator", owner_words="remove the fee calculator"))
    call(b, "save_business", owner_words="I want a fee calculator", what="tuition", goal="Show fees")
    assert not [f for f in briefs.draft_brief(b.c, CAT).features if f.tier == "custom"]


def test_baseline_defaults_are_suggested_not_added_once_the_owner_asked_for_parts():   # D-463
    from agents.clarification import grounding
    from agents.state import Limits
    b = box("A bakery. Customers order cakes on the site.")
    call(b, "save_business", owner_words="A bakery", what="bakery", goal="Take cake orders")
    call(b, "add_part", kind="library", feature_id="order-request", owner_words="Customers order cakes on the site")
    on_site = dict(grounding.site_feature_ids(b.c, CAT))
    grounding.propose_extras(b.c, CAT, Limits())
    suggested = {e.feature_id for e in b.c.proposed_extras}
    assert "about-story" not in on_site and "about-story" in suggested


def test_an_email_or_shop_name_in_the_chat_is_never_a_style_reference():      # KI-10
    b = box("Email me at info@cakes.pk, we also sell on Daraz.pk store.")
    call(b, "save_business", owner_words="we also sell on Daraz.pk store", what="bakery", goal="Show cakes")
    assert b.c.reference_url is None and briefs.draft_brief(b.c, CAT).style_reference is None


def test_a_one_page_wish_gives_a_brief_with_only_home():
    """D-475: the owner's "one page only" is a fact the brief and the planner both follow."""
    from agents.clarification import brief as briefs, grounding
    from agents.clarification.profile import BusinessFact
    from agents.planning.assemble import one_page
    b = box("A launch page for our new product: one page only, a countdown to launch day and an email sign-up.")
    call(b, "add_custom_part", name="Launch countdown", what_it_does="Counts down to launch day.",
         owner_words="a countdown to launch day", page="launch")
    b.c.profile.append(BusinessFact(key="single_page", label="Whole site on one page", value="yes",
                                    owner_words="one page only", source="said"))
    assert grounding.site_pages(b.c, CAT) == ["home"]
    draft = briefs.draft_brief(b.c, CAT)
    assert [p["name"] for p in draft.pages] == ["home"] and one_page(draft)
    assert all(f.page == "home" for f in draft.features if f.tier == "custom")
