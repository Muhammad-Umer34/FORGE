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


# ---------------------------------------------------------------- step 7: the form sends the network names to the studio
def test_the_social_field_carries_the_network_names_from_the_json():
    from agents.content_merge.form_handler import form_view
    from agents.state import ContentField
    fields = [ContentField(key="social_handles", label="Social links", kind="fact", type="text", required=False),
              ContentField(key="phone", label="Phone", kind="fact", type="phone")]
    by_key = {f["key"]: f for g in form_view(fields, {}) for f in g["fields"]}
    names = by_key["social_handles"]["network_names"]
    assert list(names) == by_key["social_handles"]["networks"]                # one name for every network offered
    assert names["x"] == "X (Twitter)" and names["tiktok"] == "TikTok" and names["linkedin"] == "LinkedIn"
    assert by_key["phone"]["network_names"] is None


# ---------------------------------------------------------------- step 9: theme card words come from the brief, not the trade
def test_theme_preview_uses_the_business_name_and_the_visitor_action():
    from agents.clarification.brief import theme_preview
    from agents.state import BriefFeature, BusinessFact, ClarificationState, ClarifiedBrief
    c, brief = ClarificationState(), ClarifiedBrief(business_type="pet grooming")      # a trade no list knows
    assert theme_preview(brief, c) == {"headline": "Your business", "button": "Contact us"}
    c.profile = [BusinessFact(key="business_name", value="Paws & Bubbles", owner_words="Paws & Bubbles")]
    brief.features = [BriefFeature(id="booking", name="Booking", priority="must", source="user_stated")]
    assert theme_preview(brief, c) == {"headline": "Paws & Bubbles", "button": "Book a time"}
    brief.features = [BriefFeature(id="contact-form", name="Contact form", priority="must", source="user_stated")]
    assert theme_preview(brief, c)["button"] == "Contact us"


# ---------------------------------------------------------------- step 10: hidden rows and personal fields are marked
def test_recipes_mark_the_field_that_hides_a_row():
    from agents.planning import data_patterns
    marked = {(e.name, f.name) for inst in ({"pattern": "orders"}, {"pattern": "catalogue"},
                                            {"pattern": "applications", "switches": {"position_list": "yes"}})
              for e in data_patterns.expand([inst])[0] for f in e.fields if f.hides_row}
    assert marked == {("catalogue_items", "available"), ("listings", "visible"), ("openings", "open")}
    # the newsletter's yes/no "consent" is not a hiding field
    assert not any(f.hides_row for e in data_patterns.expand([{"pattern": "newsletter"}])[0] for f in e.fields)


def test_a_field_added_without_a_mark_still_hides_rows_by_its_old_name():
    from agents.planning import data_patterns
    from agents.state import DataEntity, DataField
    e = DataEntity(name="dishes", label="Dishes", role="catalogue", fields=[
        DataField(name="name", type="text"), DataField(name="visible", type="boolean"),
        DataField(name="in_stock", type="boolean", hides_row=True), DataField(name="open", type="text")])
    data_patterns.finish([e])
    assert [f.name for f in e.fields if f.hides_row] == ["visible", "in_stock"]       # a text "open" is not a flag


def test_the_stored_table_carries_the_mark_and_old_tables_are_read_by_name():
    from agents.database_generator.compile import compile_schema
    from agents.planning import data_patterns
    from backend.services.site_data import hiding_columns
    entities, _ = data_patterns.expand([{"pattern": "orders"}])
    table = next(t for t in compile_schema(entities, "site_x").schema_json["tables"] if t["name"] == "catalogue_items")
    assert all("hides_row" in c for c in table["columns"])
    assert hiding_columns(table) == ["available"]
    renamed = {**table, "columns": [{**c, "name": "in_stock"} if c["name"] == "available" else c for c in table["columns"]]}
    assert hiding_columns(renamed) == ["in_stock"]                  # the mark decides, not the name
    old = {"columns": [{"name": "name", "type": "text"}, {"name": "visible", "type": "boolean"},
                       {"name": "open", "type": "boolean"}, {"name": "featured", "type": "boolean"}]}
    assert hiding_columns(old) == ["visible", "open"]               # stored before D-304: same columns as before


def test_recipes_mark_personal_fields_themselves():
    """The name guess only backs up fields the model or the owner adds; no recipe field relies on it."""
    from agents.planning import data_patterns
    for recipe in data_patterns.load().values():
        for spec in recipe["entities"]:
            for f in spec["fields"]:
                if spec["role"] == "submission" and data_patterns.personal_name(f["name"], f["type"]):
                    assert f.get("personal") is True, (recipe["id"], spec["name"], f["name"])


# ================================================================ group 3 (D-305): model first, old check as fallback
def test_forbidden_name_words_come_from_the_capability_catalogue_and_are_the_old_ones():
    from agents.catalogue import load_catalogue
    caps = load_catalogue().capabilities
    assert caps["online-payments"].name_parts == ("payment", "checkout", "card_number")
    assert caps["user-accounts-login"].name_parts == ("login", "password", "auth", "account")
    assert {w for c in caps.values() for w in c.name_parts} == {
        "login", "password", "payment", "checkout", "card_number", "auth", "account"}   # the old _FORBIDDEN, word for word


