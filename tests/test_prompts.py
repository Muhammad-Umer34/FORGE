"""Input sanitising for the Clarification Agent's prompts (D-115)."""
from agents.clarification import prompts


def test_long_text_is_flagged_and_cut():
    clean, flags = prompts.sanitise("x" * 2100, prompts.MAX_PROMPT_CHARS)
    assert len(clean) == prompts.MAX_PROMPT_CHARS and "truncated" in flags
