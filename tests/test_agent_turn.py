"""The agent loop in the gateway (forge-chatbot Day 2). A scripted model, no network."""
from types import SimpleNamespace

import pytest
from pydantic import BaseModel, Field

from agents import gateway
from agents.gateway import (AgentMessage, ModelCallError, ModelRefusedError, ToolCall, ToolResult, ToolSpec,
                            run_agent_turn)

from agent_fakes import ScriptedModel, say


class Ask(BaseModel):
    message: str = Field(max_length=50)


class Note(BaseModel):
    owner_words: str
    count: int = 1


TOOLS = [ToolSpec("ask_owner", "Send a message to the owner and wait.", Ask),
         ToolSpec("note", "Save a fact.", Note)]
CHAT = [AgentMessage(role="user", content="a bakery site please")]


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(gateway.time, "sleep", lambda s: None)


def play(monkeypatch, *script, cost=0.0, **kw):
    model = ScriptedModel(*script, cost=cost)
    monkeypatch.setattr(gateway, "_agent_once", model)
    calls = []

    def run_tool(name, args):
        calls.append((name, args))
        return ToolResult("sent", ends_turn=True) if name == "ask_owner" else ToolResult("saved")

    turn = run_agent_turn("clarification_chat", "You are FORGE.", CHAT, TOOLS, run_tool, **kw)
    return turn, calls, model


# ---------------------------------------------------------------- the loop
def test_an_answer_without_a_tool_ends_the_turn(monkeypatch):
    turn, calls, _ = play(monkeypatch, say("Hello, tell me more."))
    assert (turn.stopped_by, turn.text, turn.steps, calls) == ("text", "Hello, tell me more.", 1, [])
    assert [m.role for m in turn.messages] == ["assistant"] and len(CHAT) == 1      # the chat list is not changed


def test_tools_run_in_order_and_a_tool_that_ends_the_turn_stops_it(monkeypatch):
    turn, calls, model = play(monkeypatch,
                              say("", ("note", {"owner_words": "a bakery"})),
                              say("", ("ask_owner", {"message": "What do you sell?"})))
    assert turn.stopped_by == "tool" and turn.ender == "ask_owner" and turn.steps == 2
    assert [c[0] for c in calls] == ["note", "ask_owner"]
    assert calls[0][1] == Note(owner_words="a bakery") and calls[1][1].message == "What do you sell?"   # validated models
    assert [m.role for m in turn.messages] == ["assistant", "tool", "assistant", "tool"]
    assert model.seen[1][-1] == ("tool", "saved", [])           # step two saw the first tool's answer
    assert turn.usage.calls == 2


def test_calls_after_the_one_that_ends_the_turn_are_not_run(monkeypatch):
    turn, calls, _ = play(monkeypatch, say("", ("ask_owner", {"message": "Hi"}), ("note", {"owner_words": "x"})))
    assert [c[0] for c in calls] == ["ask_owner"]
    assert turn.messages[-1].content.startswith("Not run") and turn.messages[-1].name == "note"


def test_wrong_arguments_and_unknown_tools_go_back_to_the_model(monkeypatch):
    turn, calls, model = play(monkeypatch,
                              say("", ("note", {"count": 2})),                       # owner_words missing
                              say("", ("ask_owner", {"message": "x" * 80})),          # too long
                              say("", ("make_coffee", {})),                           # not a tool
                              say("", ("ask_owner", {"message": "Short one"})))
    assert [c[0] for c in calls] == ["ask_owner"] and calls[0][1].message == "Short one"
    errors = [m.content for m in turn.messages if m.role == "tool"]
    assert "not valid" in errors[0] and "owner_words" in errors[0]
    assert "not valid" in errors[1] and "make_coffee" in errors[2] and "ask_owner" in errors[2]
    assert turn.stopped_by == "tool" and turn.steps == 4


def test_a_tool_that_breaks_gives_the_model_a_plain_failure_and_the_turn_goes_on(monkeypatch):
    model = ScriptedModel(say("", ("note", {"owner_words": "a"})), say("Done."))
    monkeypatch.setattr(gateway, "_agent_once", model)

    def broken(name, args):
        raise KeyError("secret internal detail")

    turn = run_agent_turn("clarification_chat", "s", CHAT, TOOLS, broken)
    failure = next(m.content for m in turn.messages if m.role == "tool")
    assert "failed" in failure and "secret" not in failure and turn.stopped_by == "text"


