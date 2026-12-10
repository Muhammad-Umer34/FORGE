"""D-331: the chat's front reply. A fast model answers greetings and small talk (streamed), or hands the message to
the agent. The model is replaced by fakes: no call, no cost."""
from langchain_core.messages import AIMessageChunk

from agent_fakes import ScriptedModel, say
from agents import gateway
from agents.gateway import AgentMessage
from test_chat_agent_graph import SAVE_BAKERY, ask, begin, graph, inner, pending  # noqa: F401  (graph is a fixture)

TALK = [AgentMessage(role="user", content="<user_text>\nhi\n</user_text>")]


class FakeStream:
    def __init__(self, parts, fail_after=None):
        self.parts, self.fail_after = parts, fail_after

    def stream(self, _messages):
        for n, part in enumerate(self.parts):
            if self.fail_after is not None and n == self.fail_after:
                raise RuntimeError("503 UNAVAILABLE")
            last = n == len(self.parts) - 1
            yield AIMessageChunk(content=part, usage_metadata={"input_tokens": 300, "output_tokens": 12, "total_tokens": 312}
                                 if last else None)


def use(monkeypatch, fake):
    monkeypatch.setenv("LLM_PROVIDER", "studio")
    monkeypatch.setattr(gateway, "_llm", lambda model, task="planning": fake)


def test_a_greeting_is_streamed_as_text_so_far(monkeypatch):
    use(monkeypatch, FakeStream(["Hel", "lo! Tell me ", "about your business."]))
    seen = []
    text, usage = gateway.stream_reply("clarification_front", "system", TALK, seen.append)
    assert text == "Hello! Tell me about your business."
    assert seen == ["Hel", "Hello! Tell me ", "Hello! Tell me about your business."]
    assert usage.calls == 1 and usage.prompt_tokens == 300


def test_a_hand_off_shows_nothing_and_returns_none(monkeypatch):
    use(monkeypatch, FakeStream(["<<", "AGENT", ">>"]))
    seen = []
    text, usage = gateway.stream_reply("clarification_front", "system", TALK, seen.append)
    assert text is None and seen == [] and usage.calls == 1


def test_a_failed_front_call_returns_none_so_the_agent_answers(monkeypatch):
    use(monkeypatch, FakeStream(["Hel", "lo"], fail_after=1))
    text, usage = gateway.stream_reply("clarification_front", "system", TALK, lambda _t: None)
    assert text is None and usage.calls == 1


def front(monkeypatch, answer):
    monkeypatch.setattr(gateway, "front_enabled", lambda: True)
    calls = []

    def fake(task, system, messages, on_text, hold="<<"):
        calls.append([m.content for m in messages])
        if answer is not None:
            on_text(answer)
        usage = gateway.CallUsage()
        return answer, usage
    monkeypatch.setattr(gateway, "stream_reply", fake)
    return calls


def test_a_greeting_is_answered_without_the_agent(graph, monkeypatch):
    calls = front(monkeypatch, "Hello! Tell me about your business.")
    agent = ScriptedModel()                                  # no replies: any agent step would fail the test
    result, config = begin(graph, monkeypatch, agent, prompt="hi")
    chat = pending(result)
    assert chat["type"] == "chat" and [m["text"] for m in chat["messages"]] == ["hi", "Hello! Tell me about your business."]
    assert agent.attempts == [] and len(calls) == 1
    assert inner(graph, config)["clarification"].status == "awaiting_answer"


def test_a_request_goes_to_the_agent(graph, monkeypatch):
    front(monkeypatch, None)                                  # the front model handed over
    agent = ScriptedModel(say("", SAVE_BAKERY, ask("What should visitors be able to do?")))
    result, config = begin(graph, monkeypatch, agent)
    assert pending(result)["type"] == "chat" and len(agent.attempts) == 1


def test_an_answer_to_forges_question_goes_straight_to_the_agent(graph, monkeypatch):
    front(monkeypatch, None)                                  # the first message: handed over
    agent = ScriptedModel(say("", SAVE_BAKERY, ask("Pick up or delivery?", "Pick up", "Delivery")),
                          say("", ask("Anything else?")))
    result, config = begin(graph, monkeypatch, agent)
    later = front(monkeypatch, "No problem, we can do that later.")     # would answer as small talk, if it were asked
    from langgraph.types import Command
    graph.invoke(Command(resume={"text": "Both later"}), config)        # a short reply, but it answers FORGE (D-337)
    assert later == [] and len(agent.attempts) == 2


def test_a_long_request_never_reaches_the_front_model(graph, monkeypatch):
    calls = front(monkeypatch, "Hello!")                     # would answer, if it were asked
    agent = ScriptedModel(say("", SAVE_BAKERY, ask("What should visitors be able to do?")))
    long_request = "I run a restaurant in Lahore with delivery, a menu, reservations and a gallery. " * 3
    result, config = begin(graph, monkeypatch, agent, prompt=long_request)
    assert calls == [] and len(agent.attempts) == 1 and pending(result)["type"] == "chat"


def test_a_streamed_replys_joined_model_name_is_one_name():
    assert gateway._one_name("openai/gpt-6-lunaopenai/gpt-6-luna") == "openai/gpt-6-luna"
    assert gateway._one_name("anthropic/claude-haiku-5.5" * 3) == "anthropic/claude-haiku-5.5"
    assert gateway._one_name("gemini-4-hydrogen") == "gemini-4-hydrogen" and gateway._one_name(None) is None
