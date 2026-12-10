"""
Forge-chatbot plan Day 3 (D-313): the tools of the chat agent. Each tool is tested for what it accepts and what it
refuses, with no model at all: the tools are plain code. Nothing here names a business as a rule; the businesses in the
messages are just owner text.
"""
import logging

import pytest

from agents.catalogue import load_catalogue
from agents.clarification import tools
from agents.clarification.tools import PUBLIC_TOOLS, Toolbox
from agents.gateway import ToolResult
from agents.state import ChatTurn, ClarificationState, Limits
from agents.clarification.slots import init_slots

CAT = load_catalogue()
FIRST = ("I run a small bakery in Johar Town. People should order cakes on the site and I deliver in DHA and Gulberg. "
         "I want a green and warm look, my colour is #1a7f5a. Customers must give their name and phone.")


def box(text: str = FIRST, limits: Limits | None = None, owner_replies: tuple[str, ...] = ()) -> Toolbox:
    c = ClarificationState(slots=init_slots())
    c.chat = [ChatTurn(who="owner", text=t) for t in owner_replies]
    return Toolbox(c, CAT, limits or Limits(), text)


def call(b: Toolbox, tool: str, **kwargs) -> ToolResult:
    return b.run(tool, dict(b._tools)[tool][1](**kwargs))


def refused(result: ToolResult) -> bool:
    return result.content.startswith("Not saved")


def test_every_tool_has_a_schema_and_a_description():
    specs = box().specs()
    assert [s.name for s in specs] == list(PUBLIC_TOOLS)     # the model sees seven tools (D-342)
    for s in specs:
        assert s.description and s.args.model_json_schema()["type"] == "object"


# ---------------------------------------------------------------- look-ups
def test_find_features_ranks_by_shared_words_and_says_what_each_does():
    out = call(box(), "find_features", need="customers book an appointment time").content
    assert out.splitlines()[0].startswith("- booking:")
    assert "No ready part" in call(box(), "find_features", need="zzzz qqqq").content


def test_feature_details_lists_data_choices_and_status_steps():
    out = call(box(), "feature_details", feature_id="order-request").content
    assert "Data choice orders." in out and "Status steps for table orders" in out
    assert "There is no feature" in call(box(), "feature_details", feature_id="nope").content


def test_check_limit_finds_cannot_halfway_and_can_do_entries():
    assert call(box(), "check_limit", need="accept online payments with a card").content.startswith("CANNOT: online-payments")
    assert "exact match" in call(box(), "check_limit", need="accept online payments with a card").content
    assert "HALFWAY" in call(box(), "check_limit", need="promise delivery within 45 minutes").content
    assert "CAN DO (owner-dashboard-status)" in call(box(), "check_limit", need="owner can change the order status").content
    assert "Nothing on the sheet" in call(box(), "check_limit", need="zzzz qqqq").content


def test_view_draft_says_what_is_missing():
    b = box()
    assert "not saved" in call(b, "view_draft").content
    call(b, "set_business", business_type="bakery", goal="Take cake orders", owner_words="small bakery in Johar Town")
    assert "bakery" in call(b, "view_draft").content


# ---------------------------------------------------------------- business, style, language
def test_set_business_needs_owner_words_and_fills_the_purpose_slot():
    b = box()
    assert refused(call(b, "set_business", business_type="bakery", goal="g", owner_words="we sell shoes"))
    assert b.c.business_type is None
    assert not refused(call(b, "set_business", business_type="bakery", goal="Take cake orders", owner_words="small bakery in Johar Town"))
    assert b.c.business_type == "bakery" and b.c.slots[0].status == "answered"


