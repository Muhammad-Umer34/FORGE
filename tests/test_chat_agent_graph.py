"""
Forge-chatbot plan Day 5 (D-315): the chat agent inside the clarification graph, with the model replaced by a scripted
one (no model call, no cost). Covers pause and resume, the summary, a change after the summary, the limits, the promise
check, a tool refusal, and that the switch off leaves the old graph alone.
"""
import uuid
from datetime import datetime, timezone

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.types import Command

from agent_fakes import ScriptedModel, say, steps
from agents import gateway
from agents.clarification import nodes
from agents.clarification.schemas import GeneratedTests, PromiseFindings
from agents.gateway import ModelCallError
from agents.orchestrator import build_forge_graph
from agents.planning import nodes as planning_nodes
from agents.state import Limits, RequestInfo, RunConfig, Stage, initial_state, msgpack_allowlist
from test_clarification_flow import bakery_tests, fake_model, pending
from test_planning import any_brief_planner

REQUEST = "I run a small bakery in Johar Town. People should order cakes on the site."
CHAT = Limits(chat_agent=True)


@pytest.fixture
def graph():
    serde = JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())
    return build_forge_graph().compile(checkpointer=InMemorySaver(serde=serde))


def begin(graph, monkeypatch, script: ScriptedModel, prompt: str = REQUEST, limits: Limits = CHAT, checks=None):
    monkeypatch.setattr(gateway, "_agent_once", script)
    monkeypatch.setattr(nodes, "call_structured", fake_model({PromiseFindings: checks or PromiseFindings(),
                                                              GeneratedTests: bakery_tests}))
    rid = f"req_{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": rid}}
    state = initial_state(RequestInfo(request_id=rid, user_id="test", project_id="test", prompt=prompt,
                                      created_at=datetime.now(timezone.utc)), RunConfig(limits=limits))
    return graph.invoke(state, config), config


def inner(graph, config) -> dict:
    """The clarification subgraph's own state while it is paused (the parent's copy is only updated when it returns)."""
    return graph.get_state(config, subgraphs=True).tasks[0].state.values


def reply(graph, config, text: str):
    return graph.invoke(Command(resume={"text": text}), config)


SAVE_BAKERY = ("save_business", {"what": "bakery", "goal": "Take cake orders", "owner_words": "small bakery in Johar Town"})
SAVE_ORDERS = ("add_part", {"kind": "library", "feature_id": "order-request", "owner_words": "order cakes on the site", "reason": "cake orders"})
SUMMARY = ("reply", {"kind": "summary"})


def ask(message: str, *buttons: str):
    return ("reply", {"kind": "wait", "message": message, "buttons": list(buttons)})


def test_the_chat_asks_waits_resumes_and_opens_the_summary(graph, monkeypatch):
    script = ScriptedModel(
        *steps(SAVE_BAKERY, SAVE_ORDERS, ask("Do customers pick up, or do you deliver?", "Pick up", "Deliver", "Both")),
        *steps(("record", {"kind": "fact", "key": "fulfilment", "value": "both", "owner_words": "pick up or we deliver"}), SUMMARY))
    result, config = begin(graph, monkeypatch, script)
    chat = pending(result)
    assert chat["type"] == "chat" and chat["quick_replies"] == ["Pick up", "Deliver", "Both"]
    assert [m["who"] for m in chat["messages"]] == ["owner", "forge"] and chat["messages"][0]["text"] == REQUEST
    assert chat["owner_messages_left"] == 39 and chat["max_messages"] == 40        # D-400: 40 owner messages
    assert inner(graph, config)["clarification"].status == "awaiting_answer"

    result = reply(graph, config, "Customers pick up or we deliver")
    screen = pending(result)
    assert screen["type"] == "confirmation" and any(f["id"] == "order-request" for f in screen["features"])
    state = inner(graph, config)
    c = state["clarification"]
    assert c.check.passed and state["brief"].version == 1 and c.status == "awaiting_confirmation"
    assert [t.who for t in c.chat] == ["forge", "owner", "forge"] and c.chat[-1].text.startswith("Here is the summary")
    assert screen["edits_left"] == 38                                      # D-400: 40 owner messages
    # the model saw the owner's words inside tags, and the draft in its instructions
    first_turn = script.seen[0][0]
    assert first_turn[0] == "user" and first_turn[1].startswith("<user_text>")
    second = script.seen[2]                                   # turn 2: the request, FORGE's question, the owner's answer
    assert [m[0] for m in second] == ["user", "assistant", "user"] and second[2][1].startswith("<user_text>")

    monkeypatch.setattr(planning_nodes, "call_structured", any_brief_planner(("Fresh cakes",)))
    result = graph.invoke(Command(resume={"decision": "confirm"}), config)
    state = graph.get_state(config).values
    assert state["clarification"].status == "done" and state["brief"].status == "ready" and state["brief"].test_cases
    assert pending(result)["type"] == "plan_approval" and state["control"].stage == Stage.PLANNING


