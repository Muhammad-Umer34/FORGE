# D:\FYP\FORGE-1\agents\clarification\schemas.py
"""
Schemas for the Clarification Agent's model calls (what the model must return) and for the
user's answers that resume a paused run (interrupt response schemas, D-122).
State models live in agents/state.py; these never go into the graph state.
"""
from typing import Literal, Optional

from pydantic import BaseModel, Field

from agents.clarification.prompts import MAX_ANSWER_CHARS

# Features that answer "how do visitors contact you or order" (slot visitor_actions).
VISITOR_ACTION_FEATURES = ("contact-form", "order-request", "booking", "whatsapp-chat")
NO_VISITOR_ACTION = "none"


# ---------------------------------------------------------------- model outputs
class IntakeItem(BaseModel):
    text: str = Field(description="One thing the user asked for, short, in their own words.")
    kind: Literal["feature", "integration", "style", "content", "other"] = Field(
        description="feature: something the site does or shows. integration: a named outside "
                    "service or platform. style: look and feel. content: business details like prices or photos.")
    evidence: str = Field(description="The exact words copied from the request that show this item.")
    candidate_feature_id: Optional[str] = Field(
        default=None, description="The best matching id from the FEATURE LIST, or null if none fits.")
    alternative_feature_id: Optional[str] = Field(
        default=None, description="Only when a second FEATURE LIST id is equally likely. Otherwise null.")
    candidate_capability_id: Optional[str] = Field(
        default=None, description="The matching id from the UNSUPPORTED LIST, or null.")
    covered_by: Optional[str] = Field(
        default=None, description="Only when one of the EXISTING FIELDS already does what this item asks (such as "
                                  "hiding an item that is not available): that field's id. Otherwise null.")
    is_core: bool = Field(default=False, description="True only if this item is the main purpose of the whole site.")
    retracted: bool = Field(default=False, description="True if the user takes this item back later in the request.")


class IntakeFact(BaseModel):
    key: str = Field(description="One key from the FACT KEYS list.")
    value: str = Field(description="The value: an allowed option for that key, a plain number, or short text.")
    evidence: str = Field(description="The exact words copied from the request that show this fact.")
    certain: bool = Field(default=True, description="False if the request only hints at it.")
    # D-305: the parts of a pair or a day, so code does not have to read "Haircut=1500" back out of one string
    name: Optional[str] = Field(default=None, description="item_price and item_minutes only: the item's name as written.")
    number: Optional[float] = Field(default=None, description="item_price: the price in rupees; item_minutes: the minutes.")
    day: Optional[str] = Field(default=None, description="open_hours only: the day, e.g. Monday.")
    opens: Optional[str] = Field(default=None, description="open_hours only: opening time, HH:MM in 24 hours.")
    closes: Optional[str] = Field(default=None, description="open_hours only: closing time, HH:MM in 24 hours.")
    closed: bool = Field(default=False, description="open_hours only: true when the business is closed that day.")


