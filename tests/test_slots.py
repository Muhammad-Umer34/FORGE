"""Slot checklist, gaps and question policy (v6 Sections 6 and 8, D-102, D-104, D-219). No model calls."""
from agents.catalogue import load_catalogue
from agents.clarification import grounding, slots
from agents.clarification.schemas import UserAnswer
from agents.state import ClarificationState, Limits, Question, RequestedItem

CAT = load_catalogue()
LIMITS = Limits()


def state(**kwargs) -> ClarificationState:
    return ClarificationState(slots=slots.init_slots(), **kwargs)


def answered(c: ClarificationState, name: str, values: list[str]) -> None:
    s = slots.get_slot(c, name)
    s.status, s.values, s.source = "answered", values, "user_stated"
    if name == "purpose" and not c.business_type:   # as intake does: a stated purpose names the business (D-261)
        c.business_type = values[0]


def ask(c: ClarificationState) -> Question:
    action, q = slots.select_next(c, CAT, LIMITS)
    assert action == "ask"
    c.questions.append(q)
    return q


def test_empty_request_asks_purpose_first_without_you_decide():
    c = state()
    gaps = slots.open_gaps(c, CAT, LIMITS)
    assert [g.key for g in gaps] == ["purpose", "visitor_actions"]
    q = ask(c)
    assert q.kind == "A" and not q.allow_you_decide
    assert {o.option_id for o in q.options} == {b.baseline_id for b in CAT.baselines}


def test_clear_request_asks_nothing():
    c = state()
    answered(c, "purpose", ["bakery"])
    grounding.add_match(c, CAT, "order-request", "user_stated")
    slots.fill_slots_from_items(c)
    assert slots.open_gaps(c, CAT, LIMITS) == []                     # nothing blocks the draft
    assert slots.select_next(c, CAT, Limits(max_data_questions=0)) == ("draft", None)


def test_data_questions_come_last_and_are_capped():
    c = state()
    answered(c, "purpose", ["salon"])
    c.business_type = "hair salon"
    grounding.add_match(c, CAT, "booking", "user_stated")
    slots.fill_slots_from_items(c)
    action, q = slots.select_next(c, CAT, LIMITS)
    assert action == "ask" and q.kind == "F" and q.slot == "data:appointments.choose_staff"
    assert q.text == "Do clients choose who serves them?" and q.allow_you_decide and not q.allow_other_text
    assert [o.recommended for o in q.options] == [True, False]
    c.questions.append(q)
    slots.apply_option_answer(c, q, ["no"], CAT)
    assert c.data_choices == {"appointments.choose_staff": "no"}
    for _ in range(2):                                          # two more, then the cap of 3 is reached
        action, q = slots.select_next(c, CAT, LIMITS)
        assert action == "ask" and q.kind == "F"
        c.questions.append(q)
        slots.apply_you_decide(c, q, CAT)                      # "Let FORGE decide" stores nothing
    assert c.data_choices == {"appointments.choose_staff": "no"} and c.assumptions == []
    assert slots.select_next(c, CAT, LIMITS) == ("draft", None)


def test_restaurant_bookings_ask_about_tables_and_no_questions_when_out_of_budget():
    c = state()
    answered(c, "purpose", ["restaurant"])
    c.business_type = "Italian restaurant"
    grounding.add_match(c, CAT, "booking", "user_stated")
    slots.fill_slots_from_items(c)
    _, q = slots.select_next(c, CAT, LIMITS)
    assert q.slot == "data:table_reservations.party_max"
    c.questions_used = LIMITS.max_questions
    assert slots.select_next(c, CAT, LIMITS) == ("draft", None)


def test_visitor_question_is_multi_select_with_recommendation():
    c = state()
    answered(c, "purpose", ["bakery"])
    grounding.add_match(c, CAT, "menu-catalog", "user_stated")
    q = ask(c)
    assert q.kind == "B" and q.multi_select and q.allow_you_decide
    assert [o.option_id for o in q.options if o.recommended] == ["order-request"]   # catalog baseline


def test_nothing_known_is_never_guessed_when_questions_run_out():          # D-219 keeps this part of D-112
    c = state(questions_used=LIMITS.max_questions)
    action, _ = slots.select_next(c, CAT, LIMITS)
    assert action == "defaults"
    assert "what the website is for" in slots.apply_defaults(c, CAT, LIMITS)


