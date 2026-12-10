"""
Plan B phase 4 (D-465 to D-467): fewer and smaller model requests in the clarification. Plain code and a scripted
model; no paid calls.
"""
from agents import gateway
from agents.clarification import acceptance, nodes, profile, prompts
from agents.clarification import brief as briefs
from agent_fakes import ScriptedModel, say
from test_chat_tools import CAT, FIRST, box, call

SAVE = ("save_business", {"what": "bakery", "goal": "Take cake orders", "owner_words": "small bakery in Johar Town"})


def run(b, script):
    original, gateway._agent_once = gateway._agent_once, script
    try:
        return gateway.run_agent_turn("clarification_chat", "system", [gateway.AgentMessage(role="user", content=FIRST)],
                                      b.specs(), b.run, last_step_tools={"reply"}, ender_shares_step=True,
                                      on_step=b.new_step)
    finally:
        gateway._agent_once = original


def test_reply_in_the_same_step_costs_one_request():
    b = box()
    script = ScriptedModel(say("", SAVE, ("reply", {"kind": "wait", "message": "Cakes to order or ready each day?"})))
    turn = run(b, script)
    assert len(script.attempts) == 1 and turn.ender == "reply" and b.c.business_type == "bakery"


def test_reply_written_first_still_runs_after_the_saves():
    b = box()
    script = ScriptedModel(say("", ("reply", {"kind": "wait", "message": "Anything else?"}), SAVE))
    turn = run(b, script)
    assert len(script.attempts) == 1 and turn.ender == "reply" and b.c.business_type == "bakery"


def test_a_refusal_in_the_step_holds_the_reply_for_one_more_step():
    b = box()
    bad = ("add_part", {"kind": "library", "feature_id": "gallery", "owner_words": "never said"})
    script = ScriptedModel(say("", bad, ("reply", {"kind": "wait", "message": "Added your gallery."})),
                           say("", ("reply", {"kind": "wait", "message": "Should I add a gallery of your cakes?"})))
    turn = run(b, script)
    tool_answers = [m.content for m in turn.messages if m.role == "tool"]
    assert len(script.attempts) == 2 and tool_answers[1].startswith("Not saved: reply waits")
    assert b.outbox.message == "Should I add a gallery of your cakes?"


def test_the_fixed_prompt_does_not_change_during_a_chat_and_the_library_is_short():
    first = prompts.chat_system(CAT, profile.key_help())
    assert first == prompts.chat_system(CAT, profile.key_help())
    assert "THE DRAFT RIGHT NOW" not in first and "THEMES (id: name)" not in first
    assert len(prompts.library_lines(CAT)) < len(CAT.library_summary()) * 0.7
    assert all(len(line) < 160 for line in prompts.library_lines(CAT).splitlines())


def test_code_promise_check_finds_an_impossible_wish_not_told():
    b = box("I run a bakery. Customers should pay online by credit card.")
    found = nodes.code_promise_findings(b.c, CAT, b.request_text)
    assert found and "online-payments" in found[0]
    call(b, "flag", kind="not_included", text="card payments", reason="No payments", owner_words="pay online by credit card",
         capability_id="online-payments")
    assert nodes.code_promise_findings(b.c, CAT, b.request_text) == []


def test_ready_parts_get_tests_from_templates():
    b = box()
    call(b, "save_business", owner_words="small bakery in Johar Town", what="bakery", goal="Take cake orders")
    call(b, "add_part", kind="library", feature_id="order-request", owner_words="order cakes on the site")
    brief = briefs.draft_brief(b.c, CAT)
    tests, issues = acceptance.validate_tests(acceptance.template_tests(brief), brief)
    assert issues == []
    kinds = {(t.requirement_ref, t.kind) for t in tests}
    assert ("order-request", "happy_path") in kinds and ("order-request", "negative") in kinds