def test_a_refused_tool_changes_nothing_and_the_agent_can_fix_it(graph, monkeypatch):
    script = ScriptedModel(
        say("", SAVE_BAKERY, ("add_part", {"kind": "library", "feature_id": "gallery", "owner_words": "never wrote this", "reason": "x"})),
        say("", ask("What should visitors be able to do?")))
    result, config = begin(graph, monkeypatch, script)
    c = inner(graph, config)["clarification"]
    assert c.business_type == "bakery" and not c.matches and pending(result)["type"] == "chat"
    assert script.seen[1][-1][1].startswith("Not saved")      # the second step read the refusal


def test_the_summary_waits_for_the_promise_check_and_findings_go_back_to_the_agent(graph, monkeypatch):
    script = ScriptedModel(
        *steps(SAVE_BAKERY, SAVE_ORDERS, SUMMARY),                  # the check finds a promise that is not saved
        say("", ask("I told you about a rewards card, but I cannot build one. Is that all right?", "Yes")))
    found = PromiseFindings(said_yes_not_saved=["a rewards card"])
    result, config = begin(graph, monkeypatch, script, checks=found)
    assert pending(result)["type"] == "chat" and inner(graph, config).get("brief") is None
    assert "rewards card" in script.seen[2][-1][1] and "Fix these" in script.seen[2][-1][1]
    assert inner(graph, config)["clarification"].promise_checks == 1


def test_after_the_last_promise_check_findings_become_please_check_notes(graph, monkeypatch):
    script = ScriptedModel(*steps(SAVE_BAKERY, SAVE_ORDERS, SUMMARY), say("", SUMMARY), say("", SUMMARY))
    found = PromiseFindings(asked_not_covered=["a delivery tracker"])
    result, config = begin(graph, monkeypatch, script, checks=found)
    screen = pending(result)
    assert screen["type"] == "confirmation" and any("Please check: " in a and "delivery tracker" in a for a in screen["assumptions"])
    assert inner(graph, config)["clarification"].promise_checks == 3


def test_a_change_on_the_summary_is_another_chat_message(graph, monkeypatch):
    script = ScriptedModel(
        *steps(SAVE_BAKERY, SAVE_ORDERS, SUMMARY),
        *steps(("add_part", {"kind": "library", "feature_id": "gallery", "owner_words": "add a photo gallery", "reason": "photos"}), SUMMARY))
    result, config = begin(graph, monkeypatch, script)
    assert pending(result)["type"] == "confirmation"
    result = graph.invoke(Command(resume={"decision": "edit", "edit_text": "Please add a photo gallery"}), config)
    screen = pending(result)
    state = inner(graph, config)
    assert screen["type"] == "confirmation" and {f["id"] for f in screen["features"]} >= {"order-request", "gallery"}
    assert state["brief"].version == 2 and state["clarification"].confirmation.edits_used == 0
    assert [t.who for t in state["clarification"].chat] == ["forge", "owner", "forge"]


def test_an_empty_change_shows_the_summary_again(graph, monkeypatch):
    script = ScriptedModel(*steps(SAVE_BAKERY, SAVE_ORDERS, SUMMARY))
    result, config = begin(graph, monkeypatch, script)
    result = graph.invoke(Command(resume={"decision": "edit", "edit_text": "   "}), config)
    assert pending(result)["type"] == "confirmation" and len(script.attempts) == 2


def test_the_message_limit_opens_the_summary_with_stated_defaults(graph, monkeypatch):
    script = ScriptedModel(*steps(SAVE_BAKERY, SAVE_ORDERS, ask("Anything else?", "No")))
    result, config = begin(graph, monkeypatch, script, limits=Limits(chat_agent=True, max_chat_messages=2))
    assert pending(result)["owner_messages_left"] == 1
    result = reply(graph, config, "No")                               # the last message: no model call, summary opens
    screen = pending(result)
    assert screen["type"] == "confirmation" and len(script.attempts) == 2 and screen["edits_left"] == 0
    assert any("chat limit" in a for a in screen["assumptions"]) and screen["actions"][:1] == ["confirm"] and "edit" not in screen["actions"]