def test_set_style_checks_lists_and_the_colour_the_owner_wrote():
    b = box()
    out = call(b, "set_style", owner_words="green and warm look", personality="warm", hue_family="mauve", brand_colour="#1a7f5a")
    assert b.c.personality == "warm" and b.c.hue_family is None and b.c.brand_colour == "#1a7f5a"
    assert "hue_family must be one of" in out.content
    bad = call(b, "set_style", owner_words="green and warm look", brand_colour="#ff0000")
    assert "brand_colour must be a #rrggbb colour the owner wrote" in bad.content and b.c.brand_colour == "#1a7f5a"
    assert refused(call(box(), "set_style", owner_words="make it neon", personality="bold"))


def test_set_language():
    b = box()
    assert not refused(call(b, "set_language", code="ur-Latn")) and b.c.romanized and b.c.detected_language == "ur-Latn"
    assert refused(call(b, "set_language", code="Urdu please"))


# ---------------------------------------------------------------- features
def test_add_feature_saves_a_real_feature_and_answers_the_visitor_action_slot():
    b = box()
    out = call(b, "add_feature", feature_id="order-request", owner_words="People should order cakes on the site", reason="cake orders")
    assert not refused(out)
    assert [m.feature_id for m in b.c.matches] == ["order-request"]
    assert b.c.matches[0].source == "user_stated"
    assert next(s for s in b.c.slots if s.name == "visitor_actions").status == "answered"
    assert "already on the site" in call(b, "add_feature", feature_id="order-request", owner_words="order cakes", reason="x").content


def test_add_feature_refuses_unknown_ids_invented_words_and_layout_parts():
    b = box()
    assert "not a feature id" in call(b, "add_feature", feature_id="made-up", owner_words="order cakes", reason="x").content
    assert refused(call(b, "add_feature", feature_id="gallery", owner_words="show a photo wall of my cakes", reason="x"))
    assert "added to every site" in call(b, "add_feature", feature_id="navigation", owner_words="order cakes", reason="x").content
    assert not b.c.matches


def test_add_feature_refuses_a_cannot_entry_unless_the_feature_is_its_own_alternative():
    b = box("I want customers to pay online by card and also see a gallery")
    bad = call(b, "add_feature", feature_id="gallery", owner_words="pay online by card", reason="x")
    assert refused(bad) and "online-payments is on the cannot list" in bad.content
    cap = CAT.capabilities["online-payments"]
    alternative = cap.alternative_feature_ids[0]
    assert not refused(call(b, "add_feature", feature_id=alternative, owner_words="pay online by card", reason="closest"))


def test_a_later_owner_message_counts_as_owner_words():
    b = box(owner_replies=("Please add a photo gallery of my cakes",))
    out = call(b, "add_feature", feature_id="gallery", owner_words="add a photo gallery", reason="photos")
    assert not refused(out) and b.c.matches[0].source == "user_confirmed"


def test_remove_feature_takes_it_off_and_reopens_the_visitor_slot():
    b = box()
    call(b, "add_feature", feature_id="order-request", owner_words="order cakes on the site", reason="x")
    assert refused(call(b, "remove_feature", feature_id="order-request", owner_words="I do not want that"))
    b.c.chat.append(ChatTurn(who="owner", text="Actually leave out the ordering"))
    assert not refused(call(b, "remove_feature", feature_id="order-request", owner_words="leave out the ordering"))
    assert not b.c.matches and "order-request" in b.c.removed_feature_ids
    assert next(s for s in b.c.slots if s.name == "visitor_actions").status == "missing"
    assert refused(call(b, "remove_feature", feature_id="gallery", owner_words="leave out the ordering"))