def test_gaps_left_after_the_questions_get_stated_defaults():              # D-219, SL-04
    c = state(questions_used=LIMITS.max_questions, business_type="bakery",
              requested_items=[RequestedItem(item_id="i1", text="our team", candidate_feature_id="team",
                                             alternative_feature_id="faq")])      # two different sections (menu and product grid are one kind, Day 4)
    grounding.ground_items(c, CAT, Limits(wish_talk=False))      # the old kind C default; with the talk on: D-310
    assert {g.key for g in slots.open_gaps(c, CAT, LIMITS)} >= {"purpose", "visitor_actions", "item:i1"}
    assert slots.apply_defaults(c, CAT, LIMITS) == []
    assert slots.open_gaps(c, CAT, LIMITS) == []
    assert len(c.assumptions) == 3 and all("chosen for you" in a.text for a in c.assumptions)
    assert all(slots.get_slot(c, n).source == "user_delegated" for n in ("purpose", "visitor_actions"))


def test_same_slot_is_asked_at_most_twice():
    c = state()
    ask(c), ask(c)
    action, _ = slots.select_next(c, CAT, LIMITS)
    assert action == "defaults"


def test_answer_validation():
    q = Question(question_id="q1", number=1, kind="B", slot="visitor_actions", text="?", multi_select=True,
                 options=[], allow_you_decide=True)
    q.options = slots.build_question(slots.Gap("B", "visitor_actions", ""), state(), CAT, LIMITS).options
    assert slots.validate_answer(q, UserAnswer(question_id="q1", kind="option", option_ids=["booking"])) is None
    assert slots.validate_answer(q, UserAnswer(question_id="q9", kind="option", option_ids=["booking"]))
    assert slots.validate_answer(q, UserAnswer(question_id="q1", kind="option", option_ids=["hack"]))
    assert slots.validate_answer(q, UserAnswer(question_id="q1", kind="other", text="x"))   # free text off


def test_you_decide_is_logged_as_an_assumption():
    c = state(baseline_hint="catalog")
    answered(c, "purpose", ["shop"])
    q = ask(c)
    slots.apply_you_decide(c, q, CAT)
    actions = slots.get_slot(c, "visitor_actions")
    assert actions.status == "answered" and actions.source == "user_delegated"
    assert actions.values == ["order-request"]
    assert c.assumptions and c.assumptions[0].default_applied == "order-request"


def test_core_unsupported_item_asks_and_no_means_out_of_scope():
    c = state(requested_items=[RequestedItem(item_id="i1", text="online store with card payments",
                                             candidate_capability_id="online-payments", is_core=True)])
    grounding.ground_items(c, CAT)
    answered(c, "purpose", ["shop"])
    q = ask(c)
    assert q.kind == "D"
    slots.apply_option_answer(c, q, ["no"], CAT)
    assert c.out_of_scope is not None


def test_core_unsupported_item_yes_adds_the_alternative():
    c = state(requested_items=[RequestedItem(item_id="i1", text="card payments",
                                             candidate_capability_id="online-payments", is_core=True)])
    grounding.ground_items(c, CAT)
    answered(c, "purpose", ["shop"])
    q = ask(c)
    slots.apply_option_answer(c, q, ["yes"], CAT)
    assert c.requested_items[0].alternative_accepted
    assert c.matches and c.matches[0].feature_id == CAT.capabilities["online-payments"].alternative_feature_ids[0]


def test_too_many_custom_features_lets_the_user_choose():
    c = state(requested_items=[RequestedItem(item_id=f"i{n}", text=f"special tool {n}") for n in range(10)])   # limit 8 (D-400)
    grounding.ground_items(c, CAT)
    answered(c, "purpose", ["studio"])
    answered(c, "visitor_actions", ["contact-form"])
    q = ask(c)
    assert q.slot == "custom_limit" and q.max_selections == LIMITS.max_custom_features
    keep = [o.option_id for o in q.options][:5]
    slots.apply_option_answer(c, q, keep, CAT)
    assert len(grounding.custom_items(c)) == 5
    assert sum(1 for i in c.requested_items if i.resolved_to == "limit") == 5