def test_a_model_error_inside_a_tool_is_not_swallowed_and_its_spending_is_added(monkeypatch):
    model = ScriptedModel(say("", ("note", {"owner_words": "a"})), cost=0.01)
    monkeypatch.setattr(gateway, "_agent_once", model)

    def calls_a_model(name, args):
        error = ModelCallError("provider down")
        error.usage = gateway.CallUsage(calls=2, cost_usd=0.05)       # what the tool's own model calls spent
        raise error

    with pytest.raises(ModelCallError) as caught:
        run_agent_turn("clarification_chat", "s", CHAT, TOOLS, calls_a_model)
    spent = gateway.usage_of(caught.value)
    assert spent.calls == 3 and round(spent.cost_usd, 4) == 0.06      # the step itself plus the tool's calls


def test_the_step_limit_stops_a_model_that_never_finishes(monkeypatch):
    turn, calls, _ = play(monkeypatch, *[say("", ("note", {"owner_words": w})) for w in "abcde"], max_steps=3)
    assert (turn.stopped_by, turn.steps, len(calls)) == ("step_limit", 3, 3) and turn.ender is None


def test_the_same_call_twice_in_a_turn_is_not_run_again_and_the_model_is_told(monkeypatch):
    """The restaurant chat spent all 8 steps on small repeated calls and showed "I could not finish" (D-335)."""
    same = say("", ("note", {"owner_words": "a"}))
    turn, calls, model = play(monkeypatch, same, same, say("", ("ask_owner", {"message": "Anything else?"})))
    assert [c[0] for c in calls] == ["note", "ask_owner"] and turn.ender == "ask_owner"
    assert "Not run again" in turn.messages[3].content and "saved" in turn.messages[3].content


def test_the_last_step_offers_only_the_tools_that_end_the_turn(monkeypatch):
    turn, calls, model = play(monkeypatch, *[say("", ("note", {"owner_words": w})) for w in "ab"],
                              say("", ("ask_owner", {"message": "Here is what I have. Shall I go on?"})),
                              max_steps=3, last_step_tools={"ask_owner"})
    assert model.offered[0] == ["ask_owner", "note"] and model.offered[2] == ["ask_owner"]
    assert model.seen[2][-1][0] == "user" and "last step" in model.seen[2][-1][1]
    assert turn.stopped_by == "tool" and turn.ender == "ask_owner"


def test_an_ending_tool_waits_when_other_tools_are_in_the_same_step(monkeypatch):
    """The reply goes alone in its step (D-343): the other tools run first, the ending tool is told to wait."""
    turn, calls, model = play(monkeypatch, say("", ("ask_owner", {"message": "Done?"}), ("note", {"owner_words": "a"})),
                              say("", ("ask_owner", {"message": "Anything else?"})), last_step_tools={"ask_owner"})
    assert [c[0] for c in calls] == ["note", "ask_owner"] and turn.ender == "ask_owner" and turn.steps == 2
    assert "must be alone" in turn.messages[2].content and calls[1][1].message == "Anything else?"


def test_a_cut_off_reply_is_asked_again_briefly(monkeypatch):
    turn, _, model = play(monkeypatch, say("A very long answer that was", truncated=True), say("Short."))
    assert turn.stopped_by == "text" and turn.text == "Short." and turn.steps == 2
    assert model.seen[1][-1][0] == "user" and "too long" in model.seen[1][-1][1]


def test_the_budget_ends_the_turn_and_is_recorded(monkeypatch):
    records = []
    model = ScriptedModel(*[say("", ("note", {"owner_words": "a"}))] * 5, cost=0.6)
    monkeypatch.setattr(gateway, "_agent_once", model)
    with gateway.recording(records.append):
        turn = run_agent_turn("clarification_chat", "s", CHAT, TOOLS, lambda n, a: ToolResult("saved"), budget_usd=1.0)
    assert turn.stopped_by == "budget" and turn.steps == 2 and turn.usage.calls == 2
    assert [r.status for r in records] == ["ok", "ok", "budget_blocked"]
    spent = run_agent_turn("clarification_chat", "s", CHAT, TOOLS, lambda n, a: ToolResult("x"), budget_usd=0)
    assert spent.stopped_by == "budget" and spent.steps == 0 and spent.messages == []


# ---------------------------------------------------------------- retries and the fallback
def transient():
    error = RuntimeError("busy")
    error.status_code = 503
    return error


def test_a_transient_error_is_tried_again_then_the_turn_goes_on(monkeypatch, no_sleep):
    turn, _, model = play(monkeypatch, transient(), transient(), say("Fine."))
    assert turn.text == "Fine." and [a[1] for a in model.attempts] == [1, 2, 3] and turn.usage.calls == 3


def test_a_model_that_keeps_failing_gives_way_to_the_fallback_once(monkeypatch, no_sleep):
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    turn, _, model = play(monkeypatch, transient(), transient(), transient(), say("From the fallback."))
    assert turn.text == "From the fallback." and model.attempts[-1][2] is True
    assert model.attempts[0][0] == "openai/gpt-6-luna" and model.attempts[-1][0] == "anthropic/claude-sonnet-5.5"