def test_adapt_feature_records_one_change_and_respects_the_limit():
    b = box(limits=Limits(max_variant_sections=1))
    call(b, "add_feature", feature_id="order-request", owner_words="order cakes on the site", reason="x")
    call(b, "add_feature", feature_id="gallery", owner_words="order cakes", reason="x")
    assert refused(call(b, "adapt_feature", feature_id="faq", change="x", owner_words="order cakes"))
    assert not refused(call(b, "adapt_feature", feature_id="order-request", change="Ask for the cake message", owner_words="order cakes"))
    item = next(i for i in b.c.requested_items if i.resolved_to == "order-request")
    assert item.fit.build == "adapt" and item.fit.adapt_change == "Ask for the cake message"
    assert "only 1 features" in call(b, "adapt_feature", feature_id="gallery", change="Round photos", owner_words="order cakes").content
    assert refused(call(b, "adapt_feature", feature_id="order-request", change="take card payments", owner_words="order cakes"))


def test_add_custom_part_checks_the_sheet_and_the_count():
    b = box("I want a cake price calculator where customers choose size and layers", limits=Limits(max_custom_features=1))
    ok = call(b, "add_custom_part", name="Cake price calculator", what_it_does="Shows a price from the size and layers chosen.",
              cannot_promise=["It cannot take payment"], owner_words="cake price calculator")
    assert not refused(ok)
    item = b.c.requested_items[0]
    assert item.resolution == "custom" and item.fit.agreed_name == "Cake price calculator" and "custom_item" in b.c.risk_flags
    assert "can have 1 custom parts" in call(b, "add_custom_part", name="Other", what_it_does="Another thing.",
                                              owner_words="price calculator").content


def test_add_custom_part_refuses_what_the_sheet_says_forces_no():
    b = box("I want a member login area with a private page")
    out = call(b, "add_custom_part", name="Member area", what_it_does="A login for members to see a private page.", owner_words="member login area")
    assert refused(out) and "cannot list" in out.content and not b.c.requested_items
    assert refused(call(box("I want a checkout that takes payments"), "add_custom_part", name="Checkout",
                        what_it_does="Customers pay by card here.", owner_words="checkout that takes payments"))


# ---------------------------------------------------------------- facts, details, areas, data
def test_record_fact_uses_the_profile_checks():
    b = box()
    assert refused(call(b, "record_fact", key="colour_of_door", value="red", owner_words="small bakery"))
    assert refused(call(b, "record_fact", key="location", value="Model Town", owner_words="small bakery"))   # not in the words
    out = call(b, "record_fact", key="location", value="Johar Town", owner_words="bakery in Johar Town")
    assert "location = Johar Town" in out.content and any(f.key == "location" for f in b.c.profile)


def test_record_fact_order_timing_is_an_enum():
    b = box("Orders go out as soon as they come in, no pre-orders")
    assert refused(call(b, "record_fact", key="order_timing", value="tomorrow", owner_words="as soon as they come in"))
    assert not refused(call(b, "record_fact", key="order_timing", value="asap", owner_words="as soon as they come in"))
    assert any(f.key == "order_timing" and f.value == "asap" for f in b.c.profile)


def test_a_fact_the_owner_implies_adds_its_feature():
    b = box("We have a bakery and we deliver or you can pick up")
    call(b, "record_fact", key="fulfilment", value="both", owner_words="deliver or you can pick up")
    assert any(m.feature_id == "order-request" for m in b.c.matches)


def test_visitor_details_and_areas_need_owner_words():
    b = box()
    assert refused(call(b, "set_visitor_details", details=["address"], owner_words="your blood group"))
    assert not refused(call(b, "set_visitor_details", details=["name", "phone"], owner_words="give their name and phone"))
    assert b.c.visitor_details == ["name", "phone"]
    assert not refused(call(b, "set_service_areas", areas=["DHA", "Gulberg"], owner_words="deliver in DHA and Gulberg"))
    assert b.c.service_areas == ["DHA", "Gulberg"]
    assert refused(call(b, "set_service_areas", areas=["Mars"], owner_words="deliver on Mars"))