def test_a_name_part_added_to_the_catalogue_is_refused_with_no_code_change():
    from dataclasses import replace
    from agents.catalogue import load_catalogue
    from agents.planning.checks import _forbidden
    cat = load_catalogue()
    assert not _forbidden("/api/subscriptions", cat)
    caps = dict(cat.capabilities)
    caps["online-payments"] = replace(caps["online-payments"], name_parts=("subscription",))
    assert _forbidden("/api/subscriptions", replace(cat, capabilities=caps))


def _fallback_lines(caplog, item):
    return [r.getMessage() for r in caplog.records if r.name == "forge.fallback" and f"[{item}]" in r.getMessage()]


def test_unsupported_phrases_decide_only_when_the_model_gave_no_id_and_the_log_says_so(caplog):
    import logging
    from agents.catalogue import load_catalogue
    from agents.clarification import grounding, slots
    from agents.state import ClarificationState, RequestedItem
    caplog.set_level(logging.INFO, logger="forge.fallback")
    c = ClarificationState(slots=slots.init_slots(), business_type="shop", requested_items=[
        RequestedItem(item_id="i1", text="pay with SadaPay", evidence="pay with SadaPay"),                 # no id: phrases
        RequestedItem(item_id="i2", text="pay with Zindigi", evidence="pay with Zindigi",                  # model: an app
                      candidate_capability_id="online-payments"),                                         # the list lacks
        RequestedItem(item_id="i3", text="website for my shop", evidence="website for my shop")])         # the site itself
    grounding.ground_items(c, load_catalogue())
    assert [(i.resolution, i.resolved_to) for i in c.requested_items] == [
        ("unsupported", "online-payments"), ("unsupported", "online-payments"), ("noted", "purpose")]
    assert _fallback_lines(caplog, "capability_phrases") == [
        "fallback decided [capability_phrases]: 'pay with SadaPay' -> online-payments",
        "model and old check differ [capability_phrases]: 'pay with Zindigi': model online-payments, phrases None"]
    assert _fallback_lines(caplog, "site_words") == [
        "fallback decided [site_words]: 'website for my shop' kept out as the site itself"]


def test_price_minutes_and_hours_come_from_the_models_fields_with_the_old_string_as_fallback(caplog):
    import logging
    from agents.clarification import profile
    from agents.clarification.schemas import IntakeFact
    caplog.set_level(logging.INFO, logger="forge.fallback")
    text = "Haircut Rs 1,500, takes 45 minutes. Open Monday 11am to 8pm, closed on Sunday."
    raw = [IntakeFact(key="item_price", value="", evidence="Haircut Rs 1,500", name="Haircut", number=1500),
           IntakeFact(key="item_minutes", value="Haircut=45", evidence="takes 45 minutes", name="Haircut", number=45),
           IntakeFact(key="open_hours", value="", evidence="Open Monday 11am to 8pm", day="Monday", opens="11:00",
                      closes="20:00"),
           IntakeFact(key="open_hours", value="Sunday=closed", evidence="closed on Sunday")]              # no fields
    facts, flags = profile.facts_from_model(raw, text)
    assert [(f.key, f.value) for f in facts] == [("item_price", "Haircut=1500"), ("item_minutes", "Haircut=45"),
                                                 ("open_hours", "Monday=11:00-20:00"), ("open_hours", "Sunday=closed")]
    assert flags == []
    assert _fallback_lines(caplog, "profile_pairs") == ["fallback decided [profile_pairs]: open_hours read from 'Sunday=closed'"]


def test_the_models_fields_are_checked_like_the_string_was():
    from agents.clarification import profile
    from agents.clarification.schemas import IntakeFact
    text = "Haircut Rs 1500, open Monday 11am to 8pm"
    raw = [IntakeFact(key="item_price", value="", evidence="Haircut Rs 1500", name="Haircut", number=2000),   # not said
           IntakeFact(key="item_price", value="", evidence="Haircut Rs 1500", name="Facial", number=1500),    # not said
           IntakeFact(key="open_hours", value="", evidence="open Monday 11am to 8pm", day="Monday", opens="20:00",
                      closes="11:00")]                                                                       # night shift
    facts, flags = profile.facts_from_model(raw, text)
    assert facts == [] and len(flags) == 3


def test_the_reference_link_comes_from_the_model_when_the_users_words_hold_it(caplog):
    import logging
    from agents.clarification.nodes import reference_url
    caplog.set_level(logging.INFO, logger="forge.fallback")
    text = "Make it look like mybrand.ae please"                         # .ae: the old pattern misses it
    assert reference_url("mybrand.ae", text) == "mybrand.ae"
    assert reference_url("otherbrand.ae", text) is None                 # not in the user's words: dropped
    assert reference_url("mybrand", "like mybrand") is None             # not an address
    old = "like www.example.com and nice colours"
    assert reference_url(None, old) == "www.example.com"                # no model answer: the pattern decides
    assert reference_url("www.example.com", old) == "www.example.com"
    assert _fallback_lines(caplog, "reference_link") == [
        "model and old check differ [reference_link]: model 'mybrand.ae', pattern 'None'",
        "fallback decided [reference_link]: www.example.com"]