def test_a_bad_request_is_not_retried_and_the_error_carries_what_was_spent(monkeypatch, no_sleep):
    model = ScriptedModel(ValueError("bad request"), cost=0.02)
    monkeypatch.setattr(gateway, "_agent_once", model)
    monkeypatch.setattr(gateway, "_fallback_model", lambda task: None)
    with pytest.raises(ModelCallError) as caught:
        run_agent_turn("clarification_chat", "s", CHAT, TOOLS, lambda n, a: ToolResult("x"))
    assert len(model.attempts) == 1 and gateway.usage_of(caught.value).calls == 1


# ---------------------------------------------------------------- the provider adapters
def test_the_chat_agent_has_its_own_model_on_every_provider(monkeypatch):
    for name in ("CLARIFICATION_CHAT_MODEL", "OPENROUTER_CLARIFICATION_CHAT_MODEL", "CLAUDE_CLARIFICATION_CHAT_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    assert gateway.model_for("clarification_chat") == "openai/gpt-6-luna"             # Luna everywhere on OpenRouter (D-333)
    assert gateway.model_for("clarification") == "openai/gpt-6-luna"
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    assert gateway.model_for("clarification_chat") == "claude-sonnet-5-5"
    assert gateway.AGENT_OF_TASK["clarification_chat"] == "clarification"


def test_messages_become_langchain_messages_and_back_to_the_same_calls():
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
    chat = [AgentMessage(role="user", content="hi"),
            AgentMessage(role="assistant", content="ok", tool_calls=[ToolCall("c1", "note", {"owner_words": "a"})]),
            AgentMessage(role="tool", content="saved", tool_call_id="c1", name="note")]
    out = gateway.to_langchain_messages("sys", chat)
    assert [type(m) for m in out] == [SystemMessage, HumanMessage, AIMessage, ToolMessage]
    assert out[2].tool_calls[0]["name"] == "note" and out[2].tool_calls[0]["args"] == {"owner_words": "a"}
    assert out[3].tool_call_id == "c1"
    kept = AIMessage(content="raw one")
    chat[1].raw = kept
    assert gateway.to_langchain_messages("sys", chat)[2] is kept                      # a provider's own reply goes back as is


def test_messages_for_claude_merge_tool_results_and_return_thinking_untouched():
    thinking = {"type": "thinking", "thinking": "hmm", "signature": "s"}
    chat = [AgentMessage(role="user", content="hi"),
            AgentMessage(role="assistant", raw=[thinking], tool_calls=[ToolCall("a", "note", {}), ToolCall("b", "note", {})]),
            AgentMessage(role="tool", content="one", tool_call_id="a", name="note"),
            AgentMessage(role="tool", content="two", tool_call_id="b", name="note"),
            AgentMessage(role="user", content="and then?")]
    out = gateway.to_claude_messages(chat)
    assert [m["role"] for m in out] == ["user", "assistant", "user", "user"]
    assert out[1]["content"] == [thinking]
    assert [b["tool_use_id"] for b in out[2]["content"]] == ["a", "b"] and out[3]["content"] == "and then?"
    plain = gateway.to_claude_messages([AgentMessage(role="assistant", content="x", tool_calls=[ToolCall("a", "n", {"k": 1})])])
    assert plain[0]["content"] == [{"type": "text", "text": "x"}, {"type": "tool_use", "id": "a", "name": "n", "input": {"k": 1}}]


def test_the_langchain_path_sends_the_tools_and_reads_the_calls_and_the_cost(monkeypatch):
    from langchain_core.messages import AIMessage
    seen = {}
    reply = AIMessage(content="Checking.", tool_calls=[{"id": "t1", "name": "note", "args": {"owner_words": "a"}, "type": "tool_call"}],
                      usage_metadata={"input_tokens": 900, "output_tokens": 40, "total_tokens": 940},
                      response_metadata={"model_name": "anthropic/claude-sonnet-5.5", "id": "gen-1",
                                         "token_usage": {"cost": 0.0123}})

    class Bound:
        def invoke(self, messages):
            seen["messages"] = messages
            return reply

    class Client:
        def bind_tools(self, tools):
            seen["tools"] = tools
            return Bound()

    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setattr(gateway, "_llm", lambda model, task: Client())
    record = gateway._new_record("anthropic/claude-sonnet-5.5", "clarification_chat")
    got = gateway._langchain_agent_once("anthropic/claude-sonnet-5.5", "sys", CHAT, TOOLS, "clarification_chat", record)
    assert [t["function"]["name"] for t in seen["tools"]] == ["ask_owner", "note"]
    assert seen["tools"][1]["function"]["parameters"]["required"] == ["owner_words"]
    assert got.text == "Checking." and got.tool_calls == [ToolCall("t1", "note", {"owner_words": "a"})] and not got.truncated
    assert (record.input_tokens, record.output_tokens, record.cost_usd, record.cost_source) == (900, 40, 0.0123, "provider")


def test_the_owners_message_streams_word_by_word_and_the_step_reads_the_same_call(monkeypatch):
    """D-336: the words of ask_owner's message reach the screen while the model writes them."""
    from langchain_core.messages import AIMessageChunk
    pieces = ['{"mess', 'age": "Your menu', ' and orders are saved.', ' Track by phone?"', ', "quick_replies": ["Yes"]}']
    chunks = [AIMessageChunk(content="", tool_call_chunks=[{"index": 0, "id": "t1" if i == 0 else None,
                                                            "name": "ask_owner" if i == 0 else None, "args": piece}])
              for i, piece in enumerate(pieces)]
    chunks.append(AIMessageChunk(content="", usage_metadata={"input_tokens": 800, "output_tokens": 30, "total_tokens": 830},
                                 response_metadata={"finish_reason": "tool_calls"}))

    class Bound:
        def stream(self, messages):
            yield from chunks

    class Client:
        def bind_tools(self, tools):
            return Bound()

    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("AGENT_CACHE", "off")
    monkeypatch.setattr(gateway, "_llm", lambda model, task: Client())
    shown = []
    turn = run_agent_turn("clarification_chat", "sys", CHAT, TOOLS, lambda n, a: ToolResult("sent", ends_turn=True),
                          stream_to=("ask_owner", "message", shown.append))
    assert shown == ["Your menu", "Your menu and orders are saved.", "Your menu and orders are saved. Track by phone?"]
    assert turn.ender == "ask_owner" and turn.messages[0].tool_calls[0].arguments["message"] == shown[-1]
    assert gateway._AGENT_STREAM.get() is None                                    # nothing left behind for the next turn


def test_the_claude_path_sends_tools_with_auto_choice_and_reads_tool_use(monkeypatch):
    seen = {}
    blocks = [SimpleNamespace(type="text", text="Saving."),
              SimpleNamespace(type="tool_use", id="tu1", name="note", input={"owner_words": "a"})]
    usage = SimpleNamespace(input_tokens=500, output_tokens=30, cache_read_input_tokens=0, cache_creation_input_tokens=0)

    class Messages:
        def create(self, **request):
            seen.update(request)
            return SimpleNamespace(content=blocks, stop_reason="tool_use", usage=usage, model="claude-sonnet-5-5", id="msg1")

    monkeypatch.setenv("LLM_PROVIDER", "claude")
    monkeypatch.setattr(gateway, "_claude", lambda: SimpleNamespace(messages=Messages()))
    record = gateway._new_record("claude-sonnet-5-5", "clarification_chat")
    got = gateway._claude_agent_once("claude-sonnet-5-5", "sys", CHAT, TOOLS, "clarification_chat", record)
    assert seen["system"] == "sys" and seen["messages"] == [{"role": "user", "content": "a bakery site please"}]
    assert seen["tool_choice"] == {"type": "auto"} and [t["name"] for t in seen["tools"]] == ["ask_owner", "note"]
    assert seen["tools"][0]["input_schema"]["type"] == "object"
    assert got.tool_calls == [ToolCall("tu1", "note", {"owner_words": "a"})] and got.text == "Saving." and got.raw == blocks
    assert record.input_tokens == 500 and record.cost_usd > 0

    refused = SimpleNamespace(content=[], stop_reason="refusal", usage=usage, model="m", id="x", stop_details=None)
    Messages.create = lambda self, **r: refused
    with pytest.raises(ModelRefusedError):
        gateway._claude_agent_once("claude-sonnet-5-5", "sys", CHAT, TOOLS, "clarification_chat", record)


def test_every_step_of_a_turn_is_one_record_through_the_real_wrapper(monkeypatch):
    records = []
    replies = iter([say("", ("note", {"owner_words": "a"})), say("", ("ask_owner", {"message": "Hi"}))])

    def once(model, system, messages, tools, task, record):
        record.input_tokens, record.output_tokens, record.cost_usd = 10, 5, 0.01
        return next(replies)

    monkeypatch.setattr(gateway, "_langchain_agent_once", once)
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    with gateway.recording(records.append):
        turn = run_agent_turn("clarification_chat", "s", CHAT, TOOLS,
                              lambda n, a: ToolResult("sent", ends_turn=n == "ask_owner"))
    assert len(records) == 2 and {r.agent for r in records} == {"clarification"} and {r.task for r in records} == {"clarification_chat"}
    assert turn.usage.calls == 2 and round(turn.usage.cost_usd, 4) == 0.02 and all(r.finished_at for r in records)
