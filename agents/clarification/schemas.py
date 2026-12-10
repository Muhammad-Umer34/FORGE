# D:\FYP\FORGE-1\agents\clarification\schemas.py
"""
Schemas for the Clarification Agent's model calls (what the model must return) and for the
user's answers that resume a paused run (interrupt response schemas, D-122).
State models live in agents/state.py; these never go into the graph state.
"""
from typing import Literal, Optional

from pydantic import BaseModel, Field

from agents.clarification.prompts import MAX_ANSWER_CHARS, MAX_PROMPT_CHARS

# Features that answer "how do visitors contact you or order" (slot visitor_actions).
VISITOR_ACTION_FEATURES = ("contact-form", "order-request", "booking", "whatsapp-chat")
NO_VISITOR_ACTION = "none"


def _fit_required(schema: dict) -> None:
    """D-310: the model must give fit_decision for every item: required in the schema it is sent, with no default
    shown. In Python it stays None when missing, so code can see that the model gave no judgement."""
    schema["properties"]["fit_decision"].pop("default", None)
    if "fit_decision" not in schema.setdefault("required", []):
        schema["required"].append("fit_decision")


class IntakeFact(BaseModel):
    key: str = Field(description="One key from the FACT KEYS list.")
    value: str = Field(description="The value: an allowed option for that key, a plain number, or short text.")
    evidence: str = Field(description="The exact words copied from the request that show this fact.")
    certain: bool = Field(default=True, description="False if the request only hints at it.")
    # D-305: the parts of a pair or a day, so code does not have to read "Haircut=1500" back out of one string
    name: Optional[str] = Field(default=None, description="item_price and item_minutes only: the item's name as written.")
    number: Optional[float] = Field(default=None, description="item_price: the price as a plain number; item_minutes: the minutes.")
    day: Optional[str] = Field(default=None, description="open_hours only: the day, e.g. Monday.")
    opens: Optional[str] = Field(default=None, description="open_hours only: opening time, HH:MM in 24 hours.")
    closes: Optional[str] = Field(default=None, description="open_hours only: closing time, HH:MM in 24 hours.")
    closed: bool = Field(default=False, description="open_hours only: true when the business is closed that day.")


class GeneratedTest(BaseModel):
    requirement_ref: str = Field(description="The id of the feature this test checks.")
    kind: Literal["happy_path", "negative", "visual"]
    ears: str = Field(description="WHEN <event> THE SYSTEM SHALL <behaviour>")
    given: str
    when: str
    then: str
    check: Literal["element_present", "text_present", "navigation", "form_submit", "visual_judge"]
    description: str = Field(description="One plain sentence: what is tested.")
    expected_result: str = Field(description="One plain sentence: what must happen.")


class GeneratedTests(BaseModel):
    tests: list[GeneratedTest]


# ---------------------------------------------------------------- user answers (interrupt resume values)
class UserAnswer(BaseModel):
    question_id: str
    kind: Literal["option", "you_decide", "other"]
    option_ids: list[str] = Field(default_factory=list)
    text: Optional[str] = Field(None, max_length=MAX_ANSWER_CHARS)


class ChatAnswer(BaseModel):
    """The owner's message in the chat (D-315): typed text, or the text of a quick reply they pressed."""
    text: str = Field(max_length=MAX_PROMPT_CHARS)      # as long as the first request (D-332); it was 500 and refused real messages


class PromiseFindings(BaseModel):
    """What the promise check found before the summary (forge-chatbot plan 5.5, check 4). Empty lists = nothing to fix."""
    said_yes_not_saved: list[str] = Field(default_factory=list, description="Things FORGE told the owner it would do that are not in the draft and not told as not included.")
    asked_not_covered: list[str] = Field(default_factory=list, description="Things the owner asked for that are neither in the draft nor told to the owner as not included.")
    said_yes_to_cannot: list[str] = Field(default_factory=list, description="Things FORGE said yes to that the cannot list says FORGE cannot do.")


class ThemeSource(BaseModel):
    """The user's own material for the theme (Phase 2). Image bytes never come here, only the result."""
    kind: Literal["logo", "screenshot", "website"]
    colour: Optional[str] = None        # logo: the colour the user tapped; screenshot: the main colour
    background: Optional[str] = None    # screenshot only
    is_dark: Optional[bool] = None      # screenshot only
    url: Optional[str] = None           # website only


class ConfirmationDecision(BaseModel):
    decision: Literal["confirm", "edit", "cancel", "theme_source"]
    theme_source: Optional[ThemeSource] = None
    ticked_extra_ids: list[str] = Field(default_factory=list)
    unticked_default_ids: list[str] = Field(default_factory=list)
    theme_id: Optional[str] = None
    edit_text: Optional[str] = Field(None, max_length=MAX_ANSWER_CHARS)
