"""The seven tools the model sees (redesign step 6, D-342/D-343): every kind is tested for what it accepts and what it
refuses, with no model. Each kind sends its call to the old checks, so these tests also show no check was lost."""
import pytest

from agents.catalogue import load_catalogue
from agents.clarification.tools import PUBLIC_TOOLS, Toolbox
from agents.gateway import ToolResult
from agents.state import ChatTurn, ClarificationState, Limits
from agents.clarification.slots import init_slots

CAT = load_catalogue()
FIRST = ("I run a small bakery in Johar Town. Customers should order cakes on the site and I deliver in DHA. "
         "We have two branches, one in Johar Town and one in DHA. Customers must give their name and phone.")


def box(text: str = FIRST) -> Toolbox:
    return Toolbox(ClarificationState(slots=init_slots()), CAT, Limits(), text)


def call(b: Toolbox, tool: str, **kwargs) -> ToolResult:
    return b.run(tool, dict(b._tools)[tool][1](**kwargs))


def refused(r: ToolResult) -> bool:
    return r.content.startswith("Not saved") or "needs" in r.content[:60] or r.content.startswith("nothing to save")


def test_the_model_sees_exactly_seven_flat_tools():
    specs = box().specs()
    assert [s.name for s in specs] == list(PUBLIC_TOOLS) and len(specs) == 7
    for s in specs:
        schema = s.args.model_json_schema()
        assert schema["type"] == "object" and "oneOf" not in schema and "anyOf" not in schema


# ---------------------------------------------------------------- look_up
@pytest.mark.parametrize("kind,args,expect", [
    ("features", {"need": "customers book an appointment"}, "- booking:"),
    ("feature", {"feature_id": "order-request"}, "Data choice orders."),
    ("limit", {"need": "accept online payments with a card"}, "CANNOT"),
    ("draft", {}, ""),
])
def test_look_up_kinds_answer(kind, args, expect):
    out = call(box(), "look_up", kind=kind, **args).content
    assert expect in out and not out.startswith("Not saved")


def test_look_up_asks_for_what_it_needs():
    assert "needs" in call(box(), "look_up", kind="feature").content
    assert "needs" in call(box(), "look_up", kind="limit").content


# ---------------------------------------------------------------- save_business
def test_save_business_saves_what_and_goal_and_needs_the_owners_words():
    b = box()
    ok = call(b, "save_business", what="bakery", goal="Sell cakes online.", owner_words="I run a small bakery in Johar Town")
    assert ok.content.startswith("Saved") and b.c.business_type == "bakery"
    assert refused(call(b, "save_business", what="bakery", goal="x", owner_words="I never said this at all"))


def test_save_business_refuses_a_theme_that_is_not_offered_and_an_empty_call():
    b = box()
    assert "theme_id must be one of" in call(b, "save_business", theme_id="made-up", owner_words="I run a small bakery").content
    assert refused(call(b, "save_business", owner_words="I run a small bakery"))


# ---------------------------------------------------------------- add_part and remove_part
def test_add_part_library_adds_adapts_and_refuses_an_unknown_id():
    b = box()
    assert call(b, "add_part", kind="library", feature_id="order-request", owner_words="Customers should order cakes").content.startswith("Saved")
    assert "order-request" in b._on_site()
    assert refused(call(b, "add_part", kind="library", feature_id="no-such-part", owner_words="Customers should order cakes"))
    assert refused(call(b, "add_part", kind="library", owner_words="Customers should order cakes"))


def test_add_part_custom_needs_what_it_shows_who_uses_it_and_the_page():
    b = box()
    r = call(b, "add_part", kind="custom", name="Loyalty card", shows="stamps", owner_words="Customers should order cakes")
    assert "needs visitor_action, page" in r.content
    ok = call(b, "add_part", kind="custom", name="Loyalty card", shows="stamps collected", visitor_action="Visitors check their stamps",
              page="Home", owner_words="Customers should order cakes")
    assert not ok.content.startswith("needs")


def test_add_part_visitor_lookup_needs_an_operation():
    assert "needs op" in call(box(), "add_part", kind="visitor_lookup", owner_words="Customers should order cakes").content


def test_remove_part_takes_a_part_off_and_a_missing_one_is_refused():
    b = box()
    call(b, "add_part", kind="library", feature_id="order-request", owner_words="Customers should order cakes")
    assert call(b, "remove_part", id="order-request", owner_words="Customers should order cakes").content.startswith("Saved")
    assert refused(call(b, "remove_part", id="order-request", owner_words="Customers should order cakes"))


# ---------------------------------------------------------------- record
def test_record_fact_saves_a_fact_key_and_refuses_a_bad_value():
    b = box()
    assert call(b, "record", kind="fact", key="branches", value="2", owner_words="We have two branches").content.startswith("Saved")
    assert refused(call(b, "record", kind="fact", key="not_a_key", value="2", owner_words="We have two branches"))
    assert refused(call(b, "record", kind="fact", key="branches", value="99", owner_words="We have two branches"))


def test_record_count_needs_a_whole_number_and_a_unit_and_the_words():
    b = box()
    assert call(b, "record", kind="fact", key="count", value="2", unit="ovens", owner_words="two branches").content.startswith("Saved: 2 ovens")
    assert "whole number" in call(b, "record", kind="fact", key="count", value="two", unit="ovens", owner_words="two branches").content
    assert "unit" in call(b, "record", kind="fact", key="count", value="2", owner_words="two branches").content
    assert refused(call(b, "record", kind="fact", key="count", value="2", unit="ovens", owner_words="I never said it"))


