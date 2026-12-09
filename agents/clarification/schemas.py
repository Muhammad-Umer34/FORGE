# D:\FYP\FORGE-1\agents\clarification\schemas.py
"""
Schemas for the Clarification Agent's model calls (what the model must return) and for the
user's answers that resume a paused run (interrupt response schemas, D-122).
State models live in agents/state.py; these never go into the graph state.
"""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from agents.clarification.prompts import MAX_ANSWER_CHARS, MAX_PROMPT_CHARS

# Features that answer "how do visitors contact you or order" (slot visitor_actions).
VISITOR_ACTION_FEATURES = ("contact-form", "order-request", "booking", "whatsapp-chat")
NO_VISITOR_ACTION = "none"


# ---------------------------------------------------------------- model outputs
class RequestItem(BaseModel):
    """One thing the user asked for. Answers and edits use this; the first reading uses IntakeItem (D-307)."""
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
                                  "hiding an item that is not available), or an entry of FORGE ALSO GIVES EVERY "
                                  "SITE (not marked information only) is exactly what it asks: that id. Otherwise null.")
    is_core: bool = Field(default=False, description="True only if this item is the main purpose of the whole site.")
    retracted: bool = Field(default=False, description="True if the user takes this item back later in the request.")


def _fit_required(schema: dict) -> None:
    """D-310: the model must give fit_decision for every item: required in the schema it is sent, with no default
    shown. In Python it stays None when missing, so code can see that the model gave no judgement."""
    schema["properties"]["fit_decision"].pop("default", None)
    if "fit_decision" not in schema.setdefault("required", []):
        schema["required"].append("fit_decision")


class IntakeItem(RequestItem):
    """An item of the first reading, with the model's own judgement of whether it fits this business (D-307). Kept
    off the answer schema, so it stays small enough for the strict structured-output path."""
    model_config = ConfigDict(json_schema_extra=_fit_required)
    fit_decision: Literal["fits", "ask_what_you_mean", "accept_with_reason", "map_to_feature", "owner_drops"] = Field(
        default=None, description="Required for every item. fits: suits this business and it is clear which feature "
                                  "is meant. ask_what_you_mean: unusual for this business or unclear (also when two "
                                  "features are equally likely). map_to_feature: the request shows the real need is "
                                  "another feature. See the rules.")
    fit_feature_ids: list[str] = Field(
        default_factory=list, description="map_to_feature: the FEATURE LIST ids that meet the real need. "
                                          "ask_what_you_mean: the ids the owner might mean. Otherwise empty.")
    fit_evidence: list[str] = Field(
        default_factory=list, description="Exact words copied from the request that support the fit decision.")
    fit_question: Optional[str] = Field(
        default=None, description="ask_what_you_mean only: ONE short friendly question in your own words, at most "
                                  "40 words. Otherwise null.")
    fit_reason: Optional[str] = Field(default=None, description="One short sentence for the owner: why you decided this.")
    build: Literal["library", "adapt", "custom", "not_possible"] = Field(
        default="library", description="How the wish is made: library, adapt, custom or not_possible. See the rules.")
    agreed_name: Optional[str] = Field(default=None, description="adapt or custom: a short name for it. Otherwise null.")
    agreed_description: Optional[str] = Field(
        default=None, description="adapt or custom: 1-3 plain sentences of what it does, from what the request "
                                  "says. Otherwise null.")
    adapt_change: Optional[str] = Field(default=None, description="adapt only: the ONE change, one sentence.")
    cannot_promise: list[str] = Field(
        default_factory=list, description="adapt or custom: short plain notes of what it will not do. Otherwise empty.")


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
    business_words: list[str] = Field(
        default_factory=list,
        description="Short exact quotes copied from the request that say what the business is and what it does "
                    "(e.g. \"ladies salon in Johar Town\", \"I go to customers' houses\"). At most 5. Otherwise empty.")
    core_feature_id: Optional[str] = Field(
        default=None, description="The FEATURE LIST id that is the main point of this site, by your own judgement of "
                                  "this business, or null if unsure.")
    core_evidence: Optional[str] = Field(
        default=None, description="With core_feature_id: the exact words from the request that show it. Otherwise null.")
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
    new_items: list[RequestItem] = Field(default_factory=list, description="Extra things the user asked for in this answer.")
    facts: list[IntakeFact] = Field(default_factory=list, description="Facts about the business the answer states, as in the first reading.")
    visitor_details: list[str] = Field(   # D-308: an answer can carry them too (plan check gap 7)
        default_factory=list, description="Details the answer says visitors must give, a few words each (e.g. "
                                          "\"home address\"). Not the usual name, phone and email. Otherwise empty.")
    service_areas: list[str] = Field(
        default_factory=list, description="Only the places the answer says the owner DELIVERS to or travels to. "
                                          "Otherwise empty.")


