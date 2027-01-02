"""The Claude API as the gateway uses it: what is sent, what a call costs, and the spending cap. Nothing is sent."""
import threading
from contextlib import contextmanager
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from anthropic.types.beta import BetaMessage
from pydantic import BaseModel

from lib import settings
from lib.models import gateway, spend
from lib.models.gateway import AgentMessage, ToolSpec


class Note(BaseModel):
    text: str


def message(*content, stop="end_turn", **used) -> BetaMessage:
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, **used}
    return BetaMessage.model_validate({"id": "m", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5", "content": list(content),
                                       "stop_reason": stop, "stop_sequence": None, "usage": usage})


@pytest.fixture
def claude(monkeypatch, tmp_path):
    """`replies`: a message, or an exception with an optional `part` (what had arrived). `sent`: what was asked."""
    monkeypatch.setenv("BUILDER_PROVIDER", "claude")
    monkeypatch.setattr(settings, "SPEND_PATH", tmp_path / "spend.db")
    monkeypatch.setattr(gateway, "_BACKOFF", (0, 0))
    monkeypatch.setitem(gateway._MODELS["providers"]["claude"], "model", "claude-sonnet-5-5")      # the sums below are in its prices
    out = SimpleNamespace(replies=[], sent=[], records=[])

    @contextmanager
    def stream(**ask):
        out.sent.append(ask)
        reply = out.replies.pop(0)

        def final():
            if isinstance(reply, Exception):
                raise reply
            return reply
        yield SimpleNamespace(get_final_message=final, current_message_snapshot=getattr(reply, "part", None))
    monkeypatch.setattr(anthropic, "Anthropic", lambda **_: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream))))
    with gateway.recording(out.records.append):
        yield out


def refused(kind, status, text="no", **headers):
    return kind(text, response=httpx2.Response(status, headers=headers, request=httpx2.Request("POST", "https://x")), body=None)


def test_a_call_costs_what_the_price_list_says_for_each_kind_of_token(claude):
    claude.replies = [message({"type": "text", "text": "Hi"}, input_tokens=1000, output_tokens=2000, cache_read_input_tokens=100_000, cache_creation_input_tokens=4000)]
    text, usage = gateway.call_text("router", "Be short.", "Hello")
    record = claude.records[0]
    assert text == "Hi" and usage.cost_usd == pytest.approx(0.002 + 0.02 + 0.01 + 0.01) == pytest.approx(spend.spent("claude"))
    assert (record.input_tokens, record.cached_tokens, record.cache_write_tokens, record.cost_source) == (105_000, 100_000, 4000, "price_list")
    ask = claude.sent[0]
    assert ask["model"] == "claude-sonnet-5-5" and ask["output_config"] == {"effort": "medium"} and ask["system"] == "Be short." and "cache_control" not in ask


