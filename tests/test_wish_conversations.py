"""
Conversational-fit plan, Day 1 (D-306): the model sees the owner's business, what each feature does and why FORGE
cannot build some things; the state can hold a talk about one wish. Nothing changes for existing flows.
Day 2 (D-307): the first message can open a talk about a wish (kind M question); code checks the model's judgement.
Offline: the model is replaced by fixed outputs.
"""
import logging
from datetime import datetime, timezone

import pytest

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.types import Command

from agents.catalogue import load_catalogue
from agents.clarification import grounding, nodes, prompts, slots
from agents.clarification.schemas import BriefReview, GeneratedTests, IntakeOutput
from agents.state import BusinessFact, ClarificationState, Limits, WishTalk, WishTurn, msgpack_allowlist
from test_clarification_flow import (  # noqa: F401  (graph is a fixture)
    BAKERY_INTAKE, bakery_tests, clarification_now, data_questions, fake_model, graph, pending, start,
)

CAT = load_catalogue()


def intake(**kwargs) -> IntakeOutput:
    return IntakeOutput(message_kind="website_request", detected_language="en", romanized=False, purpose_known=True,
                        is_business=True, **kwargs)


# ---------------------------------------------------------------- 1.1 what the model is given
def test_feature_lines_say_what_each_feature_does_and_carry_no_business_types():
    details = CAT.feature_details()
    booking = next(line for line in details.splitlines() if line.startswith("- booking:"))
    assert CAT.components["booking-form"].description in booking
    assert CAT.components["appointment-slot-picker"].description in booking
    assert not any(line.startswith(f"- {f.feature_id}:") for f in CAT.features.values() if f.inclusion == "always"
                   for line in details.splitlines())
    business, features, unsupported = prompts.fit_blocks(ClarificationState(), CAT)
    user = prompts.intake_user("a salon site", features, unsupported, business=business)
    for word in ("businessTypes", "business_types", "usualFor", "Business types"):
        assert word not in user


def test_unsupported_lines_carry_the_reason():
    for cap in CAT.capabilities.values():
        line = next(l for l in CAT.unsupported_summary().splitlines() if l.startswith(f"- {cap.capability_id}:"))
        assert line.endswith(f"Why not: {cap.reason}")


def test_business_block_is_empty_until_something_is_known_and_keeps_owner_words_as_data():
    assert prompts.fit_blocks(ClarificationState(), CAT)[0] == ""
    c = ClarificationState(business_type="hair salon", goal="Get bookings", business_words=["ladies salon in Johar Town"],
                           profile=[BusinessFact(key="location", value="Johar Town", owner_words="in Johar Town", sure=True),
                                    BusinessFact(key="fulfilment", value="delivery", owner_words="maybe deliver", sure=False)])
    business = prompts.fit_blocks(c, CAT)[0]
    assert '"ladies salon in Johar Town"' in business and "hair salon" in business and "Get bookings" in business
    assert 'location: "in Johar Town"' in business and "maybe deliver" not in business      # only facts said for sure
    assert business.count("<user_text>") == business.count("</user_text>") == 2
    user = prompts.intake_user("x", "", "", business=business)
    assert user.startswith("THE BUSINESS SO FAR:") and user.endswith("</user_text>")


def test_intake_prompt_has_the_new_rules_and_a_new_version():
    assert "business_words" in prompts.INTAKE_SYSTEM and "core_feature_id" in prompts.INTAKE_SYSTEM
    assert prompts.PROMPT_VERSIONS["intake"] == "v6.16"


# ---------------------------------------------------------------- 1.2 business words and core feature, checked
def test_new_intake_fields_default_to_nothing():
    out = intake()
    assert out.business_words == [] and out.core_feature_id is None and out.core_evidence is None


def test_only_quotes_found_in_the_message_are_kept():
    text = "I run a ladies salon in Johar Town and I go to customers' houses"
    out = intake(business_words=["ladies salon in Johar Town", "we sell cars", "I go to customers' houses"],
                 core_feature_id="booking", core_evidence="go to customers' houses")
    words, core = grounding.business_from_model(out, text, CAT)
    assert words == ["ladies salon in Johar Town", "I go to customers' houses"] and core == "booking"


def test_core_feature_needs_a_real_id_and_real_words():
    text = "a spare parts shop in Lahore"
    assert grounding.business_from_model(intake(core_feature_id="made-up", core_evidence="spare parts"), text, CAT)[1] is None
    assert grounding.business_from_model(intake(core_feature_id="product-grid", core_evidence="we ship worldwide"),
                                         text, CAT)[1] is None
    assert grounding.business_from_model(intake(core_feature_id="product-grid"), text, CAT)[1] is None


def capture(store: list):
    def intake_reply(user):
        store.append(user)
        return INTAKE_WITH_BUSINESS
    return intake_reply


INTAKE_WITH_BUSINESS = BAKERY_INTAKE.model_copy(update={
    "business_words": ["my bakery", "invented words"], "core_feature_id": "menu-catalog", "core_evidence": "our menu"})


def test_intake_stores_checked_business_words_and_shows_the_model_what_features_do(graph, monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: capture(seen), GeneratedTests: bakery_tests, BriefReview: BriefReview()}))
    result, config = start(graph, "a website for my bakery with our menu")
    c = clarification_now(graph, config)
    assert c.business_words == ["my bakery"] and c.core_feature_id == "menu-catalog"
    assert CAT.components["menu-catalog-grid"].description in seen[0] and "Why not:" in seen[0]
    assert pending(result)["kind"] == "B"                    # same first question as the old flow


def test_old_fake_intake_leaves_the_new_fields_empty(graph, monkeypatch):
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: BAKERY_INTAKE, GeneratedTests: bakery_tests, BriefReview: BriefReview()}))
    _, config = start(graph, "a website for my bakery with our menu")
    c = clarification_now(graph, config)
    assert c.business_words == [] and c.core_feature_id is None and c.wish_talks == []


# ---------------------------------------------------------------- 1.3 core feature from the model (W-02b)
def site(c) -> dict[str, str]:
    return dict(grounding.site_feature_ids(c, CAT))


def test_w02b_spare_parts_shop_uses_the_models_core_feature(caplog):
    c = ClarificationState(slots=slots.init_slots(), baseline_hint="catalog", business_type="spare parts shop",
                           core_feature_id="product-grid")
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        assert site(c)["product-grid"] == "baseline_default" and "services-price-list" not in site(c)
    assert "[core_feature]" not in caplog.text


def test_w02b_without_the_models_core_the_old_label_match_decides_and_is_logged(caplog):
    c = ClarificationState(slots=slots.init_slots(), baseline_hint="catalog", business_type="spare parts shop")
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        assert "services-price-list" in site(c)               # today's result: "spa" inside "spare"
    assert "fallback decided [core_feature]" in caplog.text


def test_a_core_feature_the_baseline_does_not_offer_is_ignored():
    c = ClarificationState(slots=slots.init_slots(), baseline_hint="catalog", business_type="bakery",
                           core_feature_id="contact-form")
    assert "menu-catalog" in site(c)


# ---------------------------------------------------------------- 1.4 state for a wish talk
def a_talk() -> WishTalk:
    return WishTalk(item_id="i1", owner_words="a menu", follow_ups_used=1, turns=[
        WishTurn(who="forge", text="Do you mean your services and prices?", decision="ask_what_you_mean",
                 at=datetime.now(timezone.utc)),
        WishTurn(who="owner", text="no, I serve tea to waiting clients")])


def test_wish_talk_defaults_and_limits():
    talk = WishTalk(item_id="i1", owner_words="menu")
    assert talk.status == "open" and talk.build == "library" and talk.turns == [] and talk.outcome is None
    assert ClarificationState().wish_talks == []
    assert Limits().max_wish_followups == 2 and Limits().wish_talk is True
    allowed = msgpack_allowlist()
    assert ("agents.state", "WishTalk") in allowed and ("agents.state", "WishTurn") in allowed


def test_wish_talk_survives_strict_checkpoint_serialisation():
    serde = JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())
    c = ClarificationState(wish_talks=[a_talk()])
    back = serde.loads_typed(serde.dumps_typed(c))
    assert back == c


def test_w21_paused_run_with_a_wish_talk_resumes_from_the_checkpoint(graph, monkeypatch):
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: BAKERY_INTAKE, GeneratedTests: bakery_tests, BriefReview: BriefReview()}))
    result, config = start(graph, "a website for my bakery with our menu")
    q = pending(result)
    inner = next(t.state for t in graph.get_state(config, subgraphs=True).tasks if t.state)   # the paused sub-graph
    c = inner.values["clarification"].model_copy(deep=True)
    c.wish_talks = [a_talk()]
    graph.update_state(inner.config, {"clarification": c})
    result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "option",
                                          "option_ids": ["order-request"]}), config)
    q = pending(result)                    # Day 2 (D-307): an open talk is asked next, with FORGE's last question
    assert q["kind"] == "M" and q["text"] == "Do you mean your services and prices?"
    talks = clarification_now(graph, config).wish_talks
    assert len(talks[0].turns) == 2 and talks[0].turns == c.wish_talks[0].turns and talks[0].follow_ups_used == 2


# ================================================================ Day 2 (D-307): the first message can open a talk
from agents.clarification import brief as briefs, profile, wish  # noqa: E402
from agents.clarification.schemas import (  # noqa: E402
    AnswerInterpretation, EditInterpretation, IntakeFact, IntakeItem, RequestItem, WishTurnDecision,
)
from test_clarification_flow import generated_tests_for_every_feature  # noqa: E402