def test_no_visitor_actions_is_refused_when_one_is_on_the_site():
    b = box("Just show my bakery and its menu, nothing to order")
    call(b, "add_feature", feature_id="order-request", owner_words="its menu", reason="x")
    assert "Remove it first" in call(b, "no_visitor_actions", owner_words="nothing to order").content
    call(b, "remove_feature", feature_id="order-request", owner_words="nothing to order")
    assert not refused(call(b, "no_visitor_actions", owner_words="nothing to order"))
    assert next(s for s in b.c.slots if s.name == "visitor_actions").values == ["none"]


def test_set_data_choice_checks_the_recipe_switch_and_option():
    b = box()
    recipe = tools.data_patterns.load()["orders"]
    switch = next(s for s in recipe["switches"] if s.get("ask"))
    value = switch["options"][0]["value"]
    key = f"orders.{switch['id']}"
    assert refused(call(b, "set_data_choice", recipe_switch="orders.nonsense", value=value, owner_words="order cakes"))
    assert "is not an option" in call(b, "set_data_choice", recipe_switch=key, value="zzz", owner_words="order cakes").content
    assert refused(call(b, "set_data_choice", recipe_switch=key, value=value, owner_words="never said this"))
    assert not refused(call(b, "set_data_choice", recipe_switch=key, value=value, owner_words="order cakes"))
    assert b.c.data_choices[key] == value
    other = box()
    assert not refused(call(other, "set_data_choice", recipe_switch=key, value=value, forge_decides=True))
    assert other.c.assumptions and other.c.data_choices[key] == value


# ---------------------------------------------------------------- status steps
def test_status_steps_use_the_owners_names_and_keep_cancelled():
    b = box("When an order comes in it is New, then Baking, then Out for delivery, then Delivered")
    out = call(b, "set_status_steps", table="orders", steps=["New", "Baking", "Out for delivery", "Delivered"],
               owner_words="then Baking, then Out for delivery, then Delivered")
    assert not refused(out) and b.c.status_steps["orders"] == ["New", "Baking", "Out for delivery", "Delivered", "Cancelled"]


def test_status_steps_refuse_invented_names_unless_proposed_and_accepted():
    b = box("When an order comes in I confirm it, then it goes out")
    words = "I confirm it, then it goes out"
    out = call(b, "set_status_steps", table="orders", steps=["New", "Packed", "Dispatched"], owner_words=words)
    assert refused(out) and "Packed, Dispatched" in out.content and not b.c.status_steps
    assert not refused(call(b, "set_status_steps", table="orders", steps=["New", "Packed", "Dispatched"], owner_words=words, proposed=True))
    assert b.c.assumptions and b.c.status_steps["orders"][0] == "New"


def test_status_steps_check_table_start_and_size():
    b = box()
    assert "has no status steps" in call(b, "set_status_steps", table="menu_items", steps=["New", "x"], owner_words="order cakes").content
    assert "first step" in call(b, "set_status_steps", table="orders", steps=["Baking", "New"], owner_words="order cakes", proposed=True).content
    assert "2 to 8" in call(b, "set_status_steps", table="orders", steps=["New"], owner_words="order cakes").content
    assert "2 to 8" in call(b, "set_status_steps", table="orders", steps=["New"] + [f"S{i}" for i in range(9)],
                            owner_words="order cakes", proposed=True).content


# ---------------------------------------------------------------- not included, assumptions
def test_note_not_included_saves_one_unsupported_item_and_adds_the_offer_when_taken():
    b = box("I want online card payments for the cake orders")
    assert "not on the cannot list" in call(b, "note_not_included", capability_id="nope", asked="x", owner_words="card payments").content
    assert refused(call(b, "note_not_included", capability_id="online-payments", asked="payments", owner_words="bitcoin"))
    out = call(b, "note_not_included", capability_id="online-payments", asked="online card payments", owner_words="online card payments", offer_taken=True)
    assert not refused(out)
    item = b.c.requested_items[0]
    assert item.resolution == "unsupported" and item.resolved_to == "online-payments" and item.alternative_accepted
    assert b.c.matches and "Already saved" in call(b, "note_not_included", capability_id="online-payments", asked="online card payments",
                                                  owner_words="online card payments").content