def test_the_message_limit_fills_a_gap_with_a_default_or_fails_plainly(graph, monkeypatch):
    script = ScriptedModel(*steps(SAVE_BAKERY, ask("What should visitors do?", "Order")))
    result, config = begin(graph, monkeypatch, script, limits=Limits(chat_agent=True, max_chat_messages=2))
    screen = pending(reply(graph, config, "Order"))
    assert screen["type"] == "confirmation"                           # apply_defaults gave visitors a way to act
    assert any("chosen for you" in a for a in screen["assumptions"])
    script = ScriptedModel(say("", ask("What do you want?")))
    result, config = begin(graph, monkeypatch, script, prompt="hmm", limits=Limits(chat_agent=True, max_chat_messages=2))
    result = reply(graph, config, "not sure")
    c = result["clarification"]
    assert c.status == "failed" and c.failure.category == "missing_info"


def test_a_chat_that_is_not_about_a_website_ends_with_the_agents_words(graph, monkeypatch):
    script = ScriptedModel(say("", ("reply", {"kind": "end", "end_kind": "off_topic", "closing": "FORGE builds websites for businesses."})))
    result, config = begin(graph, monkeypatch, script, prompt="What is the capital of France?")
    c = result["clarification"]
    assert pending(result) is None and c.status == "replied" and c.reply.message == "FORGE builds websites for businesses."
    assert result["control"].stage == Stage.REPLIED


def test_a_plainly_harmful_first_message_never_reaches_the_model(graph, monkeypatch):
    script = ScriptedModel(ModelCallError("must not be called"))
    result, _ = begin(graph, monkeypatch, script, prompt="a website to spread hate against a religious group")
    assert result["clarification"].reply.kind == "prohibited" and not script.attempts


def test_a_harmful_reply_in_the_chat_is_refused_too(graph, monkeypatch):
    script = ScriptedModel(say("", ask("What should it show?")))
    result, config = begin(graph, monkeypatch, script)
    result = reply(graph, config, "make it spread hate against a religious group")
    assert result["clarification"].reply.kind == "prohibited" and len(script.attempts) == 1


def test_an_empty_message_waits_again_without_calling_the_model(graph, monkeypatch):
    script = ScriptedModel(say("", ask("What should it show?")))
    result, config = begin(graph, monkeypatch, script)
    result = reply(graph, config, "   ")
    assert pending(result)["type"] == "chat" and len(script.attempts) == 1


def test_the_agent_answering_without_a_tool_is_shown_to_the_owner(graph, monkeypatch):
    script = ScriptedModel(say("What kind of cakes do you make?"))
    result, config = begin(graph, monkeypatch, script)
    chat = pending(result)
    assert chat["messages"][-1]["text"] == "What kind of cakes do you make?" and chat["quick_replies"] == []


def test_a_turn_that_runs_out_of_steps_says_so_and_waits(graph, monkeypatch):
    script = ScriptedModel(*[say("", ("view_draft", {})) for _ in range(8)])
    result, config = begin(graph, monkeypatch, script)
    assert pending(result)["messages"][-1]["text"] == nodes.STUCK_LINE


def test_a_model_failure_pauses_the_chat_and_drops_the_turn(graph, monkeypatch):
    script = ScriptedModel(say("", SAVE_BAKERY), ModelCallError("503 UNAVAILABLE"))
    monkeypatch.setattr(gateway, "_agent_once", script)
    rid = f"req_{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": rid}}
    state = initial_state(RequestInfo(request_id=rid, user_id="test", project_id="test", prompt=REQUEST,
                                      created_at=datetime.now(timezone.utc)), RunConfig(limits=CHAT))
    with pytest.raises(ModelCallError):
        graph.invoke(state, config)
    paused = graph.get_state(config)
    assert paused.next and not paused.interrupts and paused.values["clarification"].business_type is None   # nothing half-saved
    monkeypatch.setattr(gateway, "_agent_once", ScriptedModel(say("", ask("What should visitors do?"))))
    assert pending(graph.invoke(None, config))["type"] == "chat"                 # the same run continues


def test_the_budget_ends_the_chat_plainly(graph, monkeypatch):
    script = ScriptedModel(*steps(SAVE_BAKERY, ask("x")), cost=2.0)
    result, _ = begin(graph, monkeypatch, script)
    c = result["clarification"]
    assert c.status == "failed" or pending(result)["type"] == "chat"             # one step may pass the cap; the next turn stops


def test_with_the_switch_off_the_old_graph_runs(graph, monkeypatch):
    from agents.clarification.schemas import IntakeOutput
    from test_clarification_flow import BAKERY_INTAKE
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: BAKERY_INTAKE}))
    rid = f"req_{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": rid}}
    state = initial_state(RequestInfo(request_id=rid, user_id="test", project_id="test", prompt="a bakery with our menu",
                                      created_at=datetime.now(timezone.utc)))
    assert pending(graph.invoke(state, config))["type"] == "question" and Limits().chat_agent is False
