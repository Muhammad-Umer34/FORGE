"""
Hard-coded patches replaced by catalogue data or by the rule the code already uses (plans/hard-coded-fixes-plan.md).
Each test shows that what worked before still works the same way, and that the decision now comes from data.
"""
import json

from agents.planning.content_schema import load_needs
from tests.test_frontend_compiler import _plan_with_reviews


# ---------------------------------------------------------------- step 1: which lists show reviews is a catalogue property
def test_only_testimonials_shows_reviews_today_and_the_columns_are_the_old_ones():
    from agents.backend_generator.site_lists import review_need, shows_reviews
    marked = [cid for cid in load_needs() if shows_reviews(cid)]
    assert marked == ["testimonials"]
    assert review_need("testimonials")["name"] == "items"
    assert review_need("testimonials")["shows_reviews"] == {"quote": "comment", "author": "name", "rating": "rating"}
    assert not shows_reviews(None) and not shows_reviews("no-such-part")


def test_the_generator_keeps_the_reviews_mark_when_the_needs_file_is_rebuilt():
    from components.build_component_needs import build
    assert build()["testimonials"] == load_needs()["testimonials"]


def test_another_component_marked_in_the_catalogue_shows_reviews_with_no_code_change(monkeypatch):
    from agents.backend_generator import site_lists as sl
    from agents.planning import content_schema
    needs = json.loads(json.dumps(load_needs()))
    faq = next(n for n in needs["faq-accordion"]["needs"] if n["kind"] == "list")
    faq["shows_reviews"] = {"question": "name", "answer": "comment"}
    monkeypatch.setattr(content_schema, "load_needs", lambda: needs)
    monkeypatch.setattr(sl, "load_needs", lambda: needs)
    plan = _plan_with_reviews()
    testimonials = next(c for c in plan.components if c.component_id == "testimonials")
    faq_section = testimonials.model_copy(update={"section_id": "home.faq", "component_id": "faq-accordion",
                                                  "feature_id": "faq", "order": testimonials.order + 1})
    plan.components.append(faq_section)
    assert sl.site_lists(plan)["home.faq"] == "reviews"
    assert sl.column_map(plan, "home.faq") == {"question": ["name", "text"], "answer": ["comment", "long_text"]}


def test_the_review_form_goes_next_to_the_section_that_shows_reviews():
    from agents.planning import assemble
    plan = _plan_with_reviews()
    assemble.ensure_review_form(plan)
    page = next(p for p in plan.pages if "home.testimonials" in p.section_ids)
    assert page.section_ids.index("home.review-form") == page.section_ids.index("home.testimonials") + 1


# ---------------------------------------------------------------- step 2: login and payment words as whole name parts
def test_login_and_payment_names_are_still_refused():
    from agents.planning.checks import _forbidden
    for name in ("payments", "payment", "login", "logins", "user_password", "/api/auth/callback", "/api/checkout",
                 "card_number", "/api/card-number", "accounts", "site_account", "auth_tokens"):
        assert _forbidden(name), name


def test_words_that_only_contain_those_letters_are_not_refused():
    from agents.planning.checks import _forbidden
    for name in ("authors", "/api/data/authors", "accountant_notes", "bookings", "reviews", "discounts", "author_name"):
        assert not _forbidden(name), name


# ---------------------------------------------------------------- step 3: the order form implied by a catalogue rule
def _with_facts(**facts):
    from types import SimpleNamespace
    from agents.state import BusinessFact
    return SimpleNamespace(profile=[BusinessFact(key=k, value=v, owner_words=v, sure=True) for k, v in facts.items()])


def test_the_catalogue_says_delivery_or_pickup_facts_imply_the_order_form():
    from agents.catalogue import load_catalogue
    cat = load_catalogue()
    assert cat.features["order-request"].implied_by == (("fulfilment", None), ("delivery_radius_km", None))
    assert cat.features["location-map"].implied_by == (("branches", 2),)