def test_the_summary_shows_the_reason_and_offer_the_agent_gave_not_the_nearest_entrys_wording():
    from agents.clarification import brief as briefs
    b = box("Our pharmacy site, and online card payment at checkout for the medicines")
    out = call(b, "note_not_included", capability_id="online-payments", asked="Card payment at checkout",
               owner_words="online card payment at checkout", reason="The site cannot take card payments.",
               alternative="Customers send an order and pay on delivery.")
    assert not refused(out)
    unsupported = briefs.draft_brief(b.c, CAT).unsupported[0]
    assert unsupported.reason == "The site cannot take card payments."
    assert unsupported.alternative_text == "Customers send an order and pay on delivery."
    brief = briefs.draft_brief(b.c, CAT)
    line = next(h for h in briefs.heard_lines(b.c, CAT, brief) if h.asked == "Card payment at checkout")
    assert line.status == "Not possible" and line.detail == ("The site cannot take card payments. Instead: Customers send an order and pay on "
                                                        "delivery. The rest of your site is built as planned.")   # D-461


def test_code_decides_what_is_refused_not_the_model():
    """D-471 (acceptance run U01, U03, U04): a not-included line needs the owner's own words to ask for something on
    the cannot list, and not as something they turn down."""
    from agents.clarification import brief as briefs
    b = box("A restaurant website. We are open 5 pm to 2 am.")
    out = call(b, "note_not_included", capability_id="online-payments", asked="Online payments",
               owner_words="A restaurant website")                     # the owner never asked for payments
    assert refused(out) and "nothing on the cannot list" in out.content and not b.c.requested_items
    b = box("A page for our music event with three ticket types and limited seats for each. No online payment, people pay at the door.")
    out = call(b, "note_not_included", asked="Ticket types with limited seats", owner_words="three ticket types and limited seats for each")
    assert refused(out) and "add_part(kind=custom)" in out.content     # built as a custom part instead
    out = call(b, "note_not_included", capability_id="online-payments", asked="Online payment",
               owner_words="No online payment, people pay at the door")
    assert refused(out) and "do not want it" in out.content and not b.c.requested_items
    b = box("A cleaning business. No phone number, only email. And online card payment at checkout please.")
    out = call(b, "note_not_included", capability_id="online-payments", asked="Card payment",
               owner_words="No phone number, only email. And online card payment at checkout please")
    assert not refused(out)                                              # the "no" belongs to the phone number
    # without its own words the entry's wording is still used
    b2 = box("I want online card payments for the cake orders")
    call(b2, "note_not_included", capability_id="online-payments", asked="card payments", owner_words="online card payments")
    assert briefs.draft_brief(b2.c, CAT).unsupported[0].reason == CAT.capabilities["online-payments"].reason


def test_a_feature_that_is_on_the_site_only_by_default_is_saved_when_the_owner_asks_for_it():
    b = box("We are a small charity. We want to show our team and our projects and people can message us.")
    call(b, "set_business", business_type="charity", goal="Show our work", owner_words="small charity")
    for fid, words in (("team", "show our team"), ("portfolio", "our projects")):
        call(b, "add_feature", feature_id=fid, owner_words=words, reason=fid)
    by_default = {f for f, src in tools.grounding.site_feature_ids(b.c, CAT) if src == "baseline_default"}
    pick = next((f for f in ("contact-form", "whatsapp-chat") if f in by_default), None)
    if pick is None:                                       # the catalogue's defaults changed: nothing to prove here
        pytest.skip("no visitor-action feature is a baseline default for this draft")
    out = call(b, "add_feature", feature_id=pick, owner_words="people can message us", reason="visitors message")
    assert out.content.startswith("Saved") and any(m.feature_id == pick for m in b.c.matches)
    assert tools.slots.get_slot(b.c, "visitor_actions").status == "answered"
    assert "already on the site" in call(b, "add_feature", feature_id=pick, owner_words="people can message us", reason="again").content