def test_a_step_of_the_builder_goes_back_as_it_came(claude):
    thought, call = {"type": "thinking", "thinking": "", "signature": "s"}, {"type": "tool_use", "id": "a", "name": "write", "input": {"text": "x"}}
    claude.replies = [message(thought, call, {**call, "id": "b"}, stop="tool_use"), message({"type": "text", "text": "done"})]
    tools, usage = [ToolSpec("write", "Write a note", Note)], gateway.CallUsage()
    history = [AgentMessage("user", "Go")]
    first = gateway._agent_step("S", history, tools, "builder", usage)
    assert [c.arguments for c in first.tool_calls] == [{"text": "x"}] * 2
    history += [AgentMessage("assistant", first.text, first.tool_calls, raw=first.raw), AgentMessage("tool", "ok", tool_call_id="a"),
                AgentMessage("tool", "", tool_call_id="b"), AgentMessage("user", "Go on")]
    gateway._agent_step("S", history, tools, "builder", usage)
    _, said, results = claude.sent[1]["messages"]
    assert [b["type"] for b in said["content"]] == ["thinking", "tool_use", "tool_use"] and said["content"][0]["signature"] == "s"
    assert [b["type"] for b in results["content"]] == ["tool_result", "tool_result", "text"]            # all in one message, the results first
    assert claude.sent[1]["cache_control"] and claude.sent[1]["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}


def test_a_call_that_was_cut_off_is_not_run(claude):
    claude.replies = [message({"type": "tool_use", "id": "a", "name": "write", "input": {"text": "half a fi"}}, stop="max_tokens")]
    tool = ToolSpec("write", "Write a note", Note)
    reply = gateway._agent_step("S", [AgentMessage("user", "Go")], [tool], "builder", gateway.CallUsage())
    assert reply.truncated and "not valid" in gateway._run_tool({"write": tool}, lambda *_: pytest.fail("it ran"), reply.tool_calls[0]).content


def test_typed_replies_and_pictures(claude):
    claude.replies = [message({"type": "text", "text": "no json"}), message({"type": "text", "text": '{"text": "ok"}'})]
    found, _ = gateway.call_vision("judge", Note, "S", "Look", [b"png"])
    assert found.text == "ok" and "response_format" not in claude.sent[0]
    assert claude.sent[0]["messages"][0]["content"][1]["source"] == {"type": "base64", "media_type": "image/png", "data": "cG5n"}
    assert [m["role"] for m in claude.sent[1]["messages"]] == ["user", "assistant", "user"]


def test_failures(claude):
    busy, broken = refused(anthropic.RateLimitError, 429, **{"retry-after": "0"}), refused(anthropic.APIStatusError, 200, "overloaded")
    broken.part = message({"type": "text", "text": "a" * 300}, input_tokens=1000)
    claude.replies = [busy, broken, message({"type": "text", "text": "Hi"}, output_tokens=100)]
    assert gateway.call_text("router", "S", "U")[0] == "Hi"
    assert [r.cost_source for r in claude.records] == ["none", "estimate", "price_list"] and claude.records[1].cost_usd > 0.003
    assert spend.spent("claude") == pytest.approx(sum(r.cost_usd for r in claude.records))
    claude.replies = [refused(anthropic.BadRequestError, 400, "Your credit balance is too low")]
    with pytest.raises(gateway.BudgetExceededError, match="no credit left"):
        gateway.call_text("router", "S", "U")
    claude.replies = [message(stop="refusal", output_tokens=10)]
    with pytest.raises(gateway.ModelCallError, match="declined"):
        gateway.call_text("router", "S", "U")


def test_nothing_is_sent_that_could_pass_the_cap(claude):
    assert gateway.key_problem() == ""
    row = spend.hold("claude", "m", 6.9, 7.0)
    spend.settle(row, 6.9)
    claude.replies = [message({"type": "text", "text": "Hi"}, output_tokens=10)] * 2
    with pytest.raises(gateway.BudgetExceededError, match=r"limit of \$7.00"):
        gateway._agent_step("S", [AgentMessage("user", "Go")], [], "builder", gateway.CallUsage())      # 16000 tokens could cost 16 cents
    assert not claude.sent and spend.spent("claude") == 6.9 and "$7.00" in gateway.key_problem()
    assert gateway.call_text("judge", "S", "U")[0] == "Hi"                                                # 2 cents still fit
    with pytest.raises(gateway.BudgetExceededError, match="no price"), gateway.pinned_models({"judge": "claude-new"}):
        gateway.call_text("judge", "S", "U")


def test_calls_at_the_same_time_cannot_pass_the_cap_together(claude):
    got = []
    threads = [threading.Thread(target=lambda: got.append(spend.hold("claude", "m", 1.0, 7.0))) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len([g for g in got if g]) == 7 and spend.spent("claude") == 7.0                              # a call that never ended counts in full


def test_a_long_prompt_has_its_own_price(claude):
    def cost(tokens):
        return gateway._price(gateway.CallRecord(**{**vars(gateway._new_record("claude-haiku-5-5", "builder", 1, False)), "input_tokens": tokens,
                                                    "cached_tokens": tokens - 1000, "cache_write_tokens": 1000, "output_tokens": 1000}), "claude-haiku-5-5")
    assert cost(100_000) == pytest.approx((99_000 * 0.01 + 1000 * 0.125 + 1000 * 0.5) / 1e6)
    assert cost(100_001) == pytest.approx((99_001 * 0.05 + 1000 * 0.625 + 1000 * 2.5) / 1e6)