def test_implied_keeps_the_old_answers():
    from agents.catalogue import load_catalogue
    from agents.clarification.grounding import implied
    cat = load_catalogue()
    order, branches = cat.features["order-request"], cat.features["location-map"]
    assert implied(_with_facts(fulfilment="pickup"), order)
    assert implied(_with_facts(delivery_radius_km="5"), order)
    assert not implied(_with_facts(branches="3"), order)
    assert implied(_with_facts(branches="2"), branches)
    assert not implied(_with_facts(branches="1"), branches) and not implied(_with_facts(branches="two"), branches)
    assert not implied(_with_facts(), order)


# ---------------------------------------------------------------- step 4: form features come from the needs file
def test_form_features_are_the_old_five_read_from_the_onsubmit_rule():
    from agents.clarification.acceptance import form_features
    assert form_features() == {"contact-form", "order-request", "booking", "newsletter", "lead-capture"}


# ---------------------------------------------------------------- step 5: social networks live in a JSON catalogue
def test_social_networks_read_from_json_are_the_old_values():
    from agents.content_merge.form_handler import NETWORK_NAMES, PROFILE, SOCIAL
    assert SOCIAL == {"facebook": ("facebook.com", "fb.com"), "instagram": ("instagram.com",), "tiktok": ("tiktok.com",),
                      "youtube": ("youtube.com", "youtu.be"), "linkedin": ("linkedin.com",),
                      "x": ("x.com", "twitter.com"), "whatsapp": ("wa.me", "whatsapp.com")}
    assert list(SOCIAL) == ["facebook", "instagram", "tiktok", "youtube", "linkedin", "x", "whatsapp"]   # form order
    assert PROFILE == {"facebook": "https://facebook.com/{}", "instagram": "https://instagram.com/{}",
                       "tiktok": "https://tiktok.com/@{}", "youtube": "https://youtube.com/@{}",
                       "linkedin": "https://linkedin.com/in/{}", "x": "https://x.com/{}"}
    assert NETWORK_NAMES["x"] == "X (Twitter)" and NETWORK_NAMES["whatsapp"] == "WhatsApp"


def test_social_links_are_made_the_same_way():
    from agents.content_merge.form_handler import social_link
    assert social_link("instagram", "@ayeshascakes") == "https://instagram.com/ayeshascakes"
    assert social_link("tiktok", "name") == "https://tiktok.com/@name"
    assert social_link("x", "https://twitter.com/shop") == "https://twitter.com/shop"
    assert social_link("facebook", "https://instagram.com/shop") is None
    assert social_link("whatsapp", "+92 300 1234567") == "https://wa.me/923001234567"
    assert social_link("myspace", "name") is None


# ---------------------------------------------------------------- step 6: the main button finds the form page by its form
def _salon_with_booking_page_named(page_id: str, route: str):
    from test_backend_agent import salon_plan
    plan = salon_plan()
    page = next(p for p in plan.pages if p.page_id == "booking")
    page.page_id, page.route = page_id, route
    page.section_ids = [s.replace("booking.", f"{page_id}.") for s in page.section_ids]
    for c in plan.components:
        if c.page == "booking":
            c.page, c.section_id = page_id, c.section_id.replace("booking.", f"{page_id}.")
    return plan


def test_a_booking_page_keeps_its_old_target():
    from agents.frontend_generator.compiler import Site
    from test_backend_agent import salon_plan
    assert Site(salon_plan(), "hair salon", "req_x").target == "/booking"


def test_a_form_page_with_another_name_is_the_target_not_the_home_page():
    from agents.frontend_generator.compiler import Site
    plan = _salon_with_booking_page_named("reservations", "/reservations")
    assert Site(plan, "hair salon", "req_x").target == "/reservations"


def test_without_any_form_page_there_is_still_no_target():
    from agents.frontend_generator.compiler import Site
    plan = _salon_with_booking_page_named("reservations", "/reservations")
    plan.components = [c for c in plan.components if c.component_id != "booking-form"]
    next(p for p in plan.pages if p.page_id == "reservations").section_ids.remove("reservations.booking")
    assert Site(plan, "hair salon", "req_x").target is None