SALON = "a website for my ladies salon in Johar Town with online booking. I also want a menu"
BOOKING = IntakeItem(fit_decision="fits", text="online booking", kind="feature", evidence="online booking", candidate_feature_id="booking")
MENU_QUESTION = "Do you mean a list of your services and prices, or something else, like drinks for waiting clients?"
MENU_ASK = IntakeItem(text="a menu", kind="feature", evidence="I also want a menu", candidate_feature_id="menu-catalog",
                      fit_decision="ask_what_you_mean", fit_feature_ids=["services-price-list", "menu-catalog"],
                      fit_evidence=["I also want a menu"], fit_question=MENU_QUESTION,
                      fit_reason="A menu is unusual for a salon; you may mean your price list.")


def salon(*wishes, facts=(), business="ladies salon") -> IntakeOutput:
    return intake(business_type=business, goal="Get bookings", business_words=["ladies salon in Johar Town"],
                  items=[BOOKING, *wishes], facts=list(facts))


def grounded(text: str, out: IntakeOutput, limits: Limits | None = None) -> ClarificationState:
    """The intake and grounding steps without the graph: items, facts, then ground_items."""
    c = ClarificationState(slots=slots.init_slots(), business_type=out.business_type, goal=out.goal)
    c.profile, _ = profile.facts_from_model(out.facts, text)
    grounding.items_from_model(c, out.items, text, CAT)
    grounding.ground_items(c, CAT, limits)
    slots.fill_slots_from_items(c)
    purpose = slots.get_slot(c, "purpose")                       # the intake step does this when the purpose is known
    purpose.status, purpose.values = "answered", [out.business_type]
    return c


def item(c: ClarificationState, text: str):
    return next(i for i in c.requested_items if i.text == text)


def never_called(_user):
    raise AssertionError("the model must not be called for a pressed button")


def run(graph, monkeypatch, text: str, out: IntakeOutput, answer=None, turns=None):
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: out, GeneratedTests: generated_tests_for_every_feature, BriefReview: BriefReview(),
        AnswerInterpretation: answer or never_called, WishTurnDecision: turns or never_called}))
    return start(graph, text)


def scripted(*outputs):
    """The fake model's next output on each call (plan Day 3 harness); an exception in the list is raised."""
    queue = list(outputs)

    def next_output(_user):
        value = queue.pop(0)
        if isinstance(value, Exception):
            raise value
        return value
    return next_output


def reply(graph, config, q: dict, **answer):
    return graph.invoke(Command(resume={"question_id": q["question_id"], **answer}), config)


def to_summary(graph, result, config) -> dict:
    result, _ = data_questions(graph, result, config)
    screen = pending(result)
    assert screen["type"] == "confirmation", screen
    return screen


# ---------------------------------------------------------------- 2.1 fields and prompt rule
def test_fit_fields_default_to_nothing_and_library_and_stay_off_the_answer_schema():
    it = IntakeItem(text="x", kind="feature", evidence="x")
    # D-310: no default "fits" any more: a missing judgement stays None, so code can see it
    assert it.fit_decision is None and it.build == "library" and it.fit_feature_ids == [] and it.fit_question is None
    for schema in (AnswerInterpretation, RequestItem):
        assert "fit_decision" not in str(schema.model_json_schema())         # strict path stays small (gateway)
    assert gateway.fits_strict(EditInterpretation)                         # D-309: the edit has them and still fits


def test_intake_rule_asks_the_model_to_judge_fit_in_its_own_words():
    rule = prompts.INTAKE_SYSTEM
    for words in ("fit_decision", "ask_what_you_mean", "map_to_feature", "in your own words", "fit_evidence",
                  "is not a reason to ask", "build: how the wish is made", "not_possible"):
        assert words in rule
    assert prompts.PROMPT_VERSIONS["intake"] == "v6.16"


def test_a_wish_without_fit_fields_takes_todays_path():
    c = grounded(SALON, salon(IntakeItem(fit_decision="fits", text="a menu", kind="feature", evidence="I also want a menu",
                                         candidate_feature_id="menu-catalog")))
    assert item(c, "a menu").fit is None and item(c, "a menu").resolution == "feature"
    assert "menu-catalog" in {m.feature_id for m in c.matches} and c.wish_talks == []


# ---------------------------------------------------------------- 2.2 the checks in wish.py
def test_salon_menu_opens_a_talk_and_adds_nothing_yet():
    c = grounded(SALON, salon(MENU_ASK))
    menu = item(c, "a menu")
    assert menu.resolution == "talk" and "menu-catalog" not in {m.feature_id for m in c.matches}
    talk = c.wish_talks[0]
    assert talk.status == "open" and talk.item_id == menu.item_id and talk.owner_words == "I also want a menu"
    assert [(t.who, t.text, t.decision) for t in talk.turns] == [("forge", MENU_QUESTION, "ask_what_you_mean")]
    assert talk.feature_ids == ["services-price-list", "menu-catalog"]
    assert briefs.code_checks(briefs.draft_brief(c, CAT), c, CAT, Limits())[0].startswith("unresolved requested items")


def test_w06_first_message_already_explains_the_need_so_it_is_mapped_without_a_question():
    text = "a website for my ladies salon in Johar Town with online booking. I also sell hair oil and deliver it"
    oil = IntakeItem(text="delivery of hair oil", kind="feature", evidence="I also sell hair oil and deliver it",
                     fit_decision="map_to_feature", fit_feature_ids=["product-grid", "order-request"],
                     fit_evidence=["I also sell hair oil and deliver it"], fit_reason="You sell hair oil and deliver it.")
    c = grounded(text, salon(oil, facts=[IntakeFact(key="fulfilment", value="delivery", evidence="deliver it")]))
    assert {"product-grid", "order-request"} <= {m.feature_id for m in c.matches}
    assert slots.open_gaps(c, CAT, Limits()) == [] and c.wish_talks[0].outcome == "mapped"
    assert item(c, "delivery of hair oil").resolution == "feature"


def test_w07_bakery_delivery_fits_as_today_and_an_ask_is_never_overridden_by_code():
    text = "a website for my bakery, I deliver cakes"
    cakes = IntakeItem(fit_decision="fits", text="delivery", kind="feature", evidence="I deliver cakes", candidate_feature_id="order-request")
    c = grounded(text, intake(business_type="bakery", goal="Sell cakes", items=[cakes]))
    assert item(c, "delivery").resolution == "feature" and c.wish_talks == []
    asked = cakes.model_copy(update={"fit_decision": "ask_what_you_mean", "fit_question": "Do you deliver every cake?",
                                     "fit_feature_ids": ["order-request"]})
    c = grounded(text, intake(business_type="bakery", goal="Sell cakes", items=[asked]))
    assert [g.kind for g in slots.open_gaps(c, CAT, Limits())][:1] == ["M"]     # the model asked, so we ask


def test_w12_an_invented_quote_turns_the_decision_into_a_question(caplog):
    invented = MENU_ASK.model_copy(update={"fit_decision": "map_to_feature", "fit_feature_ids": ["services-price-list"],
                                           "fit_evidence": ["my services and prices"], "fit_question": None})
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        c = grounded(SALON, salon(invented))
    assert item(c, "a menu").resolution == "talk" and "services-price-list" not in {m.feature_id for m in c.matches}
    assert "[wish_check]" in caplog.text and "[wish_question]" in caplog.text
    assert c.wish_talks[0].turns[0].text == 'You asked for "I also want a menu". What should it do on your site?'


def test_w13_only_real_ids_survive_and_none_left_means_ask():
    text = "a website for my ladies salon in Johar Town with online booking. I go to the customer's house"
    home = IntakeItem(text="home visits", kind="feature", evidence="I go to the customer's house",
                      fit_decision="map_to_feature", fit_feature_ids=["home-visits", "booking"],
                      fit_evidence=["I go to the customer's house"])
    c = grounded(text, salon(home))
    assert item(c, "home visits").resolution == "feature" and item(c, "home visits").resolved_to == "booking"
    assert c.wish_talks[0].feature_ids == ["booking"]
    c = grounded(text, salon(home.model_copy(update={"fit_feature_ids": ["home-visits"]})))
    assert item(c, "home visits").resolution == "talk"


@pytest.mark.parametrize("question", ["", "   ", "x" * 600, "Do you mean <b>prices</b>?"])
def test_w14_an_empty_long_or_tagged_question_gets_the_fallback(caplog, question):
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        c = grounded(SALON, salon(MENU_ASK.model_copy(update={"fit_question": question})))
    assert c.wish_talks[0].turns[0].text.startswith('You asked for "I also want a menu".')
    assert "[wish_question]" in caplog.text


def test_w15_accept_at_the_first_message_becomes_a_question():
    accept = MENU_ASK.model_copy(update={"fit_decision": "accept_with_reason", "fit_feature_ids": ["menu-catalog"]})
    c = grounded(SALON, salon(accept))
    assert item(c, "a menu").resolution == "talk" and c.wish_talks[0].turns[0].text == MENU_QUESTION
    assert "menu-catalog" not in {m.feature_id for m in c.matches}


def test_the_check_takes_accept_only_from_a_reply_after_the_first_question():
    fit = wish.WishFit(decision="accept_with_reason", feature_ids=["menu-catalog"], evidence=["we serve tea"])
    first = "I also want a menu"
    later = "No, a real menu: we serve tea, coffee and snacks to waiting clients"
    assert wish.check(fit, "a menu", [first], [], CAT).decision == "ask_what_you_mean"
    assert wish.check(fit, "a menu", [first, later], [later], CAT).decision == "accept_with_reason"