class WishTurnDecision(BaseModel):
    """One turn of a talk about one wish (conversational-fit plan 2.4, D-308): the model reads the whole talk and
    decides. Code only checks ids and quotes, counts follow-ups and writes the values."""
    fit_decision: Literal["fits", "ask_what_you_mean", "accept_with_reason", "map_to_feature", "owner_drops"] = Field(
        description="See the rules.")
    feature_ids: list[str] = Field(
        default_factory=list, description="FEATURE LIST ids: what meets the real need (map_to_feature), the literal "
                                          "feature (accept_with_reason, fits) or what the owner might mean (ask).")
    evidence: list[str] = Field(default_factory=list,
                                description="Exact words copied from the owner's turns that support the decision.")
    question: Optional[str] = Field(default=None, description="ask_what_you_mean only: ONE short question in your own "
                                                              "words, at most 40 words. Otherwise null.")
    reason: Optional[str] = Field(default=None, description="One short sentence for the owner: why you decided this.")
    owner_explained: bool = Field(default=False, description="True when the latest reply gives a reason or a "
                                                             "description, not only the same word again.")
    understood: bool = Field(default=True, description="False when the latest reply does not answer the question at "
                                                       "all (off-topic, empty, only insults).")
    changed_mind: Optional[str] = Field(default=None, description="Exact owner words that take back or contradict "
                                                                  "something they said earlier in this talk, or null.")
    build: Literal["library", "adapt", "custom", "not_possible"] = Field(default="library", description="See the rules.")
    agreed_name: Optional[str] = Field(default=None, description="adapt or custom: a short name. Otherwise null.")
    agreed_description: Optional[str] = Field(
        default=None, description="adapt or custom: 1-3 plain sentences of what it does, from what the owner agreed.")
    adapt_change: Optional[str] = Field(default=None, description="adapt only: the ONE change, one sentence.")
    cannot_promise: list[str] = Field(default_factory=list, description="adapt or custom: what it will not do.")
    capability_id: Optional[str] = Field(default=None, description="not_possible: an UNSUPPORTED LIST id.")
    visitor_details: list[str] = Field(default_factory=list, description="As in the first reading: details visitors "
                                                                         "must give that the owner names.")
    service_areas: list[str] = Field(default_factory=list, description="Only places the owner says they deliver to "
                                                                       "or travel to.")
    facts: list[IntakeFact] = Field(default_factory=list, description="Facts the owner's latest reply states, with a "
                                                                      "key from the FACT KEYS list.")


class EditInterpretation(BaseModel):
    """Free-text change requested on the confirmation screen. Its items carry the same fit judgement as the first
    reading (D-309), so a wish added here goes through the same talk; the schema still fits the strict path."""
    understood: bool
    add_items: list[IntakeItem] = Field(default_factory=list)
    remove_feature_ids: list[str] = Field(default_factory=list, description="Ids from the CURRENT FEATURES to remove.")
    style_hint: Optional[str] = None
    service_areas: list[str] = Field(
        default_factory=list,
        description="Only the places the owner says they DELIVER to or travel to (e.g. \"DHA\", \"Gulberg\"). Where "
                    "the business itself is, or a place customers come to, is not a delivery area. Otherwise empty.")
    visitor_details: list[str] = Field(
        default_factory=list, description="Details the change says visitors must give, a few words each (e.g. "
                                          "\"home address\"). Not the usual name, phone and email. Otherwise empty.")


class BriefReview(BaseModel):
    """Conditional model review (D-126, D-141). Findings are shown to the user, not applied automatically."""
    invented_feature_ids: list[str] = Field(
        default_factory=list, description="Feature ids in the brief that the user did not ask for and did not choose.")
    missed_requests: list[str] = Field(
        default_factory=list, description="Things the user asked for that the brief does not cover, in the user's words.")
    goal: Optional[str] = Field(   # D-310: the goal line is rewritten from what was settled, not the first message
        default=None, description="The site's goal in one short sentence, written from the BRIEF as it is now. Never "
                                  "mention anything under LEFT OUT or NOT INCLUDED.")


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