def test_note_assumption_is_capped():
    b = box()
    for n in range(tools.MAX_ASSUMPTIONS):
        assert not refused(call(b, "note_assumption", text=f"a{n}", reason="r"))
    assert refused(call(b, "note_assumption", text="more", reason="r"))
    assert refused(call(b, "note_assumption", text="<b>x</b>", reason="r"))


# ---------------------------------------------------------------- conversation
def test_ask_owner_ends_the_turn_and_fills_the_outbox():
    b = box()
    out = call(b, "ask_owner", message="Do you want cakes made to order or ready each day?", quick_replies=["To order", "Ready each day", "A mix", "x", "extra", "more"])
    assert out.ends_turn and b.outbox.message.startswith("Do you want") and len(b.outbox.quick_replies) == 4


def test_ask_owner_refuses_a_repeat_a_long_message_and_tags():
    b = box()
    b.c.chat = [ChatTurn(who="forge", text="What do you sell?")]
    assert "same message" in call(b, "ask_owner", message="what do you  sell?").content
    assert "over 120 words" in call(b, "ask_owner", message=" ".join(["word"] * 121)).content
    assert refused(call(b, "ask_owner", message="<script>x</script>"))
    assert b.outbox is None


def test_show_summary_needs_purpose_then_opens():
    b = box()
    out = call(b, "show_summary")
    assert refused(out) and "what the site is for" in out.content and b.brief is None
    call(b, "set_business", business_type="bakery", goal="Take cake orders", owner_words="small bakery in Johar Town")
    call(b, "add_feature", feature_id="order-request", owner_words="order cakes on the site", reason="x")
    out = call(b, "show_summary")
    assert out.ends_turn and b.brief is not None and "order-request" in [f.id for f in b.brief.features]


def test_show_summary_returns_the_promise_check_findings_to_the_agent():
    b = box()
    b.promise_check = lambda c, brief: ["you said yes to a rewards card that is not saved"]
    call(b, "set_business", business_type="bakery", goal="g", owner_words="small bakery in Johar Town")
    call(b, "add_feature", feature_id="order-request", owner_words="order cakes on the site", reason="x")
    out = call(b, "show_summary")
    assert refused(out) and "rewards card" in out.content and b.brief is None


def test_show_summary_carries_the_status_steps_into_the_brief():
    b = box("Bakery. When an order comes in it is New, then Baking, then Delivered. People order cakes.")
    call(b, "set_business", business_type="bakery", goal="g", owner_words="Bakery")
    call(b, "add_feature", feature_id="order-request", owner_words="People order cakes", reason="x")
    call(b, "set_status_steps", table="orders", steps=["New", "Baking", "Delivered"], owner_words="New, then Baking, then Delivered")
    call(b, "show_summary")
    assert b.brief.status_steps["orders"][:3] == ["New", "Baking", "Delivered"]


def test_end_not_a_website_only_when_nothing_about_a_site_is_known():
    b = box("What is the capital of France?")
    assert refused(call(b, "end_not_a_website", kind="greeting", message="Hello"))
    out = call(b, "end_not_a_website", kind="off_topic", message="That is outside what FORGE does: it builds websites for businesses.")
    assert out.ends_turn and b.c.reply.kind == "off_topic" and b.c.status == "replied"
    known = box()
    call(known, "set_business", business_type="bakery", goal="g", owner_words="small bakery")
    assert "website chat" in call(known, "end_not_a_website", kind="off_topic", message="x").content and known.c.reply is None


# ---------------------------------------------------------------- logging and the gateway
def test_every_call_is_logged_with_its_outcome(caplog):
    b = box()
    with caplog.at_level(logging.WARNING, logger="forge.tool"):
        call(b, "set_language", code="en")
        call(b, "set_language", code="not a code")
    lines = [r.getMessage() for r in caplog.records if r.name == "forge.tool"]
    assert lines[0].startswith("tool set_language [saved]") and lines[1].startswith("tool set_language [refused]")