def test_w04_salon_delivery_holds_the_delivery_fact_so_no_order_form_appears_behind_the_talk():
    text = "a website for my ladies salon in Johar Town with online booking. I also want delivery"
    delivery = IntakeItem(text="delivery", kind="feature", evidence="I also want delivery",
                          candidate_feature_id="order-request", fit_decision="ask_what_you_mean",
                          fit_feature_ids=["booking", "order-request"], fit_evidence=["I also want delivery"],
                          fit_question="Do you go to your clients' homes, or do you sell products you send out?")
    out = salon(delivery, facts=[IntakeFact(key="fulfilment", value="delivery", evidence="I also want delivery")])
    without_talk = grounded(text, out, Limits(wish_talk=False))
    assert "order-request" in {m.feature_id for m in without_talk.matches}           # today: added by the fact
    c = grounded(text, out)
    assert "order-request" not in {m.feature_id for m in c.matches}
    assert grounding.fact_value(c, "fulfilment") is None and c.wish_talks[0].held_facts == ["fulfilment"]
    home = c.model_copy(deep=True)                                     # the owner presses "Book a time"
    wish.answer_by_button(home, item(home, "delivery").item_id, "booking", "Book a time", CAT)
    grounding.add_implied(home, CAT)
    assert "order-request" not in {m.feature_id for m in home.matches} and grounding.fact_value(home, "fulfilment") is None
    shop = c.model_copy(deep=True)                                     # the owner presses "Send an order request"
    wish.answer_by_button(shop, item(shop, "delivery").item_id, "order-request", "Send an order request", CAT)
    assert grounding.fact_value(shop, "fulfilment") == "delivery"     # the settled decision uses the fact


def test_spare_parts_shop_gets_no_question_when_the_model_says_its_wishes_fit():
    text = "a website for my spare parts shop with prices of parts and a way to send an order"
    parts = IntakeItem(fit_decision="fits", text="prices of parts", kind="feature", evidence="prices of parts", candidate_feature_id="product-grid")
    order = IntakeItem(fit_decision="fits", text="send an order", kind="feature", evidence="send an order", candidate_feature_id="order-request")
    c = grounded(text, intake(business_type="spare parts shop", goal="Sell parts", items=[parts, order],
                              core_feature_id="product-grid", core_evidence="prices of parts"))
    assert c.wish_talks == [] and slots.open_gaps(c, CAT, Limits()) == []          # no word in "spare" asks anything
    assert "services-price-list" not in {m.feature_id for m in c.matches}


# ---------------------------------------------------------------- 2.4 how an agreed wish is built
CAFE = "a website for my cafe. I want a loyalty card: customers get a stamp each visit and the 10th coffee is free"
LOYALTY = IntakeItem(fit_decision="fits", text="loyalty card", kind="feature", evidence="I want a loyalty card", build="custom",
                     fit_evidence=["customers get a stamp each visit"], agreed_name="Loyalty stamp card",
                     agreed_description="Shows how many stamps a customer needs; the 10th coffee is free.",
                     cannot_promise=["Stamps are counted by the staff, not online."])


def cafe(*items) -> IntakeOutput:
    return intake(business_type="cafe", goal="Bring customers back", items=list(items))


def test_w23_a_clearly_described_custom_wish_uses_the_agreed_name_and_description():
    c = grounded(CAFE, cafe(LOYALTY))
    assert item(c, "loyalty card").resolution == "custom" and c.wish_talks[0].outcome == "fits"
    custom = next(f for f in briefs.draft_brief(c, CAT).features if f.tier == "custom")
    assert custom.name == "Loyalty stamp card" and custom.description.startswith("Shows how many stamps")
    assert custom.limitation == "Stamps are counted by the staff, not online."


@pytest.mark.parametrize("change", [{"agreed_description": " "}, {"fit_evidence": ["a free car"]}])
def test_w24_custom_without_a_description_or_the_owners_words_is_asked_about(change):
    c = grounded(CAFE, cafe(LOYALTY.model_copy(update=change)))
    assert item(c, "loyalty card").resolution == "talk" and grounding.custom_items(c) == []


def test_w25_adapt_adds_the_library_part_with_the_one_change():
    text = "a website for my clothes shop, show a size next to each price"
    sizes = IntakeItem(fit_decision="fits", text="size next to each price", kind="feature", evidence="show a size next to each price",
                       candidate_feature_id="product-grid", build="adapt", adapt_change="Show a size next to each price.",
                       fit_evidence=["show a size next to each price"])
    c = grounded(text, intake(business_type="clothes shop", goal="Sell clothes", items=[sizes]))
    grid = next(f for f in briefs.draft_brief(c, CAT).features if f.id == "product-grid")
    assert grid.adapt_note == "Show a size next to each price."
    c = grounded(text, intake(business_type="clothes shop", goal="Sell clothes",
                              items=[sizes.model_copy(update={"adapt_change": None})]))
    assert item(c, "size next to each price").resolution == "talk"         # adapt without the change: ask


def test_not_possible_needs_a_real_capability():
    text = "a website for my cafe where customers pay online"
    pay = IntakeItem(fit_decision="fits", text="pay online", kind="feature", evidence="customers pay online", build="not_possible",
                     candidate_capability_id="online-payments", fit_evidence=["customers pay online"])
    c = grounded(text, cafe(pay))
    assert item(c, "pay online").resolution == "unsupported" and item(c, "pay online").resolved_to == "online-payments"
    c = grounded(text, cafe(pay.model_copy(update={"candidate_capability_id": "made-up"})))
    assert item(c, "pay online").resolution == "talk"


# ---------------------------------------------------------------- 2.3 kind M through the graph
def test_salon_menu_is_asked_in_the_models_words_with_the_suggested_buttons(graph, monkeypatch):
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK))
    q = pending(result)
    assert q["kind"] == "M" and q["text"] == MENU_QUESTION and q["allow_you_decide"] and q["allow_other_text"]
    assert [(o["option_id"], o["label"]) for o in q["options"]] == [
        ("services-price-list", CAT.features["services-price-list"].name),
        ("menu-catalog", CAT.features["menu-catalog"].name), (wish.LEAVE_OUT, "Leave it out")]


def test_w18_pressing_a_suggested_feature_maps_it_without_a_model_call(graph, monkeypatch):
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK))
    result = reply(graph, config, pending(result), kind="option", option_ids=["services-price-list"])
    screen = to_summary(graph, result, config)
    c = clarification_now(graph, config)
    assert c.wish_talks[0].outcome == "mapped" and [t.who for t in c.wish_talks[0].turns] == ["forge", "owner"]
    ids = {m.feature_id for m in c.matches}
    assert "services-price-list" in ids and "menu-catalog" not in ids
    assert any(line["status"] == "Your choice" and line["asked"] == "a menu" for line in screen["heard"])


def test_leave_it_out_button_drops_the_wish(graph, monkeypatch):
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK))
    result = reply(graph, config, pending(result), kind="option", option_ids=[wish.LEAVE_OUT])
    to_summary(graph, result, config)
    c = clarification_now(graph, config)
    assert item(c, "a menu").resolution == "dropped_by_user" and c.wish_talks[0].outcome == "dropped"


def test_w17_you_decide_on_a_wish_leaves_it_out_and_says_so(graph, monkeypatch):
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK))
    result = reply(graph, config, pending(result), kind="you_decide")
    to_summary(graph, result, config)
    c = clarification_now(graph, config)
    assert item(c, "a menu").resolution == "left_out" and c.wish_talks[0].outcome == "left_out"
    assert any(a.text == '"I also want a menu" left out' and "You decide" in a.reason for a in c.assumptions)
    assert "menu-catalog" not in {m.feature_id for m in c.matches}


def test_w03_two_unclear_replies_use_up_the_follow_ups_and_the_wish_is_left_out(graph, monkeypatch):
    again = WishTurnDecision(fit_decision="ask_what_you_mean", question="A list of your services and prices, or a "
                             "food or drinks list?", feature_ids=["services-price-list", "menu-catalog"])
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK), answer=never_called, turns=scripted(again, again))
    asked = []
    while (q := pending(result)) and q.get("kind") == "M":
        asked.append(q)
        result = reply(graph, config, q, kind="other", text="menu")
    assert len(asked) == 2                                                  # never a third question about it
    to_summary(graph, result, config)
    c = clarification_now(graph, config)
    assert item(c, "a menu").resolution == "left_out" and c.wish_talks[0].follow_ups_used == 2
    assert any("could not work out" in a.reason for a in c.assumptions)


def test_w16_no_questions_left_means_the_wish_is_left_out_and_told():
    c = grounded(SALON, salon(MENU_ASK))
    limits = Limits()
    c.questions_used = limits.max_questions
    assert slots.select_next(c, CAT, limits) == ("defaults", None)
    assert slots.apply_defaults(c, CAT, limits) == []
    assert item(c, "a menu").resolution == "left_out"
    assert any(a.text == '"I also want a menu" left out' and "no questions left" in a.reason for a in c.assumptions)


def test_w22_with_wish_talk_off_the_old_path_gives_the_same_result():
    old = grounded(SALON, salon(MENU_ASK.model_copy(update={k: IntakeItem.model_fields[k].default for k in (
        "fit_decision", "fit_question", "fit_reason")} | {"fit_feature_ids": [], "fit_evidence": []})))
    off = grounded(SALON, salon(MENU_ASK), Limits(wish_talk=False))
    assert off.wish_talks == [] and [m.feature_id for m in off.matches] == [m.feature_id for m in old.matches]
    assert [(i.resolution, i.resolved_to) for i in off.requested_items] == [
        (i.resolution, i.resolved_to) for i in old.requested_items]
    assert briefs.draft_brief(off, CAT).features == briefs.draft_brief(old, CAT).features


# ================================================================ Day 3 (D-308): later turns, the real conversation
from agents import gateway  # noqa: E402
from agents.gateway import InvalidOutputError  # noqa: E402

TEA = "No, a real menu: we serve tea, coffee and snacks to waiting clients and I want to show it"