def test_owner_rows_set_the_marked_field_and_old_plans_use_the_old_names(caplog):
    import logging
    from agents.database_generator import owner_rows
    from agents.state import BuildPlan, BusinessFact, DataEntity, DataField
    caplog.set_level(logging.INFO, logger="forge.fallback")
    profile = [BusinessFact(key="item", value="chai", owner_words="chai", source="said", sure=True)]

    def plan(*fields):
        return BuildPlan.model_construct(profile=profile, data_entities=[DataEntity(
            name="dishes", label="Dishes", role="catalogue", pattern="orders",
            fields=[DataField(name="name", type="text"), *fields])])
    renamed = plan(DataField(name="in_stock", type="boolean", hides_row=True))
    assert owner_rows.rows_from_profile(renamed) == {"dishes": [{"name": "chai", "in_stock": True}]}
    assert _fallback_lines(caplog, "owner_rows_names") == []
    old = plan(DataField(name="available", type="boolean"))                   # stored before D-304: no mark
    assert owner_rows.rows_from_profile(old) == {"dishes": [{"name": "chai", "available": True}]}
    assert _fallback_lines(caplog, "owner_rows_names") == ["fallback decided [owner_rows_names]: dishes: available"]
    assert owner_rows.rows_from_profile(plan(DataField(name="featured", type="boolean"))) == {}


def _button(text, **check):
    from agents.state import TextSlot
    return TextSlot(slot_id="home.x.primaryCtaText", section_id="home.x", prop="primaryCtaText", max_length=40,
                    text=text, **check)


def test_a_button_passes_on_the_writers_action_word_and_the_list_decides_without_one(caplog):
    import logging
    from agents.planning import texts
    caplog.set_level(logging.INFO, logger="forge.fallback")
    rules = texts.TextRules(relevance=set(), placeholders=set())
    assert texts.check_text(_button("Unlock your glow", action_word="Unlock"), "Unlock your glow", rules) == []
    assert texts.check_text(_button("Unlock your glow"), "Unlock your glow", rules) == ["a button must start with a verb"]
    wrong = _button("Our prices", action_word="See")                       # the word is not the button's first word
    assert texts.check_text(wrong, "Our prices", rules) == ["a button must start with a verb"]
    assert texts.check_text(_button("Book now"), "Book now", rules) == []
    assert _fallback_lines(caplog, "button_verbs") == [
        "model and old check differ [button_verbs]: 'Unlock your glow': the writer's action word, not in the list",
        "fallback decided [button_verbs]: 'Unlock your glow' refused by the list",
        "fallback decided [button_verbs]: 'Our prices' refused by the list",
        "fallback decided [button_verbs]: 'Book now' passed by the list"]


def test_claims_the_writer_flags_are_refused_and_the_lists_still_run(caplog):
    import logging
    from agents.planning import texts
    from agents.state import TextSlot
    caplog.set_level(logging.INFO, logger="forge.fallback")
    rules = texts.TextRules(relevance=set(), placeholders=set())

    def title(text, flagged=None):
        return TextSlot(slot_id="home.x.title", section_id="home.x", prop="title", max_length=70, text=text, flagged=flagged)
    assert texts.check_text(title("Top pick salon", ["Top pick"]), "Top pick salon", rules) == [
        "invented claim or generic phrase 'Top pick'"]
    assert texts.check_text(title("Calm cuts", ["not in the text"]), "Calm cuts", rules) == []    # only words in the text
    assert texts.check_text(title("Award winning cuts", []), "Award winning cuts", rules) == ["invented claim 'award'"]
    assert texts.check_text(title("Award winning cuts", ["Award winning"]), "Award winning cuts", rules) == [
        "invented claim 'award'"]                                       # one problem, not two
    assert texts.check_text(title("Award winning cuts"), "Award winning cuts", rules) == ["invented claim 'award'"]
    assert _fallback_lines(caplog, "copy_claims") == [
        "model and old check differ [copy_claims]: 'Top pick salon': the writer flagged Top pick, the lists did not",
        "model and old check differ [copy_claims]: 'Award winning cuts': the lists caught award, the writer did not",
        "fallback decided [copy_claims]: 'Award winning cuts': award"]


def test_the_writers_check_reaches_the_plan_and_an_unlisted_action_word_needs_no_rewrite(monkeypatch):
    from tests.test_planning import FakeModel, good_texts, inner, run_graph, salon_brief

    def unlock(user):
        out = good_texts(user)
        for t in out.texts:
            if t.text == "Book a visit":
                t.text, t.action_word, t.flagged = "Unlock a fresh look", "Unlock", []
        return out
    graph, config, result = run_graph(salon_brief(), FakeModel(texts_fn=unlock), monkeypatch)
    state = inner(graph, config)
    buttons = [t for t in state["plan"].texts if t.text == "Unlock a fresh look"]
    assert "__interrupt__" in result and buttons and state["planning"].text_rewrites_used == 0
    assert all(t.action_word == "Unlock" and t.flagged == [] for t in buttons)