def test_the_toolbox_runs_inside_the_agent_loop():
    from agents import gateway
    from agent_fakes import ScriptedModel, say
    b = box()
    script = ScriptedModel(
        say("", ("save_business", {"what": "bakery", "goal": "Take cake orders", "owner_words": "small bakery in Johar Town"}),
         ("add_part", {"kind": "library", "feature_id": "gallery", "owner_words": "never said", "reason": "x"})),
        say("", ("reply", {"kind": "wait", "message": "Cakes to order or ready each day?", "buttons": ["To order", "Ready each day"]})))
    original = gateway._agent_once
    gateway._agent_once = script
    try:
        turn = gateway.run_agent_turn("clarification_chat", "system", [gateway.AgentMessage(role="user", content=FIRST)],
                                      b.specs(), b.run)
    finally:
        gateway._agent_once = original
    assert turn.stopped_by == "tool" and turn.ender == "reply" and b.outbox.quick_replies == ["To order", "Ready each day"]
    assert b.c.business_type == "bakery" and not b.c.matches
    refusal = [m for m in turn.messages if m.role == "tool"][1].content
    assert refusal.startswith("Not saved")


def test_feature_details_tells_both_default_step_sets_of_orders():
    out = call(box(), "feature_details", feature_id="order-request").content
    assert "Out for delivery" in out and "Ready for pickup" in out and "builds exactly the steps saved" in out


# ---- visitor calls (D-326): the chat composes a recipe from the owner's words, code checks it every time ----

CALL_TEXT = FIRST + " Customers should have a page to track their order with the code and their phone."


def with_orders() -> Toolbox:
    b = box(CALL_TEXT)
    assert not refused(call(b, "add_feature", feature_id="order-request", owner_words="People should order cakes on the site", reason="cake orders"))
    return b


def track(**over):
    args = dict(title="Track your order", table="orders", op="find",
                inputs=[{"name": "code", "match": "code"}, {"name": "phone", "match": "phone"}],
                returns=["status", "created_at"], owner_words="a page to track their order with the code and their phone")
    args.update(over)
    return args


def test_add_visitor_call_saves_a_tracking_page_and_shows_it_in_the_draft():
    b = with_orders()
    out = call(b, "add_visitor_call", **track())
    assert not refused(out), out.content
    assert [v.title for v in b.c.visitor_calls] == ["Track your order"]
    assert b.c.visitor_calls[0].recipe["op"] == "find" and "phone" in b.c.visitor_calls[0].plain.lower()
    assert "Track your order" in call(b, "view_draft").content


def test_add_visitor_call_saves_a_cancel_and_a_list_by_email():
    b = with_orders()
    out = call(b, "add_visitor_call", **track(title="Cancel your order", op="set", returns=["status"], set_field="status", set_to="Cancelled",
                                              owner_words="a page to track their order with the code and their phone"))
    assert not refused(out), out.content
    out = call(b, "add_visitor_call", **track(title="My orders", op="list", inputs=[{"name": "phone", "match": "phone"}]))
    assert not refused(out), out.content
    assert len(b.c.visitor_calls) == 2


@pytest.mark.parametrize("over", [
    dict(op="list", inputs=[{"name": "code", "match": "code"}]),                                   # browse: no phone or email typed
    dict(returns=["status", "phone"]),                                                              # a personal column back
    dict(returns=["status", "address"]),                                                            # personal
    dict(table="not_a_table"),                                                                      # unknown record type
    dict(op="set", returns=["status"], set_field="status", set_to="Teleported"),                    # not one of its options
    dict(op="find", inputs=[{"name": "phone", "match": "phone"}]),                                  # find needs two inputs
    dict(owner_words="zebra quantum pineapple"),                                                    # not the owner's words
])
def test_add_visitor_call_refuses_unsafe_or_invented_calls(over):
    b = with_orders()
    assert refused(call(b, "add_visitor_call", **track(**over)))
    assert b.c.visitor_calls == []