def m_questions(graph, result, config, *replies) -> tuple[list[dict], dict]:
    """Answer each kind M question with the next typed reply; returns the M questions asked and the last result."""
    asked, replies = [], list(replies)
    while (q := pending(result)) and q.get("kind") == "M":
        asked.append(q)
        result = reply(graph, config, q, kind="other", text=replies.pop(0))
    return asked, result


def line_for(screen: dict, asked: str) -> dict:
    return next(line for line in screen["heard"] if line["asked"] == asked)


# ---------------------------------------------------------------- 3.1 the wish call
def test_wish_prompt_has_the_rules_and_shows_the_whole_talk():
    rule = prompts.WISH_SYSTEM
    for words in ("in your own words", "ONE short", "Never ask the same question again", "Stay polite",
                  "do not mention the tone", "The latest clear statement wins", "do not answer that other topic",
                  "understood: false", "owner_explained", "changed_mind", "is not a reason to ask", "build:"):
        assert words in rule, words
    assert prompts.PROMPT_VERSIONS["wish"] == "v1.2" and prompts.PROMPT_VERSIONS["answer"] == "v6.3"
    business, features, unsupported = prompts.fit_blocks(
        ClarificationState(business_type="ladies salon", business_words=["ladies salon in Johar Town"]), CAT)
    user = prompts.wish_user(SALON, "I also want a menu", [("forge", MENU_QUESTION), ("owner", TEA)], 1, 2,
                             ["services-price-list"], business, features, unsupported)
    assert "THE BUSINESS SO FAR" in user and CAT.components["menu-catalog-grid"].description in user
    assert "Why not:" in user and "Follow-up questions used: 1 of 2" in user
    assert f"1. FORGE: {MENU_QUESTION}" in user and f"2. OWNER:\n<user_text>\n{TEA}\n</user_text>" in user
    for word in ("businessTypes", "usualFor"):
        assert word not in user


def test_the_wish_decision_stays_on_the_strict_path_and_defaults_to_understood():
    from agents import gateway
    assert gateway.fits_strict(WishTurnDecision) and gateway.fits_strict(AnswerInterpretation)
    d = WishTurnDecision(fit_decision="fits")
    assert d.understood and not d.owner_explained and d.build == "library" and d.feature_ids == []


# ---------------------------------------------------------------- 3.2 the turns (W-01 .. W-11, W-20)
def test_w01_owner_says_services_and_prices_so_the_price_list_is_their_choice(graph, monkeypatch):
    mapped = WishTurnDecision(fit_decision="map_to_feature", feature_ids=["services-price-list"],
                              evidence=["my services and prices"], reason="You mean the services you offer and their prices.")
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK), turns=scripted(mapped))
    asked, result = m_questions(graph, result, config, "my services and prices")
    screen = to_summary(graph, result, config)
    c = clarification_now(graph, config)
    talk = c.wish_talks[0]
    assert len(asked) == 1 and talk.follow_ups_used == 1 and talk.outcome == "mapped"
    assert [(t.who, t.text) for t in talk.turns][1:] == [("owner", "my services and prices")]
    ids = {m.feature_id for m in c.matches}
    assert "services-price-list" in ids and "menu-catalog" not in ids
    line = line_for(screen, "a menu")
    assert line["status"] == "Your choice" and "services you offer" in line["detail"]
    assert CAT.features["services-price-list"].name in line["detail"]


def test_w02_owner_explains_a_real_menu_so_it_is_added_as_asked(graph, monkeypatch):
    accept = WishTurnDecision(fit_decision="accept_with_reason", feature_ids=["menu-catalog"], owner_explained=True,
                              evidence=["we serve tea, coffee and snacks to waiting clients"],
                              reason="You serve tea and snacks to waiting clients and want to show them")
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK), turns=scripted(accept))
    asked, result = m_questions(graph, result, config, TEA)
    screen = to_summary(graph, result, config)
    c = clarification_now(graph, config)
    assert len(asked) == 1 and c.wish_talks[0].outcome == "accepted" and c.wish_talks[0].explained
    assert "menu-catalog" in {m.feature_id for m in c.matches}
    line = line_for(screen, "a menu")
    assert line["status"] == "Added as you asked"
    assert "waiting clients" in line["detail"] and "Not usual for a ladies salon" in line["detail"]


def test_day2_limit_a_typed_explanation_is_now_understood_and_not_asked_again(graph, monkeypatch):
    """KI-66: on Day 2 "I serve tea to waiting clients" was read only against the buttons, so the question came back."""
    accept = WishTurnDecision(fit_decision="accept_with_reason", feature_ids=["menu-catalog"], owner_explained=True,
                              evidence=["I serve tea to waiting clients"], reason="You serve tea to waiting clients")
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK), answer=never_called, turns=scripted(accept))
    asked, result = m_questions(graph, result, config, "I serve tea to waiting clients")
    assert len(asked) == 1 and (pending(result) or {}).get("kind") != "M"
    c = clarification_now(graph, config)
    assert item(c, "a menu").resolution == "feature" and item(c, "a menu").resolved_to == "menu-catalog"


def test_w03_the_second_question_is_never_the_first_one_again(graph, monkeypatch):
    same = WishTurnDecision(fit_decision="ask_what_you_mean", question=MENU_QUESTION,
                            feature_ids=["services-price-list", "menu-catalog"])
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK), turns=scripted(same, same))
    asked, result = m_questions(graph, result, config, "menu", "menu")
    assert len(asked) == 2 and asked[0]["text"] == MENU_QUESTION and asked[1]["text"] != MENU_QUESTION
    screen = to_summary(graph, result, config)
    line = line_for(screen, "a menu")
    assert line["status"] == "Left out" and "Use Change" in line["detail"]


def test_w04_typed_home_visits_map_to_booking_with_the_address_and_areas(graph, monkeypatch):
    text = "a website for my ladies salon in Johar Town with online booking. I also want delivery"
    delivery = IntakeItem(text="delivery", kind="feature", evidence="I also want delivery",
                          candidate_feature_id="order-request", fit_decision="ask_what_you_mean",
                          fit_feature_ids=["booking", "order-request"], fit_evidence=["I also want delivery"],
                          fit_question="Do you go to your clients' homes, or do you sell products you send out?")
    home = WishTurnDecision(fit_decision="map_to_feature", feature_ids=["booking"],
                            evidence=["I go to the customer's house for haircuts"], visitor_details=["home address"],
                            service_areas=["DHA", "Gulberg"], reason="You go to your clients' homes for haircuts.")
    out = salon(delivery, facts=[IntakeFact(key="fulfilment", value="delivery", evidence="I also want delivery")])
    result, config = run(graph, monkeypatch, text, out, turns=scripted(home))
    _, result = m_questions(graph, result, config, "I go to the customer's house for haircuts, in DHA and Gulberg")
    screen = to_summary(graph, result, config)
    c = clarification_now(graph, config)
    ids = {m.feature_id for m in c.matches}
    assert "booking" in ids and "order-request" not in ids and grounding.fact_value(c, "fulfilment") is None
    assert c.visitor_details == ["home address"] and c.service_areas == ["DHA", "Gulberg"]
    assert "Areas you serve: DHA, Gulberg." in screen["summary"] and "Delivers only to" not in screen["summary"]


def test_w05_owner_sells_hair_oil_so_products_and_orders_are_added_with_delivery(graph, monkeypatch):
    text = "a website for my ladies salon in Johar Town with online booking. I also want delivery"
    delivery = IntakeItem(text="delivery", kind="feature", evidence="I also want delivery",
                          candidate_feature_id="order-request", fit_decision="ask_what_you_mean",
                          fit_feature_ids=["booking", "order-request"], fit_evidence=["I also want delivery"],
                          fit_question="Do you go to your clients' homes, or do you sell products you send out?")
    oil = WishTurnDecision(fit_decision="map_to_feature", feature_ids=["product-grid", "order-request"],
                           evidence=["I sell hair oil and want to deliver it"], reason="You sell hair oil and deliver it.",
                           facts=[IntakeFact(key="fulfilment", value="delivery", evidence="want to deliver it")])
    out = salon(delivery, facts=[IntakeFact(key="fulfilment", value="delivery", evidence="I also want delivery")])
    result, config = run(graph, monkeypatch, text, out, turns=scripted(oil))
    _, result = m_questions(graph, result, config, "I sell hair oil and want to deliver it")
    result, data = data_questions(graph, result, config)
    assert not any(q["slot"].endswith(".fulfilment") for q in data)              # the owner already said it
    screen = pending(result)
    c = clarification_now(graph, config)
    assert {"product-grid", "order-request", "booking"} <= {m.feature_id for m in c.matches}
    assert grounding.fact_value(c, "fulfilment") == "delivery"
    assert line_for(screen, "delivery")["status"] == "Your choice"


def test_w08_a_rude_owner_gets_polite_questions_and_with_no_explanation_the_wish_is_left_out(graph, monkeypatch):
    polite = WishTurnDecision(fit_decision="ask_what_you_mean", understood=False,
                              question="Sure. Should the menu show your services and prices?")
    short = WishTurnDecision(fit_decision="accept_with_reason", feature_ids=["menu-catalog"], evidence=["do it"])
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK), turns=scripted(polite, short))
    asked, result = m_questions(graph, result, config, "just do it, are you stupid", "do it")
    assert len(asked) == 2
    screen = to_summary(graph, result, config)
    c = clarification_now(graph, config)
    assert item(c, "a menu").resolution == "left_out" and "menu-catalog" not in {m.feature_id for m in c.matches}
    built = [q["text"] for q in asked] + [q.get("note", "") for q in asked] + [a.reason for a in c.assumptions] \
        + [line["detail"] for line in screen["heard"]]
    assert not any("stupid" in text for text in built)


