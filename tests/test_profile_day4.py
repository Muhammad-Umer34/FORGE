"""An honest summary and fewer generic questions (clarification quality plan, Day 4). Recorded outputs, no paid call."""
from datetime import datetime, timezone

from agents.catalogue import load_catalogue
from agents.clarification import brief as briefs
from agents.clarification import grounding, nodes, profile, slots
from agents.clarification.schemas import BriefReview, IntakeItem
from agents.gateway import CallUsage
from agents.state import ClarificationState, Limits, RequestedItem, RequestInfo, RunConfig

from test_profile import R1, R1_FACTS, fact

CAT = load_catalogue()
LIMITS = Limits()


def item(text, evidence, **kw) -> IntakeItem:
    return IntakeItem(text=text, kind="feature", evidence=evidence, **{"fit_decision": "fits", **kw})


# R1's requests as the intake step would record them, the words copied from the request
R1_ITEMS = [
    item("display my menu", "display my menu", candidate_feature_id="menu-catalog"),
    item("business hours", "business hours", candidate_feature_id="opening-hours"),
    item("a form where customers add their reviews", "a form for customers where they will add their reviews",
         candidate_capability_id="user-generated-content"),
    item("show the reviews we got so far", "show our customers reviews that we got so far", candidate_feature_id="testimonials"),
    item("menu in categories with several items each", "my menu is based on different categories with multiple items in each category",
         candidate_feature_id="menu-catalog"),
    item("make a menu item unavailable so it is hidden", "an option to make it unavailable so then it will not appear on my site",
         candidate_capability_id="admin-dashboard-cms", covered_by="listings.visible"),
]


def restaurant() -> ClarificationState:
    c = ClarificationState(slots=slots.init_slots(), business_type="restaurant", goal="Show the menu")
    c.profile, _ = profile.facts_from_model(R1_FACTS, R1)
    grounding.items_from_model(c, R1_ITEMS, R1)
    grounding.ground_items(c, CAT)
    for name, values in (("purpose", ["restaurant"]), ("visitor_actions", ["contact-form"])):
        s = slots.get_slot(c, name)
        s.status, s.values, s.source = "answered", values, "user_stated"
    return c


def answer_reviews(c, choice="inbox"):
    q = slots.build_question(next(g for g in slots.open_gaps(c, CAT, LIMITS) if g.kind == "R"), c, CAT, LIMITS)
    c.questions.append(q)
    slots.apply_option_answer(c, q, [choice], CAT)


# ---------------------------------------------------------------- what we heard
def test_every_request_of_the_restaurant_brief_has_one_line():
    c = restaurant()
    lines = {h.asked: h for h in briefs.draft_brief(c, CAT).heard}
    assert len(lines) == 9 and len(briefs.draft_brief(c, CAT).heard) == 9
    assert lines["display my menu"].status == "Included" and lines["display my menu"].detail == "Menu and catalog"
    assert lines["business hours"].status == "Included"
    assert lines["a form where customers add their reviews"].status == "Not possible"         # said plainly (fix round 1)
    assert "planned for later" in lines["a form where customers add their reviews"].detail
    assert lines["show the reviews we got so far"].detail == "Customer reviews"
    assert lines["make a menu item unavailable so it is hidden"].status == "Included"
    assert "Shown on the site" in lines["make a menu item unavailable so it is hidden"].detail
    assert lines["2 branches"].status == "Included" and "One card for each branch" in lines["2 branches"].detail
    assert lines["Delivery within 5 km"].detail == "Shown on your site and order form. FORGE does not check distances."
    assert lines["Delivery and takeaway"].detail == "Customers choose pickup or delivery on the order form."


def test_something_we_cannot_build_is_said_as_not_possible_with_the_closest_thing():
    c = restaurant()
    grounding.items_from_model(c, [item("card payments", "a form for customers where they will add their reviews",
                                        candidate_capability_id="online-payments")], R1)
    grounding.ground_items(c, CAT)
    line = next(h for h in briefs.draft_brief(c, CAT).heard if h.asked == "card payments")
    assert line.status == "Not possible" and line.detail


def test_a_notice_time_the_recipe_cannot_hold_is_said_not_lost():
    c = restaurant()
    c.profile, _ = profile.facts_from_model([fact("notice_hours", "3", "3 days notice")], "I need 3 days notice")
    line = briefs.draft_brief(c, CAT).heard[-1]
    assert (line.asked, line.status) == ("3 hours notice for an order", "Not possible")
    assert line.detail == "We can set the notice to 2 hours, 1 day or 2 days." and line.fixed_by_change   # D-304
    for edit_allowed in (True, False):           # the note is the same whether or not the button is left
        shown = briefs.confirmation_payload(briefs.draft_brief(c, CAT), c, LIMITS, edit_allowed)
        assert shown["heard"][-1]["detail"] == line.detail and shown["heard"][-1]["fixed_by_change"] is True


