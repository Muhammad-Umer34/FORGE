"""The owner simulator's checks (scripts/chat_checks.py) give the right PASS/FAIL without any model."""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import chat_checks  # noqa: E402
from agents.fallback_log import tool_logged  # noqa: E402

GOOD = {"type": "confirmation", "heard": [{"asked": "2 branches", "detail": "Two branch cards"}], "please_check": []}


def test_the_log_counts_what_the_chat_agent_saved_and_what_was_refused():
    with chat_checks.ToolLog() as log:
        tool_logged("record", True, "{}", "Saved: x")
        tool_logged("add_part", False, "{}", "Not saved: nope")
        tool_logged("add_part", True, "{}", "Saved: y")
    assert (log.saved, log.refused) == (2, ["add_part"])
    tool_logged("record", True, "{}", "Saved")                       # outside the context: not counted
    assert log.saved == 2


def test_a_short_clean_chat_that_reaches_the_summary_passes():
    with chat_checks.ToolLog() as log:
        tool_logged("record", True, "{}", "Saved")
    r = chat_checks.check(3, log, GOOD, ("2 branches",))
    assert r.passed and r.line().startswith("PASS")


def test_each_problem_is_named():
    with chat_checks.ToolLog() as log:
        for _ in range(3):
            tool_logged("record", False, "{}", "Not saved")
        tool_logged("record", True, "{}", "Saved")
    bad = dict(GOOD, please_check=["you promised a map"])
    r = chat_checks.check(9, log, bad, ("3 stylists",))
    assert not r.passed
    text = " ".join(r.problems)
    assert "9 turns" in text and "refused" in text and "unresolved" in text and "3 stylists" in text
    assert "no summary" in " ".join(chat_checks.check(2, log, None).problems)