def test_w09_owner_changes_their_mind_and_the_summary_says_so(graph, monkeypatch):
    check_back = WishTurnDecision(fit_decision="ask_what_you_mean", understood=True,
                                  question="Got it. Shall we show your drinks and snacks with their prices?",
                                  feature_ids=["menu-catalog"])
    drop = WishTurnDecision(fit_decision="owner_drops", evidence=["actually forget it"],
                            changed_mind="actually forget it", reason="You decided not to have a menu.")
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK), turns=scripted(check_back, drop))
    asked, result = m_questions(graph, result, config, "yes a food menu for the waiting area", "actually forget it")
    assert len(asked) == 2 and asked[1]["context"] == {"asked": MENU_QUESTION}     # D-309: the reply is not echoed
    screen = to_summary(graph, result, config)
    c = clarification_now(graph, config)
    assert item(c, "a menu").resolution == "dropped_by_user" and c.wish_talks[0].outcome == "dropped"
    line = line_for(screen, "a menu")
    assert line["status"] == "Left out"
    assert 'You first said "yes a food menu for the waiting area", then "actually forget it"' in line["detail"]


def test_w10_an_off_topic_reply_is_asked_again_with_a_note_and_never_fails_the_run(graph, monkeypatch):
    off = WishTurnDecision(fit_decision="ask_what_you_mean", understood=False,
                           question="Let's stay with your site: should the menu list your services and prices?")
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK), turns=scripted(off, off))
    asked, result = m_questions(graph, result, config, "what is the capital of France", "and of Spain?")
    assert len(asked) == 2 and "note" not in asked[0] and "context" not in asked[0]
    assert asked[1]["note"] == wish.NOT_UNDERSTOOD and asked[1]["text"].startswith("Let's stay with your site")
    assert asked[1]["context"] == {"asked": asked[0]["text"]} and "capital" not in str(asked[1])   # not echoed (D-309)
    to_summary(graph, result, config)
    c = clarification_now(graph, config)
    assert c.status != "failed" and item(c, "a menu").resolution == "left_out"


def test_w11_broken_model_output_is_a_not_understood_turn_with_the_fallback_question(graph, monkeypatch, caplog):
    accept = WishTurnDecision(fit_decision="accept_with_reason", feature_ids=["menu-catalog"], owner_explained=True,
                              evidence=["we serve tea"])
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK),
                         turns=scripted(InvalidOutputError("bad output twice"), accept))
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        asked, result = m_questions(graph, result, config, "hmm", "we serve tea to waiting clients")
    assert len(asked) == 2 and asked[1]["text"] == 'You asked for "I also want a menu". What should it do on your site?'
    assert asked[1]["note"] == wish.NOT_UNDERSTOOD and "[wish_turn]" in caplog.text
    to_summary(graph, result, config)
    c = clarification_now(graph, config)
    assert c.status != "failed" and c.wish_talks[0].follow_ups_used == 2 and c.wish_talks[0].outcome == "accepted"


def test_follow_ups_run_out_after_the_owner_explained_so_it_is_added_as_asked():
    c = grounded(SALON, salon(MENU_ASK))
    talk = c.wish_talks[0]
    talk.follow_ups_used = 1
    talk.turns.append(WishTurn(who="owner", text=TEA))
    still = WishTurnDecision(fit_decision="ask_what_you_mean", owner_explained=True, question="Drinks only, or food too?",
                             evidence=["we serve tea, coffee and snacks"], reason="You serve tea to waiting clients")
    wish.apply_turn(c, talk.item_id, still, SALON, CAT)
    assert talk.status == "open" and talk.explained
    talk.follow_ups_used = 2
    wish.close_spent(c, Limits().max_wish_followups, CAT)
    assert talk.outcome == "accepted" and "menu-catalog" in {m.feature_id for m in c.matches}


def test_explained_needs_the_quote_in_a_reply_not_the_first_message():
    c = grounded(SALON, salon(MENU_ASK))
    talk = c.wish_talks[0]
    talk.turns.append(WishTurn(who="owner", text="menu"))
    claim = WishTurnDecision(fit_decision="ask_what_you_mean", owner_explained=True, evidence=["I also want a menu"],
                             question="What should the menu show?")
    wish.apply_turn(c, talk.item_id, claim, SALON, CAT)
    assert not talk.explained                                       # only the first words, repeated: not explained
    wish.run_out(c, talk.item_id, CAT, "We could not work out what it should do.")
    assert talk.outcome == "left_out"


def test_w20_two_wishes_share_the_questions_and_the_rest_is_left_out_and_told(graph, monkeypatch):
    text = SALON + " and delivery"
    delivery = IntakeItem(text="delivery", kind="feature", evidence="and delivery", candidate_feature_id="order-request",
                          fit_decision="ask_what_you_mean", fit_feature_ids=["booking", "order-request"],
                          fit_evidence=["and delivery"], fit_question="Do you go to clients' homes?")
    unclear = [WishTurnDecision(fit_decision="ask_what_you_mean", question=f"Question {n}?") for n in range(4)]
    result, config = run(graph, monkeypatch, text, salon(MENU_ASK, delivery), turns=scripted(*unclear))
    asked, result = m_questions(graph, result, config, "hmm", "hmm", "hmm", "hmm")
    assert len(asked) == Limits().max_questions == 4
    assert [q["slot"] for q in asked].count(asked[0]["slot"]) == 2              # each wish gets its own 2 turns
    screen = to_summary(graph, result, config)
    c = clarification_now(graph, config)
    assert [t.outcome for t in c.wish_talks] == ["left_out", "left_out"]
    assert {line["status"] for line in screen["heard"] if line["asked"] in ("a menu", "delivery")} == {"Left out"}


def test_no_question_left_takes_the_same_ran_out_rule():
    c = grounded(SALON, salon(MENU_ASK))
    c.wish_talks[0].explained = True                       # even an explained wish with no question left...
    c.wish_talks[0].turns.append(WishTurn(who="owner", text=TEA))
    limits = Limits()
    c.questions_used = limits.max_questions
    slots.apply_defaults(c, CAT, limits)
    assert c.wish_talks[0].outcome == "accepted"           # ...takes the same "ran out" rule: added as asked


def test_wish_talk_off_opens_no_talk_so_no_wish_call_is_made():
    c = grounded(SALON, salon(MENU_ASK), Limits(wish_talk=False))
    assert c.wish_talks == [] and all(g.kind != "M" for g in slots.open_gaps(c, CAT, Limits(wish_talk=False)))


# ---------------------------------------------------------------- 3.3 answers to other questions carry details and areas
def test_a_typed_answer_to_the_visitor_question_can_add_details_and_areas(graph, monkeypatch):
    answer = AnswerInterpretation(understood=True, option_ids=["order-request"], visitor_details=["home address"],
                                  service_areas=["DHA", "DHA "])
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: BAKERY_INTAKE, GeneratedTests: generated_tests_for_every_feature, BriefReview: BriefReview(),
        AnswerInterpretation: answer}))
    result, config = start(graph, "a website for my bakery with our menu")
    q = pending(result)
    assert q["kind"] == "B" and "note" not in q and "context" not in q         # other questions look as before
    reply(graph, config, q, kind="other", text="people order cakes and we bring them to their home in DHA")
    c = clarification_now(graph, config)
    assert c.visitor_details == ["home address"] and c.service_areas == ["DHA"]


# ---------------------------------------------------------------- 3.4 - 3.6 the summary
def test_w27_a_custom_part_is_shown_as_built_specially_with_what_it_will_not_do():
    c = grounded(CAFE, cafe(LOYALTY))
    line = next(h for h in briefs.heard_lines(c, CAT, briefs.draft_brief(c, CAT)) if h.asked == "loyalty card")
    assert line.status == "Built specially for you"
    assert line.detail.startswith("Loyalty stamp card: Shows how many stamps")
    assert briefs.MADE_NEW in line.detail and "It will not: Stamps are counted by the staff, not online." in line.detail


def test_an_adapted_part_says_what_was_changed_for_you():
    text = "a website for my clothes shop, show a size next to each price"
    sizes = IntakeItem(fit_decision="fits", text="size next to each price", kind="feature", evidence="show a size next to each price",
                       candidate_feature_id="product-grid", build="adapt", adapt_change="Show a size next to each price.",
                       fit_evidence=["show a size next to each price"])
    c = grounded(text, intake(business_type="clothes shop", goal="Sell clothes", items=[sizes]))
    line = next(h for h in briefs.heard_lines(c, CAT, briefs.draft_brief(c, CAT)) if h.asked == "size next to each price")
    assert line.status == "Included" and "(changed for you: Show a size next to each price)" in line.detail


def test_an_open_talk_stops_the_summary():
    c = grounded(SALON, salon(MENU_ASK))
    assert any(i.startswith("open wish talks: I also want a menu")
               for i in briefs.code_checks(briefs.draft_brief(c, CAT), c, CAT, Limits()))


# ---------------------------------------------------------------- W-19 a wish added on the summary screen
def test_w19_a_wish_added_later_opens_a_talk_through_the_same_flow():
    """The edit call does not judge fit yet (Day 4.1); an item that carries a judgement takes the same path."""
    c = grounded(SALON, salon())
    c.questions_used = 2
    grounding.items_from_model(c, [MENU_ASK.model_copy(update={"evidence": "add a food menu", "text": "a food menu",
                                                               "fit_evidence": ["add a food menu"]})],
                               "add a food menu", CAT)
    grounding.ground_items(c, CAT, Limits())
    action, q = slots.select_next(c, CAT, Limits())
    assert action == "ask" and q.kind == "M" and q.text == MENU_QUESTION
    c.questions_used = Limits().max_questions                           # none left: the "ran out" rule
    slots.apply_defaults(c, CAT, Limits())
    assert item(c, "a food menu").resolution == "left_out"