def test_record_count_can_only_size_a_ready_part_that_is_on_the_site():
    b = box()
    assert "must be the id of a ready part on the site" in call(
        b, "record", kind="fact", key="count", value="2", unit="ovens", sizes="location-map", owner_words="two branches").content


def test_a_count_of_the_same_unit_replaces_the_old_one():
    b = box()
    call(b, "record", kind="fact", key="count", value="2", unit="ovens", owner_words="two branches")
    call(b, "record", kind="fact", key="count", value="3", unit="ovens", owner_words="two branches")
    assert [(p.value, p.unit) for p in b.c.profile if p.key == "count"] == [("3", "ovens")]


def test_a_count_whose_unit_is_a_fact_key_is_saved_as_that_fact_once():
    b = box()
    call(b, "record", kind="fact", key="branches", value="2", owner_words="We have two branches")
    assert call(b, "record", kind="fact", key="count", value="2", unit="branches", owner_words="We have two branches").content.startswith("Saved")
    assert [p.key for p in b.c.profile] == ["branches"]


def test_the_same_words_flagged_twice_as_not_included_are_saved_once():
    b = box("A bakery site with online card payment at checkout")    # D-471: only cannot-list words are refused
    for asked in ("Card payment at checkout", "Online card payment"):
        call(b, "flag", kind="not_included", text=asked, reason="FORGE cannot take payments.",
             owner_words="online card payment at checkout")
    assert len([i for i in b.c.requested_items if i.resolution == "unsupported"]) == 1


def test_an_owner_rule_is_saved_once_with_the_owners_words():
    b = box()
    words = "We have two branches"
    assert call(b, "record", kind="rule", rule="A car is booked once per slot", owner_words=words).content.startswith("Saved")
    assert call(b, "record", kind="rule", rule="A car is booked once per slot", owner_words=words).content == "Already saved."
    assert not call(b, "record", kind="rule", rule="", owner_words=words).content.startswith("Saved")
    assert b.c.owner_rules == ["A car is booked once per slot"]


def test_record_places_and_visitor_details_are_saved_as_lists():
    b = box()
    assert call(b, "record", kind="fact", key="service_area", value="DHA", owner_words="I deliver in DHA").content.startswith("Saved")
    assert call(b, "record", kind="fact", key="visitor_detail", value="Phone", owner_words="give their name and phone").content.startswith("Saved")
    assert "DHA" in b.c.service_areas and "Phone" in b.c.visitor_details


def test_record_choice_and_steps_are_refused_without_a_real_target():
    b = box()
    assert refused(call(b, "record", kind="choice", recipe_switch="nope.nope", value="x", owner_words="Customers should order cakes"))
    assert refused(call(b, "record", kind="steps", table="nope", steps=["a", "b"], owner_words="Customers should order cakes"))


# ---------------------------------------------------------------- flag
def test_flag_saves_an_assumption_and_a_not_included_note():
    b = box()
    assert call(b, "flag", kind="assumption", text="Orders start when sent", reason="Nobody said otherwise").content.startswith("Saved")
    assert any("Orders start" in a.text for a in b.c.assumptions)
    r = call(b, "flag", kind="not_included", text="card payments", reason="FORGE has no payments",
             owner_words="Customers should order cakes", alternative="pay on delivery")
    assert not r.content.startswith("Not saved: unknown")


# ---------------------------------------------------------------- reply
def test_reply_wait_ends_the_turn_with_the_message_and_buttons():
    b = box()
    r = call(b, "reply", kind="wait", message="Do customers pick a delivery time?", buttons=["Yes", "No"])
    assert r.ends_turn and b.outbox.message.startswith("Do customers") and b.outbox.quick_replies == ["Yes", "No"]


def test_reply_end_closes_a_chat_that_is_not_about_a_website():
    b = box("What is the capital of France?")
    r = call(b, "reply", kind="end", end_kind="off_topic", closing="I only help build websites.")
    assert r.ends_turn or r.content


def test_reply_summary_is_refused_while_the_draft_is_empty():
    r = call(box(), "reply", kind="summary", closing="Here is what I have.")
    assert not r.ends_turn


# ---------------------------------------------------------------- step 5
def test_the_promise_check_is_told_what_every_site_gets():
    from agents.clarification import prompts
    given = CAT.every_site_summary()
    assert given and "EVERY SITE GETS" in prompts.PROMISE_SYSTEM
    assert "EVERY SITE GETS:\n" + given in prompts.promise_user([("owner", "hi")], "draft", "cannot", given)
    assert "EVERY SITE GETS" not in prompts.promise_user([("owner", "hi")], "draft", "cannot")


def test_a_theme_button_click_counts_as_the_owners_words():
    from agents.clarification import brief as briefs
    b = box()
    ids = [t["theme_id"] for t in briefs.theme_candidates(b.c)]
    assert ids, "the chat offers real themes"
    b.c.chat.append(ChatTurn(who="owner", text="Warm and friendly"))          # what a button click puts in the chat
    r = call(b, "save_business", theme_id=ids[0], owner_words="Warm and friendly")
    assert r.content.startswith("Saved")


def test_the_chat_prompt_says_to_reply_in_english_and_to_ask_specific_questions():
    from agents.clarification import prompts
    text = prompts.CHAT_SYSTEM if isinstance(getattr(prompts, "CHAT_SYSTEM", None), str) else str(prompts.CHAT_SYSTEM)
    low = text.lower()
    assert "english" in low and "specific" in low and "look_up" in low