class IntakeOutput(BaseModel):
    message_kind: Literal["website_request", "greeting", "about_forge", "off_topic", "unclear", "prohibited",
                          "two_businesses", "account_action"] = Field(
        description="website_request: the user wants a website built or changed (even if the message also greets). "
                    "greeting: hello or small talk only. about_forge: a question about FORGE itself (what it can build, "
                    "how it works, prices, payments). off_topic: anything else, such as maths, science, general "
                    "knowledge or writing tasks. unclear: cannot tell what the user wants. prohibited, "
                    "two_businesses, account_action: see the rules.")
    prohibited_category: Optional[Literal["credential_theft", "illegal_trade", "sexual_content", "hate_or_violence",
                                          "scam"]] = Field(
        default=None, description="Only when message_kind is prohibited: why. Otherwise null.")
    detected_language: str = Field(description="Language of the request, e.g. 'en', 'ur', 'ur-Latn' for Roman Urdu.")
    romanized: bool = Field(description="True if a non-English language is written in Latin letters.")
    purpose_known: bool = Field(description="True if the request says what the site is for or what the business is.")
    is_business: bool = Field(description="True for a business or organisation; false for a personal or one-off event site.")
    business_type: Optional[str] = Field(default=None, description="Short label such as 'bakery' or 'dental clinic', or null.")
    goal: Optional[str] = Field(default=None, description="One short sentence in your own words: what the site should achieve. Null if unknown.")
    audience: Optional[str] = Field(
        default=None, description="Who the site's visitors are, in a few words (e.g. 'parents of O-level students in "
                                  "Lahore'), only if the request says or clearly implies it. Otherwise null.")
    no_visitor_actions: bool = Field(
        default=False, description="True only if the user says visitors should not contact, order or book through the site.")
    style_hint: Optional[str] = Field(default=None, description="Look-and-feel words the user used, or null.")
    personality: Optional[Literal["professional", "calm", "warm", "bold", "elegant", "playful", "natural", "minimal"]] = Field(
        default=None, description="Only if the user described the look or feel. Otherwise null.")
    hue_family: Optional[Literal["red", "orange", "amber", "brown", "olive", "green", "teal", "blue", "navy",
                                 "purple", "pink", "charcoal"]] = Field(
        default=None, description="Only if the user named a colour for the site. Otherwise null.")
    prefers_dark: bool = Field(default=False, description="True only if the user asked for a dark website or dark background.")
    brand_colour: Optional[str] = Field(
        default=None, description="Only a hex code the user wrote, such as #1a7f5a. Never invent one. Otherwise null.")
    reference_link: Optional[str] = Field(
        default=None, description="Only a website address the user wrote and wants their site to look like, copied "
                                  "exactly as written (e.g. \"mybrand.ae\"). Otherwise null.")
    items: list[IntakeItem] = Field(default_factory=list)
    visitor_details: list[str] = Field(
        default_factory=list,
        description="Details the request says visitors must give when they book, order or send something, a few "
                    "words each in the user's terms (e.g. \"pet's name\", \"pet's breed\", \"car model\"). Only "
                    "details the request names; not the usual name, phone and email. Otherwise empty.")
    service_areas: list[str] = Field(
        default_factory=list,
        description="Only the places the owner says they DELIVER to or travel to (e.g. \"DHA\", \"Gulberg\"), and "
                    "only when the business delivers or travels at all. Where the business itself is (\"a salon in "
                    "Johar Town\", \"our shop on Mall Road\") is not a delivery area: give that as the fact "
                    "location. Customers who come to the business have no delivery areas. Otherwise empty.")
    facts: list[IntakeFact] = Field(
        default_factory=list,
        description="Facts about the business the user stated, using only keys from the FACT KEYS list, each with "
                    "the exact evidence words. Only what the request says. Otherwise empty.")


class AnswerInterpretation(BaseModel):
    """Free-text answer to one question (D-114)."""
    understood: bool = Field(description="True if the answer clearly answers the question.")
    option_ids: list[str] = Field(default_factory=list, description="Ids of the listed options the answer means.")
    business_type: Optional[str] = Field(default=None, description="For a purpose question: short business label, or null.")
    goal: Optional[str] = Field(default=None, description="For a purpose question: one short sentence, or null.")
    is_business: Optional[bool] = None
    new_items: list[IntakeItem] = Field(default_factory=list, description="Extra things the user asked for in this answer.")
    facts: list[IntakeFact] = Field(default_factory=list, description="Facts about the business the answer states, as in the first reading.")


class EditInterpretation(BaseModel):
    """Free-text change requested on the confirmation screen."""
    understood: bool
    add_items: list[IntakeItem] = Field(default_factory=list)
    remove_feature_ids: list[str] = Field(default_factory=list, description="Ids from the CURRENT FEATURES to remove.")
    style_hint: Optional[str] = None
    service_areas: list[str] = Field(
        default_factory=list,
        description="Only the places the owner says they DELIVER to or travel to (e.g. \"DHA\", \"Gulberg\"). Where "
                    "the business itself is, or a place customers come to, is not a delivery area. Otherwise empty.")


class BriefReview(BaseModel):
    """Conditional model review (D-126, D-141). Findings are shown to the user, not applied automatically."""
    invented_feature_ids: list[str] = Field(
        default_factory=list, description="Feature ids in the brief that the user did not ask for and did not choose.")
    missed_requests: list[str] = Field(
        default_factory=list, description="Things the user asked for that the brief does not cover, in the user's words.")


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