# ================================================================ Day 4 (D-309): edits, plan stage, build result
from agents.clarification.schemas import EditInterpretation as _Edit  # noqa: E402,F811
from test_clarification_flow import OWNER_REQUESTS, recorded_intake  # noqa: E402

FOOD_MENU = MENU_ASK.model_copy(update={"text": "a food menu", "evidence": "add a food menu",
                                        "fit_evidence": ["add a food menu"]})


def to_summary_then_edit(graph, monkeypatch, edit: _Edit, turns=None):
    """A salon request to the summary, then "Change something" with the given edit reading."""
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: salon(), GeneratedTests: generated_tests_for_every_feature, BriefReview: BriefReview(),
        AnswerInterpretation: never_called, WishTurnDecision: turns or never_called, _Edit: edit}))
    result, config = start(graph, SALON)
    screen = to_summary(graph, result, config)
    return graph.invoke(Command(resume={"decision": "edit", "edit_text": "add a food menu",
                                        "theme_id": screen["theme_selected"]}), config), config


# ---------------------------------------------------------------- 4.1 the edit call judges fit too
def test_edit_prompt_has_the_same_fit_rule_and_the_fit_blocks():
    assert prompts._FIT_RULE in prompts.EDIT_SYSTEM and prompts._FIT_RULE in prompts.INTAKE_SYSTEM
    assert prompts.PROMPT_VERSIONS["edit"] == "v6.3"
    user = prompts.edit_user([{"id": "booking", "name": "Booking"}], "add a food menu", "FEATURES", "CANNOT",
                             "Business (your earlier label): salon")
    assert user.index("THE BUSINESS SO FAR") < user.index("FEATURE LIST") < user.index("UNSUPPORTED LIST") \
        < user.index("<user_text>\nadd a food menu")
    old = prompts.edit_user([], "x", "FEATURES")                              # no blocks: as before
    assert "THE BUSINESS SO FAR" not in old and "UNSUPPORTED LIST" not in old


def test_w19_a_wish_added_on_the_summary_opens_a_talk_through_the_real_edit_call(graph, monkeypatch):
    accept = WishTurnDecision(fit_decision="accept_with_reason", feature_ids=["menu-catalog"], owner_explained=True,
                              evidence=["we serve tea, coffee and snacks to waiting clients"],
                              reason="You serve tea and snacks to waiting clients")
    edit = _Edit(understood=True, add_items=[FOOD_MENU], visitor_details=["hair length"])
    result, config = to_summary_then_edit(graph, monkeypatch, edit, turns=scripted(accept))
    q = pending(result)
    assert q["type"] == "question" and q["kind"] == "M" and q["text"] == MENU_QUESTION
    asked, result = m_questions(graph, result, config, TEA)
    screen = to_summary(graph, result, config)
    c = clarification_now(graph, config)
    assert "menu-catalog" in {m.feature_id for m in c.matches} and c.wish_talks[0].outcome == "accepted"
    assert line_for(screen, "a food menu")["status"] == "Added as you asked"
    assert "hair length" in c.visitor_details                                   # the edit can carry visitor details


def test_w19_you_decide_on_an_edit_wish_leaves_it_out_and_tells_it_once(graph, monkeypatch):
    edit = _Edit(understood=True, add_items=[FOOD_MENU])
    result, config = to_summary_then_edit(graph, monkeypatch, edit)
    q = pending(result)
    assert q["kind"] == "M"
    result = reply(graph, config, q, kind="you_decide")
    screen = to_summary(graph, result, config)
    assert line_for(screen, "a food menu")["status"] == "Left out"
    assert not any("left out" in a for a in screen["assumptions"])          # KI-67: told once, by the line
    c = clarification_now(graph, config)
    assert any(a.default_applied == "left_out" for a in c.assumptions)        # still logged as an assumption


def test_w19_with_wish_talk_off_an_edit_wish_takes_todays_path():
    c = grounded(SALON, salon(), Limits(wish_talk=False))
    grounding.items_from_model(c, [FOOD_MENU], "add a food menu", CAT)
    grounding.ground_items(c, CAT, Limits(wish_talk=False))
    assert c.wish_talks == [] and item(c, "a food menu").resolution == "feature"
    assert "menu-catalog" in {m.feature_id for m in c.matches}


def test_an_edit_item_that_simply_fits_is_added_as_today():
    c = grounded(SALON, salon())
    plain = IntakeItem(fit_decision="fits", text="a gallery", kind="feature", evidence="add a gallery", candidate_feature_id="gallery")
    grounding.items_from_model(c, [plain], "add a gallery", CAT)
    grounding.ground_items(c, CAT, Limits())
    assert item(c, "a gallery").fit is None and item(c, "a gallery").resolution == "feature"


# ---------------------------------------------------------------- KI-67 rough edges
def test_the_re_ask_shows_our_question_and_never_the_owners_own_reply(graph, monkeypatch):
    rude = WishTurnDecision(fit_decision="ask_what_you_mean", understood=False, question="Should it list your prices?")
    result, config = run(graph, monkeypatch, SALON, salon(MENU_ASK), turns=scripted(rude, rude))
    asked, _ = m_questions(graph, result, config, "you idiot", "whatever")
    assert asked[1]["context"] == {"asked": MENU_QUESTION} and "idiot" not in str(asked[1])


# ---------------------------------------------------------------- W-26 custom parts that need payment or login
@pytest.mark.parametrize("description,cap", [
    ("A card that shows the stamps; customers pay online for the deposit.", "online-payments"),
    ("Members log in to see how many stamps they have.", "user-accounts-login"),
    ("Each customer opens their account page to see the stamps.", "user-accounts-login"),
])
def test_w26_a_custom_part_that_needs_payment_or_login_is_not_possible(description, cap, caplog):
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        c = grounded(CAFE, cafe(LOYALTY.model_copy(update={"agreed_description": description})))
    card = item(c, "loyalty card")
    assert card.resolution == "unsupported" and card.resolved_to == cap and grounding.custom_items(c) == []
    assert "custom_capability" in caplog.text
    brief = briefs.draft_brief(c, CAT)
    line = next(h for h in brief.heard if h.asked == "loyalty card")
    assert line.status == "Not possible" and not any(f.tier == "custom" for f in brief.features)


def test_w26_what_a_custom_part_will_not_do_is_not_read_as_a_need():
    c = grounded(CAFE, cafe(LOYALTY.model_copy(update={"cannot_promise": ["No online payments or log in."]})))
    assert item(c, "loyalty card").resolution == "custom"


# ---------------------------------------------------------------- 4.2 a plan change that does not fit the business
def test_fix_prompt_refuses_a_change_that_does_not_fit_and_says_so_in_unsure():
    from agents.planning import prompts as plan_prompts
    assert "does not fit the business in BUSINESS" in plan_prompts.FIX_SYSTEM and "unsure" in plan_prompts.FIX_SYSTEM
    user = plan_prompts.fix_user({"site": {}}, [], "add home delivery of food", None,
                                 {"business_type": "hair salon", "goal": "Bookings"})
    assert user.startswith("BUSINESS:") and "hair salon" in user
    assert not plan_prompts.fix_user({"site": {}}, ["1: x"]).startswith("BUSINESS")   # fix rounds as before


def test_a_patchs_unsure_note_reaches_the_plan_screen_notes():
    from agents.planning import assemble
    from agents.planning.schemas import PlanPatch
    from test_planning import salon_data, salon_site
    site = salon_site().model_dump(mode="json")
    note = "Home delivery of food was not added: this is a hair salon."
    s, _ = assemble.apply_patch(site, salon_data().model_dump(mode="json"), PlanPatch(unsure=[note, note]))
    assert s.unsure.count(note) == 1 and s.sections == assemble.tidy(salon_site()).sections


# ---------------------------------------------------------------- 4.4 adapt_note through the planner
def test_site_prompt_tells_the_planner_to_use_the_agreed_change():
    from agents.planning import prompts as plan_prompts
    assert "adapt_note" in plan_prompts.SITE_SYSTEM and "customise" in plan_prompts.SITE_SYSTEM


def test_an_agreed_change_the_plan_left_out_gets_a_note_and_a_planned_one_does_not():
    from agents.planning.schemas import CustomiseOut
    from test_planning import built_plan, salon_brief, salon_site
    brief = salon_brief()
    prices = next(f for f in brief.features if f.id == "services-price-list")
    prices.adapt_note = "Show how long each service takes next to its price."
    _, plan = built_plan(brief)
    notes = [a.text for a in plan.assumptions if a.reason == "Planned without the agreed change"]
    assert len(notes) == 1 and "Show how long each service takes next to its price" in notes[0]
    site = salon_site()
    next(s for s in site.sections if s.feature_id == "services-price-list").customise = CustomiseOut(
        change="Show how long each service takes next to its price.")
    _, plan = built_plan(brief, site)
    assert not any(a.reason == "Planned without the agreed change" for a in plan.assumptions)
    _, plan = built_plan()                                                      # no adapt_note: nothing new
    assert not any(a.reason == "Planned without the agreed change" for a in plan.assumptions)


# ---------------------------------------------------------------- W-28 the build result per custom part
def _gate(ok=True, written=(), fallbacks=()):
    from agents.frontend_generator.gate import GateResult
    return GateResult(ok=ok, files={}, written={sid: object() for sid in written}, fallbacks=list(fallbacks))


