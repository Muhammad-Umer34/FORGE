"""
The owner simulator's automatic checks (redesign step 6, D-343). check_chat_flow.py plays fixed owner lines against the
real chat; this module turns each run into numbers and a PASS/FAIL line, so two versions of the chat can be compared.

  - turns to the summary          (fewer is better; PASS_TURNS)
  - refused tool calls            (the model used a tool wrongly; PASS_REFUSAL_RATE of all calls)
  - unresolved promises           (a yes that was never saved, found by the promise check; must be 0)
  - counted facts that reached    (when a case says "2 branches", a count or branches fact is saved)
  - specific questions            (OPTIONAL paid judge, --judge: each question names a concrete build choice)

No word lists: the checks read counts, tool answers and the promise check's findings; the judge is a model.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

PASS_TURNS = 6
PASS_REFUSAL_RATE = 0.25


class ToolLog(logging.Handler):
    """Counts the chat agent's tool lines ("tool NAME [saved|refused]: ...", agents/fallback_log.tool_logged)."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.saved = 0
        self.refused: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        match = re.match(r"tool (\w+) \[(saved|refused)\]", record.getMessage())
        if not match:
            return
        if match.group(2) == "saved":
            self.saved += 1
        else:
            self.refused.append(match.group(1))

    def __enter__(self) -> "ToolLog":
        logging.getLogger("forge.tool").addHandler(self)
        return self

    def __exit__(self, *exc) -> None:
        logging.getLogger("forge.tool").removeHandler(self)


@dataclass
class ChatReport:
    turns: int
    saved: int
    refused: list[str]
    unresolved: list[str]
    facts: dict[str, str] = field(default_factory=dict)
    ended: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def refusal_rate(self) -> float:
        total = self.saved + len(self.refused)
        return len(self.refused) / total if total else 0.0

    @property
    def passed(self) -> bool:
        return not self.problems

    def line(self) -> str:
        head = "PASS" if self.passed else "FAIL"
        extra = "" if self.passed else "  <- " + "; ".join(self.problems)
        return (f"{head}: {self.turns} turns, {self.saved} saved, {len(self.refused)} refused "
                f"({self.refusal_rate:.0%}), {len(self.unresolved)} unresolved promises{extra}")


def check(turns: int, log: ToolLog, pause: dict | None, expect_facts: tuple[str, ...] = ()) -> ChatReport:
    """`pause`: the confirmation pause the chat ended on (None when it ended without a summary)."""
    pause = pause or {}
    unresolved = [str(x) for x in (pause.get("please_check") or [])]
    report = ChatReport(turns=turns, saved=log.saved, refused=list(log.refused), unresolved=unresolved,
                        ended=pause.get("type", "no summary"))
    if not pause or pause.get("type") != "confirmation":
        report.problems.append("no summary reached")
    if turns > PASS_TURNS:
        report.problems.append(f"{turns} turns (more than {PASS_TURNS})")
    if report.refusal_rate > PASS_REFUSAL_RATE:
        report.problems.append(f"{report.refusal_rate:.0%} of tool calls refused")
    if unresolved:
        report.problems.append("unresolved promises")
    text = " ".join(str(h.get("asked", "")) + " " + str(h.get("detail", "")) for h in (pause.get("heard") or [])).lower()
    for fact in expect_facts:
        if fact.lower() not in text:
            report.problems.append(f"'{fact}' not in what we heard")
    return report


def judge_specific(questions: list[str]):
    """OPTIONAL and paid (a few cents): a model says, for each question FORGE asked, whether it names a concrete build
    choice (specific) or is open and vague ("Tell me more"). Returns (specific count, total, the vague ones)."""
    from pydantic import BaseModel, Field
    from agents.gateway import call_structured

    class Verdict(BaseModel):
        vague: list[str] = Field(description="The questions that are open or vague and name no concrete choice for the website.")

    if not questions:
        return 0, 0, []
    system = ("You judge questions a website builder asked a small-business owner. A question is SPECIFIC when it names "
              "one concrete thing that changes the website and gives or implies the real options (for example 'Do "
              "customers choose a delivery time, or is every order sent as soon as it is ready?'). It is VAGUE when it "
              "is open ('Tell me more', 'Anything else?', 'What do you want?'). List only the vague ones, copied exactly.")
    out, _ = call_structured("clarification", Verdict, system, "\n".join(f"- {q}" for q in questions), None)
    vague = [q for q in out.vague if q in questions]
    return len(questions) - len(vague), len(questions), vague
