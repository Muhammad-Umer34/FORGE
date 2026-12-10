"""A scripted model for the agent loop (forge-chatbot Day 2): plays the replies it is given, one per step, and keeps
what it was shown, so tests can read the whole conversation. It stands in for `gateway._agent_once`, so the loop, the
retries, the records and the budget run exactly as in a real turn; only the provider is replaced."""
from agents import gateway
from agents.gateway import AgentReply, ToolCall


def say(text: str = "", *calls: tuple[str, dict], truncated: bool = False) -> AgentReply:
    """One model reply: some text and some tool calls, each (name, arguments)."""
    return AgentReply(text=text, truncated=truncated,
                      tool_calls=[ToolCall(id=f"call_{n}", name=name, arguments=args) for n, (name, args) in enumerate(calls)])


def steps(*calls: tuple[str, dict]) -> list[AgentReply]:
    """The reply goes alone in its step (D-343): the other tools in one step, the ending reply in the next."""
    if len(calls) > 1 and calls[-1][0] == "reply":
        return [say("", *calls[:-1]), say("", calls[-1])]
    return [say("", *calls)]


class ScriptedModel:
    """Each item of `script` is an AgentReply, or an exception to raise at that step. `cost` is charged per attempt."""

    def __init__(self, *script, cost: float = 0.0, models: list[str] | None = None):
        self.script, self.cost, self.seen, self.attempts, self.offered = list(script), cost, [], [], []

    def __call__(self, model, system, messages, tools, task, usage, attempt=1, is_fallback=False):
        record = gateway._new_record(model, task, attempt, is_fallback)
        record.input_tokens, record.output_tokens, record.cost_usd = 100, 20, self.cost
        self.attempts.append((model, attempt, is_fallback))
        self.offered.append([t.name for t in tools])
        self.seen.append([(m.role, m.content, [c.name for c in m.tool_calls]) for m in messages])
        try:
            item = self.script.pop(0)
            if isinstance(item, Exception):
                record.status, record.error = "error", str(item)
                raise item
            return item
        finally:
            usage.add(record)
            gateway._emit(record)
