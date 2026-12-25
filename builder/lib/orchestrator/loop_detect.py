"""
Loop safety (plan component 11): notice a Builder that is going round in circles before it spends the budget.

The five patterns are the ones OpenHands' stuck detector lists (openhands-sdk conversation/stuck_detector.py, MIT;
this is our own code, see NOTICE), checked over the steps of one Builder turn:
1. the same action with the same result, REPEAT times in a row;
2. the same action failing REPEAT times in a row;
3. a monologue: REPEAT replies in a row with no tool call;
4. two actions alternating (A, B, A, B, A, B) with the same results;
5. the context-window error coming back.
The identical-call rule is VibeSDK's loopDetection idea. The circuit breaker is Chef's: after `limit` failed checks
in a row the Builder loses its tools and must explain.
"""
import hashlib
import json
from dataclasses import dataclass, field

REPEAT = 3
CONTEXT_ERRORS = ("context length", "context window", "maximum context", "too many tokens", "prompt is too long")


def _digest(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


@dataclass
class Event:
    action: str                # digest of tool name + arguments; "" for a reply with no tool call
    result: str                # digest of what the tool answered
    failed: bool = False
    context_error: bool = False


@dataclass
class LoopGuard:
    events: list[Event] = field(default_factory=list)

    def tool(self, name: str, arguments: dict, answer: str, failed: bool = False) -> None:
        low = answer.lower()
        self.events.append(Event(_digest(name, arguments), _digest(answer), failed,
                                 any(e in low for e in CONTEXT_ERRORS)))

    def text_only(self) -> None:
        self.events.append(Event("", ""))

    def stuck(self) -> str | None:
        """A plain sentence naming the pattern, or None while the Builder is making progress."""
        last = self.events[-REPEAT:]
        if len(last) == REPEAT:
            if all(e.action == "" for e in last):
                return "it answered several times in a row without using a tool"
            if last[0].action and all((e.action, e.result) == (last[0].action, last[0].result) for e in last):
                return "it repeated the same step and got the same result each time"
            if last[0].action and all(e.action == last[0].action and e.failed for e in last):
                return "it repeated a step that keeps failing"
        if sum(1 for e in self.events[-4:] if e.context_error) >= 2:
            return "the conversation no longer fits in the model's memory"
        six = self.events[-6:]
        if len(six) == 6 and six[0].action and six[1].action and six[0].action != six[1].action:
            pairs = [(e.action, e.result) for e in six]
            if pairs[0] == pairs[2] == pairs[4] and pairs[1] == pairs[3] == pairs[5]:
                return "it kept switching between the same two steps"
        return None


@dataclass
class CircuitBreaker:
    """Opens after `limit` failures in a row; one success closes the count."""
    limit: int = 3
    failures: int = 0

    def record(self, ok: bool) -> None:
        self.failures = 0 if ok else self.failures + 1

    @property
    def open(self) -> bool:
        return self.failures >= self.limit