def test_w28_a_custom_part_the_gate_dropped_is_could_not_be_finished_and_the_rest_built():
    from agents.frontend_generator.agent import part_outcomes
    from agents.state import Customise
    from test_planning import built_plan
    _, plan = built_plan()
    custom = next(c for c in plan.components if c.custom)
    library = next(c for c in plan.components if c.feature_id == "services-price-list")
    library.customise = Customise(change="Show the time next to each price.")
    both = {custom.section_id, library.section_id}

    dropped = part_outcomes(plan, both, set(), _gate(written=[library.section_id],
                                                     fallbacks=[("Loyalty stamp card", "still failing after 4 fix rounds")]))
    by = {o.kind: o for o in dropped}
    assert not by["custom"].built and by["custom"].name == "Loyalty stamp card"
    assert by["custom"].reason == "Its code did not pass our checks. A plain section shows instead."
    assert by["adapted"].built and by["adapted"].reason == ""
    assert "rounds" not in by["custom"].reason and ".tsx" not in by["custom"].reason       # plain words only

    spent = part_outcomes(plan, both, set(), _gate(written=[custom.section_id], fallbacks=[
        (f"{by['adapted'].name} (customised)", "the spending limit was reached")]))
    assert {o.kind: o.reason for o in spent}["adapted"].startswith("The spending limit for this site was reached.")
    unwritten = part_outcomes(plan, both, {custom.section_id}, _gate(written=[library.section_id]))
    assert {o.kind: o.reason for o in unwritten}["custom"].startswith("It could not be written.")
    assert all(o.built for o in part_outcomes(plan, both, set(), _gate(written=list(both))))
    assert not any(o.built for o in part_outcomes(plan, both, set(), _gate(ok=False, written=list(both))))
    assert part_outcomes(plan, set(), set(), _gate())[0].built                   # drawn by code: built


def test_w28_the_build_result_lists_the_parts_only_when_there_are_some():
    from backend.routes.requests import build_outcome
    from agents.state import AgentArtifacts, PartOutcome
    done = {"integration": AgentArtifacts(agent="integration", status="done")}
    assert build_outcome({"artifacts": {**done, "frontend": AgentArtifacts(agent="frontend", status="done")}}) == \
        {"status": "done", "reason": ""}
    part = PartOutcome(name="Loyalty stamp card", kind="custom", built=False, reason="Its code did not pass our checks.")
    out = build_outcome({"artifacts": {**done, "frontend": AgentArtifacts(agent="frontend", status="done", parts=[part])}})
    assert out["status"] == "done" and out["parts"] == [part.model_dump()]


def test_part_outcomes_survive_strict_checkpoint_serialisation():
    from agents.state import AgentArtifacts, PartOutcome
    serde = JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())
    art = AgentArtifacts(agent="frontend", parts=[PartOutcome(name="x", kind="adapted", built=True)])
    assert serde.loads_typed(serde.dumps_typed(art)) == art


# ---------------------------------------------------------------- 4.3 the owner set R1-R12 with the wish talk on
def _two_ways(request: dict) -> list[dict]:
    """The recorded items with two different features equally likely (not one kind of section, Day 4)."""
    return [i for i in request["intake"]["items"]
            if i.get("alternative") and not grounding.same_kind(i["feature"], i["alternative"], CAT)]


def first_look(_user) -> WishTurnDecision:
    """D-310: the wish call's first look at a wish read as "fits" with two features equally likely: it asks."""
    return WishTurnDecision(fit_decision="ask_what_you_mean", reason="Two parts could show this.",
                            question="Should this be a page about your team, or answers to the questions you get?")


def _with_fit_fields(request: dict) -> IntakeOutput:
    """The recorded reading with the new fields filled the way a model that judged every wish to fit would."""
    out = recorded_intake(request)
    for it in out.items:
        it.fit_decision, it.fit_reason, it.fit_evidence = "fits", "It suits this business.", [it.evidence]
    out.business_words = [out.items[0].evidence] if out.items else []
    return out


def _drive_with_replies(graph, config, result, replies: list[str]) -> tuple[list[dict], dict | None]:
    """Like the metrics driver, but a wish question (kind M) gets the next typed reply."""
    asked = []
    for _ in range(12):
        q = pending(result)
        if not q or q.get("type") != "question":
            return asked, q if q and q.get("type") == "confirmation" else None
        asked.append(q)
        result = (reply(graph, config, q, kind="other", text=replies.pop(0)) if q.get("kind") == "M"
                  else graph.invoke(Command(resume=metrics.pick(q)), config))
    return asked, None


from test_clarification_flow import metrics  # noqa: E402


@pytest.mark.parametrize("request_id", [r["id"] for r in OWNER_REQUESTS])
def test_owner_set_with_fit_fields_and_wish_talk_on_ends_as_before(graph, monkeypatch, request_id):
    request = next(r for r in OWNER_REQUESTS if r["id"] == request_id)
    two_ways = _two_ways(request)
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: _with_fit_fields(request), GeneratedTests: generated_tests_for_every_feature,
        BriefReview: BriefReview(), WishTurnDecision: first_look if two_ways else never_called}))
    result, config = start(graph, request["text"])
    asked, screen = metrics.drive(graph, config, result)
    report = metrics.measure(request, asked, screen)
    assert metrics.clean(report), report
    # every wish fits: no talk, no wish call; D-310: "fits" with two features equally likely (R12) is looked at again
    # and asked in the model's own words, never the old fixed question
    assert len(clarification_now(graph, config).wish_talks) == len(two_ways)
    assert all(q["kind"] != "C" for q in asked)


UNCLEAR = " I also want something special for my regular customers."


@pytest.mark.parametrize("request_id", [r["id"] for r in OWNER_REQUESTS])
def test_owner_set_with_one_unclear_wish_talked_about_and_dropped(graph, monkeypatch, request_id):
    """Each owner request plus one unclear wish: one question in the model's words, a typed reply, the owner drops it.
    Everything the owner asked for is still accounted for, and the wish is told once as Left out."""
    request = next(r for r in OWNER_REQUESTS if r["id"] == request_id)
    out = recorded_intake(request)
    out.items.append(IntakeItem(
        text="something special for regular customers", kind="feature",
        evidence="something special for my regular customers", fit_decision="ask_what_you_mean",
        fit_evidence=["something special for my regular customers"],
        fit_question="What would you like to give your regular customers on the site, for example a discount note?",
        fit_reason="It is not clear what it should do."))
    drop = WishTurnDecision(fit_decision="owner_drops", evidence=["leave it out for now"],
                            reason="You chose to leave it out.")
    two_ways = _two_ways(request)                    # D-310: R12's two-way wish is talked about first, then mapped
    mapped = [WishTurnDecision(fit_decision="map_to_feature", feature_ids=[i["feature"]], evidence=[i["evidence"]],
                               reason="You said which one.") for i in two_ways]
    replies = scripted(*mapped, drop)
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: out, GeneratedTests: generated_tests_for_every_feature, BriefReview: BriefReview(),
        WishTurnDecision: lambda user: first_look(user) if "nothing yet" in user else replies(user)}))
    result, config = start(graph, request["text"] + UNCLEAR)
    asked, screen = _drive_with_replies(graph, config, result,
                                        [i["evidence"] for i in two_ways] + ["leave it out for now"])
    assert screen is not None and [q["kind"] for q in asked].count("M") == 1 + len(two_ways)
    report = metrics.measure(request, [q for q in asked if q["kind"] != "M"], screen)
    assert report["missing_lines"] == [] and report["missing_features"] == [] and report["internal_notes"] == [], report
    lines = [h for h in screen["heard"] if h["asked"] == "something special for regular customers"]
    assert len(lines) == 1 and lines[0]["status"] == "Left out"
    assert not any("special" in a for a in screen["assumptions"])


# ================================================================ D-310: the fit judgement is required and always used
# Paid runs P1-P4 gave three paths for the same first message: the model's "fits" with two features equally likely went
# to the old fixed question (P1, P2), a missing or "fits" judgement added the menu silently (P3), only "ask" reached the
# talk (P4). These tests replay those model outputs offline.

P1_TEXT = "Ladies hair salon in Johar Town. Clients book haircuts and facials. I want a menu on the site."
P1_BOOK = IntakeItem(fit_decision="fits", text="book haircuts and facials", kind="feature",
                     evidence="Clients book haircuts and facials", candidate_feature_id="booking")
OWN_QUESTION = "When you say menu, do you mean a list of your services and their prices, or something else?"
FIRST_LOOK_ASK = WishTurnDecision(fit_decision="ask_what_you_mean", feature_ids=["services-price-list", "menu-catalog"],
                                  question=OWN_QUESTION, reason="A menu is unusual for a salon.")


def p1(menu: IntakeItem) -> IntakeOutput:
    return intake(business_type="ladies hair salon", goal="Let clients view the salon menu and book",
                  business_words=["Ladies hair salon in Johar Town"], items=[P1_BOOK, menu],
                  facts=[IntakeFact(key="location", value="Johar Town", evidence="in Johar Town")])


def menu_item(**kw) -> IntakeItem:
    return IntakeItem(text="a menu on the site", kind="feature", evidence="I want a menu on the site", **kw)


TWO_WAYS = menu_item(fit_decision="fits", candidate_feature_id="services-price-list",
                     alternative_feature_id="menu-catalog")                  # what P1 and P2 got
NO_JUDGEMENT = menu_item(candidate_feature_id="menu-catalog")                 # what P3 got when the model left it out


def logged(caplog, tag: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "forge.fallback" and f"[{tag}]" in r.getMessage()]


def test_d310_fit_decision_is_required_in_the_schema_the_model_gets():
    from openai.lib._parsing._completions import type_to_response_format_param
    item_schema = IntakeOutput.model_json_schema()["$defs"]["IntakeItem"]
    assert "fit_decision" in item_schema["required"] and "default" not in item_schema["properties"]["fit_decision"]
    strict = type_to_response_format_param(IntakeOutput)["json_schema"]["schema"]["$defs"]["IntakeItem"]
    assert "fit_decision" in strict["required"] and "default" not in strict["properties"]["fit_decision"]
    assert "fits" not in str(item_schema["properties"]["fit_decision"].get("default", ""))
    assert gateway.fits_strict(EditInterpretation)                      # the edit stays on the strict path