def test_add_visitor_call_refuses_a_second_one_with_the_same_title_and_remove_works():
    b = with_orders()
    assert not refused(call(b, "add_visitor_call", **track()))
    assert refused(call(b, "add_visitor_call", **track()))
    assert refused(call(b, "remove_visitor_call", title="Nothing here", owner_words="track their order"))
    assert not refused(call(b, "remove_visitor_call", title="Track your order", owner_words="a page to track their order"))
    assert b.c.visitor_calls == []


def test_the_chat_prompt_asks_for_no_tools_on_an_empty_message_and_for_batched_tools():
    from agents.clarification import prompts, profile
    text = prompts.chat_system(CAT, profile.key_help())
    assert "call no tool except reply(kind=wait)" in text and "together in one step" in text
    assert "put reply in that same step" in text and "do not call look_up(kind=draft) at the" in text
    assert "THE DRAFT RIGHT NOW" not in text and "THE DRAFT RIGHT NOW" in prompts.chat_context("draft")   # D-467


@pytest.mark.parametrize("timing,form_has_date,required", [("asap", False, None), ("later", True, True), ("both", True, False)])
def test_order_timing_decides_whether_the_order_form_asks_for_a_date(timing, form_has_date, required):
    from agents.clarification import brief as bf, profile
    from agents.planning import data_patterns
    b = with_orders()
    b.c.profile = [profile.BusinessFact(key="order_timing", value=timing, owner_words="orders go right away", sure=True, source="said")]
    locked, _ = profile.locked_choices(b.c)
    entities, _ = data_patterns.expand([{"pattern": "orders", "switches": {}}], locked)
    orders = next(e for e in entities if e.name == "orders")
    field = next((f for f in orders.fields if f.name == "needed_at"), None)
    assert (field is not None) is form_has_date
    if field:
        assert field.required is required
    line = bf._timing_line(b.c.profile[0], "Your choice", locked)
    assert line.status == "Your choice"


def test_a_data_choice_used_only_under_another_choice_says_so_and_is_hidden_when_it_does_not_apply():
    from agents.catalogue import load_catalogue
    from agents.clarification.tools import FeatureDetails, Toolbox
    from agents.state import ClarificationState, Limits
    c = ClarificationState(business_type="restaurant")
    tb = Toolbox(c, load_catalogue(), Limits(), "x")
    line = lambda: next(l for l in tb.feature_details(FeatureDetails(feature_id="order-request")).content.splitlines() if ".prep_hours" in l)
    assert "Only used when pickup_time = yes." in line() and "NOT apply" not in line()
    c.data_choices["orders.pickup_time"] = "no"                       # right away: no notice is ever asked (D-338)
    assert "does NOT apply" in line()
    c.data_choices["orders.pickup_time"] = "yes"
    assert "applies now" in line()


def test_adding_the_same_custom_part_again_updates_it():
    """Acceptance run U04 (D-474): the same custom part saved twice became two parts on the site."""
    from agents.clarification import grounding
    b = box("A page for our music event with three ticket types and limited seats for each.")
    first = call(b, "add_custom_part", name="Ticket request", what_it_does="Visitors request tickets by type.",
                 owner_words="three ticket types and limited seats for each")
    again = call(b, "add_custom_part", name="ticket request", what_it_does="Visitors request tickets; seats are limited per type.",
                 owner_words="three ticket types and limited seats for each")
    assert not refused(first) and "updated" in again.content
    parts = grounding.custom_items(b.c)
    assert len(parts) == 1 and parts[0].fit.agreed_description.endswith("limited per type.")