def test_the_summary_screen_carries_the_list():
    c = restaurant()
    shown = briefs.confirmation_payload(briefs.draft_brief(c, CAT), c, LIMITS, True)
    assert {h["status"] for h in shown["heard"]} == {"Included", "Not possible"} and len(shown["heard"]) == 9


# ---------------------------------------------------------------- fewer generic questions
def test_two_features_of_one_kind_are_not_asked_about():
    c = ClarificationState(slots=slots.init_slots(), business_type="shop")
    grounding.items_from_model(c, [item("show what we sell", "show what we sell", candidate_feature_id="menu-catalog",
                                        alternative_feature_id="product-grid")], "show what we sell")
    grounding.ground_items(c, CAT)
    got = c.requested_items[0]
    assert (got.resolution, got.resolved_to) == ("feature", "menu-catalog")
    assert not [g for g in slots.open_gaps(c, CAT, LIMITS) if g.kind == "C"]
    assert c.assumptions[0].text == '"show what we sell": Menu and catalog'
    assert "same kind of section" in c.assumptions[0].reason


def test_two_different_features_are_still_asked_with_the_owners_own_words():
    c = ClarificationState(slots=slots.init_slots(), business_type="clinic")
    text = "a page where people can see our team and the questions we get"
    grounding.items_from_model(c, [item("our team", "see our team and the questions we get", candidate_feature_id="team",
                                        alternative_feature_id="faq")], text)
    grounding.ground_items(c, CAT, Limits(wish_talk=False))      # the old fixed question asks only with the talk off
    gap = next(g for g in slots.open_gaps(c, CAT, LIMITS) if g.kind == "C")
    q = slots.build_question(gap, c, CAT, LIMITS)
    assert q.text == 'You wrote "see our team and the questions we get". Which of these did you mean?'


# ---------------------------------------------------------------- "we added" only for what the request does not show
def review_run(monkeypatch, stated_item: bool):
    c = ClarificationState(slots=slots.init_slots(), business_type="restaurant", goal="Show the menu", risk_flags=["x"])
    c.requested_items = []
    if stated_item:
        grounding.items_from_model(c, [item("chat on WhatsApp", "chat on WhatsApp", candidate_feature_id="whatsapp-chat")],
                                   "I want customers to chat on WhatsApp")
        grounding.ground_items(c, CAT)
    else:
        grounding.add_match(c, CAT, "whatsapp-chat", "user_stated")        # no request words behind it
    for name, values in (("purpose", ["restaurant"]), ("visitor_actions", ["whatsapp-chat"])):
        s = slots.get_slot(c, name)
        s.status, s.values, s.source = "answered", values, "user_stated"
    brief = briefs.draft_brief(c, CAT)
    monkeypatch.setattr(nodes, "_call", lambda *a, **k: (BriefReview(invented_feature_ids=["whatsapp-chat"], missed_requests=[]),
                                                          CallUsage(calls=1)))
    out = nodes.check_brief({"clarification": c, "brief": brief, "run_config": RunConfig(), "request": RequestInfo(request_id="r", user_id="u", project_id="p", prompt="I want customers to chat on WhatsApp",
                                                                    created_at=datetime.now(timezone.utc))})
    return out["clarification"].check.issues


def test_we_added_is_dropped_when_the_request_shows_the_feature(monkeypatch):
    assert review_run(monkeypatch, stated_item=True) == []


def test_we_added_stays_for_a_feature_nothing_in_the_request_shows(monkeypatch):
    assert review_run(monkeypatch, stated_item=False) == ['We added "WhatsApp chat". You may not have asked for it.']


def test_a_noted_line_the_facts_already_say_is_not_shown_twice():
    c = restaurant()
    c.requested_items.append(RequestedItem(item_id="i99", text="Offer delivery within 5 km and takeaway.", kind="style",
                                           evidence="delivery within radius of 5KM and takeaway", resolution="noted", resolved_to="style"))
    lines = [h.asked for h in briefs.draft_brief(c, CAT).heard]
    assert "Offer delivery within 5 km and takeaway." not in lines and "Delivery and takeaway" in lines


def test_the_covered_sentence_has_one_full_stop():
    c = restaurant()
    next(i for i in c.requested_items if i.resolution == "covered").text += "."
    assert ".." not in briefs.draft_brief(c, CAT).clarified_text