def test_d310_prompts_ask_for_a_judgement_on_every_item_and_tie_two_features_to_a_question():
    rule = prompts.INTAKE_SYSTEM
    assert "required for EVERY item" in rule and "the usual case" not in rule
    assert "when you set alternative_feature_id, the meaning is unclear: ask" in rule
    assert "nor an item you ask about" in rule                            # the goal leaves an asked wish out
    assert "required for EVERY item" in prompts.EDIT_SYSTEM
    assert "LEFT OUT" in prompts.REVIEW_SYSTEM and "goal:" in prompts.REVIEW_SYSTEM
    assert "visitors must say where" in prompts.WISH_SYSTEM
    first = prompts.wish_user("req", "a menu", [], 0, 2, [], "", "", "")
    assert "nothing yet" in first and "first look" in first
    assert "nothing yet" not in prompts.wish_user("req", "a menu", [("forge", "Q?")], 1, 2, [], "", "", "")
    assert (prompts.PROMPT_VERSIONS["review"], prompts.PROMPT_VERSIONS["wish"]) == ("v6.3", "v1.2")


def test_d310_p1_fits_with_two_features_is_asked_in_the_models_words_not_the_old_question(graph, monkeypatch, caplog):
    seen = []

    def look(user):
        seen.append(user)
        return FIRST_LOOK_ASK
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        result, config = run(graph, monkeypatch, P1_TEXT, p1(TWO_WAYS), turns=look)
    q = pending(result)
    assert q["kind"] == "M" and q["text"] == OWN_QUESTION and "Which of these did you mean" not in q["text"]
    assert [o["option_id"] for o in q["options"]] == ["services-price-list", "menu-catalog", wish.LEAVE_OUT]
    assert len(seen) == 1 and "nothing yet" in seen[0]                      # one first look by the wish call
    assert any("two features equally likely" in m for m in logged(caplog, "wish_fit"))
    c = clarification_now(graph, config)
    assert "menu-catalog" not in {m.feature_id for m in c.matches} and "services-price-list" not in {m.feature_id for m in c.matches}
    # P2: the owner presses the services button: price list, no food menu
    screen = to_summary(graph, reply(graph, config, q, kind="option", option_ids=["services-price-list"]), config)
    ids = {f["id"] for f in screen["features"]}
    assert "services-price-list" in ids and "menu-catalog" not in ids


def test_d310_p3_a_missing_judgement_is_not_fits_the_model_looks_again(graph, monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        result, config = run(graph, monkeypatch, P1_TEXT, p1(NO_JUDGEMENT), turns=lambda _u: FIRST_LOOK_ASK)
    q = pending(result)
    assert q["kind"] == "M" and q["text"] == OWN_QUESTION
    assert any("no fit judgement from the model" in m for m in logged(caplog, "wish_fit"))
    assert "menu-catalog" not in {m.feature_id for m in clarification_now(graph, config).matches}   # not added silently


def test_d310_a_missing_judgement_that_the_model_then_says_fits_is_added_without_a_question(graph, monkeypatch, caplog):
    fits = WishTurnDecision(fit_decision="fits", reason="Your clients see what they can order.")
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        result, config = run(graph, monkeypatch, P1_TEXT, p1(NO_JUDGEMENT), turns=lambda _u: fits)
    screen = to_summary(graph, result, config)                             # no question about the menu
    assert "menu-catalog" in {f["id"] for f in screen["features"]}
    assert any("judged again: fits" in m for m in logged(caplog, "wish_fit"))


def test_d310_a_missing_judgement_with_broken_output_is_asked_never_fits(graph, monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        result, config = run(graph, monkeypatch, P1_TEXT, p1(NO_JUDGEMENT),
                             turns=scripted(InvalidOutputError("bad output twice")))
    q = pending(result)
    assert q["kind"] == "M" and q["text"] == 'You asked for "I want a menu on the site". What should it do on your site?'
    assert any("no usable output" in m for m in logged(caplog, "wish_fit")) and logged(caplog, "wish_question")
    assert "menu-catalog" not in {m.feature_id for m in clarification_now(graph, config).matches}


def test_d310_a_missing_judgement_with_no_call_left_is_asked_without_a_call(graph, monkeypatch, caplog):
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: p1(NO_JUDGEMENT), GeneratedTests: generated_tests_for_every_feature, BriefReview: never_called,
        WishTurnDecision: never_called}))
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        result, config = start(graph, P1_TEXT, Limits(call_hard_cap=2))  # intake used the only free call
    q = pending(result)
    assert q["kind"] == "M" and any("no model call left" in m for m in logged(caplog, "wish_fit"))


def test_d310_with_the_wish_talk_off_the_old_paths_are_unchanged(graph, monkeypatch):
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: p1(TWO_WAYS), GeneratedTests: generated_tests_for_every_feature, BriefReview: BriefReview(),
        WishTurnDecision: never_called}))
    result, _ = start(graph, P1_TEXT, Limits(wish_talk=False))
    assert pending(result)["kind"] == "C"                                  # the old fixed question, as before
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: p1(NO_JUDGEMENT), GeneratedTests: generated_tests_for_every_feature, BriefReview: BriefReview(),
        WishTurnDecision: never_called}))
    result, config = start(graph, P1_TEXT, Limits(wish_talk=False))
    screen = to_summary(graph, result, config)
    assert "menu-catalog" in {f["id"] for f in screen["features"]} and clarification_now(graph, config).wish_talks == []


def test_d310_grounding_alone_never_leaves_a_two_way_wish_for_the_old_question(caplog):
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        c = grounded(P1_TEXT, p1(TWO_WAYS))                                 # no node, so no first look: the safety net
    menu = item(c, "a menu on the site")
    assert menu.resolution == "talk" and all(g.kind != "C" for g in slots.open_gaps(c, CAT, Limits()))
    assert c.wish_talks[0].feature_ids == ["services-price-list", "menu-catalog"]
    assert logged(caplog, "wish_fit") and logged(caplog, "wish_question")
    assert "wish_talk" in c.risk_flags


def test_d310_the_models_own_judgement_is_logged_too(caplog):
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        grounded(SALON, salon(MENU_ASK))
    assert any(m.startswith("model decided [wish_fit]") and "ask_what_you_mean" in m
               for m in logged(caplog, "wish_fit"))


LEFT_OUT_REVIEW = BriefReview(missed_requests=["a menu", "ladies salon in Johar Town", "a gallery of my work"],
                              goal="Let clients see the salon and book a time online.")


def test_d310_p4_a_left_out_wish_is_told_once_and_not_again_under_please_check(graph, monkeypatch):
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: salon(MENU_ASK), GeneratedTests: generated_tests_for_every_feature, BriefReview: LEFT_OUT_REVIEW,
        WishTurnDecision: never_called}))
    result, config = start(graph, SALON)
    q = pending(result)
    screen = to_summary(graph, reply(graph, config, q, kind="you_decide"), config)
    assert [h["status"] for h in screen["heard"] if h["asked"] == "a menu"] == ["Left out"]
    # the left-out wish and the words about where the salon is are not "missed"; a real miss is still shown
    assert screen["please_check"] == ['We may not have covered: "a gallery of my work".']
    assert not any("menu" in a for a in screen["assumptions"])


def test_d310_the_goal_line_is_rewritten_from_what_was_settled(graph, monkeypatch):
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: salon(MENU_ASK).model_copy(update={"goal": "Show the salon menu"}),
        GeneratedTests: generated_tests_for_every_feature, BriefReview: LEFT_OUT_REVIEW, WishTurnDecision: never_called}))
    result, config = start(graph, SALON)
    screen = to_summary(graph, reply(graph, config, pending(result), kind="you_decide"), config)
    assert "Goal: Let clients see the salon and book a time online." in screen["summary"]
    assert "salon menu" not in screen["summary"]
    assert clarification_now(graph, config).goal == "Let clients see the salon and book a time online."


def test_d310_an_applied_answer_is_not_reported_as_missed(graph, monkeypatch):
    mapped = WishTurnDecision(fit_decision="map_to_feature", feature_ids=["services-price-list"],
                              evidence=["my services and their prices"], reason="You want your services and prices.")
    review = BriefReview(missed_requests=["yes, my services and their prices"])
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: salon(MENU_ASK), GeneratedTests: generated_tests_for_every_feature, BriefReview: review,
        WishTurnDecision: scripted(mapped)}))
    result, config = start(graph, SALON)
    result = reply(graph, config, pending(result), kind="other", text="yes, my services and their prices")
    screen = to_summary(graph, result, config)
    assert screen["please_check"] == [] and "services-price-list" in {f["id"] for f in screen["features"]}


def test_d310_unsafe_or_missing_review_goal_keeps_the_goal():
    assert nodes._goal(None) is None and nodes._goal("  ") is None
    assert nodes._goal("<b>x</b>") is None and nodes._goal("x" * 201) is None
    assert nodes._goal(" Book  a time. ") == "Book a time."


def test_d310_with_the_talk_off_the_review_filter_is_as_before():
    c = ClarificationState(slots=slots.init_slots(), business_words=["ladies salon in Johar Town"])
    assert not profile.covered(c, "ladies salon in Johar Town")
    assert profile.covered(c, "ladies salon in Johar Town", told=True)


def test_d310_the_review_sees_what_was_left_out():
    c = grounded(SALON, salon(MENU_ASK))
    wish.leave_out(c, item(c, "a menu").item_id, "You chose to leave it out.")
    view = briefs.brief_view_for_model(briefs.draft_brief(c, CAT))
    assert view["LEFT OUT"] == ["a menu"]
