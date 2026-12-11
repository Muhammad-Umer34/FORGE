"""
FORGE global run state (LangGraph), version 4.

One GraphState per request. The request id is the LangGraph thread id.
Rules:
  * Single writer per slice (see SLICE_OWNER). Fields that several parallel
    branches may touch carry an explicit reducer.
  * Agents get a projection of the state (see AGENT_READS), never the whole thing.
  * Large data (generated files, photos) is stored outside the state and
    referenced by path and hash.
  * Business details (ContentStore) are merged into the site by code and are
    never placed in a model prompt.
  * Numbers marked PLACEHOLDER are not measured. Set them from configuration.
  * A node that calls interrupt() is re-run from its first line when the graph
    resumes. Keep such nodes free of model calls, database writes and other side
    effects before the interrupt (tested with LangGraph 1.2.14).
  * Nothing becomes "ready" by default. A run is frozen only if can_freeze()
    says so, and any node failure is recorded in clarification.failure or errors
    and routed to FAILED. A fallback brief must never be reported
    as ready_for_planning.
  * There is no human escalation: users are non-technical, so a run that cannot
    continue ends in FAILED with a plain-language control.failure_reason.

Checkpoint serialisation: the Pydantic models and enums below are stored in
checkpoints. Recent LangGraph versions warn about unregistered types and will
block them. Pass msgpack_allowlist() to the serializer (see the example at the end).

This file has been run against LangGraph 1.2.14 with an in-memory checkpointer
(parallel writes, reducers, interrupt and resume, strict msgpack mode). It has
not been run inside the FORGE repo. Check the docs of the version you install.
"""
import enum
import inspect
import operator
import sys
from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Literal, Optional, TypedDict

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- enums
class Stage(str, Enum):
    CLARIFYING = "clarifying"
    AWAITING_USER = "awaiting_user"          # graph is paused at a checkpoint
    RETRIEVING = "retrieving"
    PLANNING = "planning"
    GENERATING = "generating"                # frontend, backend, database in parallel
    INTEGRATING = "integrating"
    MERGING_CONTENT = "merging_content"
    VERIFYING = "verifying"
    CORRECTING = "correcting"
    AWAITING_APPROVAL = "awaiting_approval"  # user reviews the live preview
    PUBLISHING = "publishing"
    DONE = "done"
    FAILED = "failed"
    OUT_OF_SCOPE = "out_of_scope"            # request cannot be built; nothing passed on
    REPLIED = "replied"                      # not a website request (greeting, question, off-topic): answered, no run
    CANCELLED = "cancelled"                  # the user cancelled at confirmation


Tier = Literal["catalogued", "custom", "unsupported"]
Priority = Literal["must", "should", "could"]
# user_delegated: the user chose "You decide"; the choice is also logged as an Assumption.
# baseline_default: added from the site baseline; listed on the confirmation screen, where the
# user can untick it, and logged as an Assumption (D-139).
# There is no source that means "added without the user knowing".
FeatureSource = Literal["user_stated", "user_confirmed", "user_delegated", "proposed_accepted", "baseline_default"]


# ---------------------------------------------------------------- request
class RequestInfo(BaseModel):
    """Written once by the Orchestrator. Read-only afterwards. `prompt` is untrusted text."""
    request_id: str
    parent_request_id: Optional[str] = None   # set for revision requests
    user_id: str
    project_id: str
    prompt: str
    language: str = "en"                      # interface language chosen by the user, NOT the
                                              # detected language of the prompt (see clarification)
    created_at: datetime


# ---------------------------------------------------------------- clarification
class Slot(BaseModel):
    """One entry of the fixed slot checklist (v6 Section 6). Importance is set by code, never by a model."""
    name: Literal["purpose", "visitor_actions", "style"]
    importance: Literal["blocking", "helpful", "optional"]
    status: Literal["missing", "answered", "assumed"] = "missing"
    values: list[str] = Field(default_factory=list)   # e.g. feature ids for visitor_actions, or ["none"]
    source: Optional[FeatureSource] = None             # how the slot was filled
    asks: int = 0                                      # times a question was asked for this slot


class SiteLocale(BaseModel):
    """Where the business is, for numbers, prices, times and the page language (D-400). Replaces the hard-coded
    +92, Rs., Asia/Karachi and lang="en" (Plan A Phase 3 reads it)."""
    country_code: str = ""                     # dialling code digits ("92", "44"); "" = unknown, show numbers as typed
    currency: str = ""                         # symbol or code shown before prices ("Rs.", "£"); "" = no symbol
    time_zone: str = "UTC"                     # IANA name ("Asia/Karachi", "Europe/London")
    language: str = "en"                       # the html lang attribute


class WishFit(BaseModel):
    """The model's judgement of one wish after code checked it (conversational-fit plan 2.4, 2.5, D-307)."""
    decision: Literal["fits", "ask_what_you_mean", "accept_with_reason", "map_to_feature", "owner_drops"] = "fits"
    feature_ids: list[str] = Field(default_factory=list)   # real catalogue ids only
    evidence: list[str] = Field(default_factory=list)      # quotes found in the owner's own words only
    question: Optional[str] = None             # ask only: the question shown (the model's, or the fallback)
    reason: Optional[str] = None
    build: Literal["library", "adapt", "custom", "not_possible"] = "library"
    agreed_name: Optional[str] = None
    agreed_description: Optional[str] = None
    adapt_change: Optional[str] = None
    cannot_promise: list[str] = Field(default_factory=list)
    capability_id: Optional[str] = None        # not_possible: a real unsupported-list id
    page: Optional[str] = None                 # custom: the page the owner wants it on (D-458)
    visitor_action: str = ""                   # custom: what a visitor does with it, in the owner's words (D-458)
    needs_data: bool = False                   # custom: it stores what visitors send or shows saved rows (D-458)


class RequestedItem(BaseModel):
    """
    One thing the user asked for, extracted by intake in the user's own words. The coverage check
    works on these: every item must end up as a feature, a custom item, an unsupported item, a
    note (style or content wish), or be dropped by the user. Nothing may stay 'unresolved'.
    """
    item_id: str
    text: str
    kind: Literal["feature", "integration", "style", "content", "other"] = "feature"
    evidence: str = ""                         # the words in the request that justify the item
    candidate_feature_id: Optional[str] = None     # model's best catalogue match (checked by code)
    alternative_feature_id: Optional[str] = None   # set when a second feature is equally plausible
    candidate_capability_id: Optional[str] = None  # model's unsupported-list match (checked by code)
    covered_by: Optional[str] = None           # model's "table.field that already does this" (checked by code, Day 3)
    is_core: bool = False                      # the item is the main purpose of the site (D-109)
    retracted: bool = False                    # the user took it back ("actually no payments") (D-113)
    resolution: Literal[
        "unresolved", "ambiguous", "feature", "custom", "unsupported", "noted", "dropped_by_user", "covered",
        "talk", "left_out",                    # D-307: a wish being talked about; a wish left out (told to the owner)
    ] = "unresolved"
    resolved_to: Optional[str] = None          # feature_id, capability_id or "style"/"content"
    alternative_accepted: bool = False         # core unsupported item: the user accepted the alternative
    own_reason: str = ""                       # chat agent: why not, in the words the owner was told (D-319); replaces the entry's text
    own_alternative: str = ""                  # chat agent: the closest thing it offered, same words
    fit: Optional[WishFit] = None              # the model's checked fit judgement (D-307); None = fits, today's path
    fit_missing: bool = False                  # D-310: the model gave no fit judgement for this item (judged again)


class FeatureMatch(BaseModel):
    feature_id: str                            # catalogue featureId, or a slug for custom items
    name: str
    tier: Tier
    priority: Priority = "should"
    source: FeatureSource = "user_stated"
    requested_item_id: Optional[str] = None    # which user request this answers
    evidence: Optional[str] = None             # the words in the request that justify the match
    limitation: Optional[str] = None           # for partial support, e.g. "one location only"


class ProposedExtra(BaseModel):
    """A catalogue feature FORGE suggests that the user did not ask for. NOT in the brief until ticked."""
    feature_id: str
    name: str
    reason: str
    status: Literal["pending", "accepted", "rejected"] = "pending"


class QuestionOption(BaseModel):
    option_id: str                             # a featureId, a baseline id, an item id or "yes"/"no"
    label: str
    recommended: bool = False


class Question(BaseModel):
    """
    One question shown on its own screen (D-104). kind: A purpose, B visitor actions,
    C ambiguity, D core unsupported item, E size limit (custom features or pages), F data choice (D-244),
    G the kind of business, when the purpose answer did not say (D-261).
    """
    question_id: str
    number: int                                # 1-based position among the questions of this request
    kind: Literal["A", "B", "C", "D", "E", "F", "G", "R", "M"]   # F: data (D-244); G: kind of business (D-261); R: a wish that needs a choice (Day 3); M: a wish to talk about (D-307)
    slot: str                                  # slot name, or "item:<item_id>", "custom_limit"
    text: str
    options: list[QuestionOption] = Field(default_factory=list)
    multi_select: bool = False
    max_selections: Optional[int] = None
    allow_you_decide: bool = False
    allow_other_text: bool = False
    answer_kind: Optional[Literal["option", "you_decide", "other"]] = None
    answer_option_ids: list[str] = Field(default_factory=list)
    answer_text: Optional[str] = None
    note: Optional[str] = None                 # kind M re-ask: why the last answer was not enough (D-308)
    context: Optional[dict[str, str]] = None   # kind M re-ask: {"asked": FORGE's last question} (D-309)


class BriefCheck(BaseModel):
    """Result of the code checks and the conditional model review."""
    passed: bool = False
    uncovered_item_ids: list[str] = Field(default_factory=list)   # requested items with no resolution
    issues: list[str] = Field(default_factory=list)
    reviewed_by_model: bool = False
    repaired: bool = False


class ConfirmationState(BaseModel):
    """What the user saw on the confirmation screen and decided."""
    shown: bool = False
    limits_notice_shown: bool = False
    ticked_feature_ids: list[str] = Field(default_factory=list)
    decision: Optional[Literal["confirm", "edit", "cancel", "theme_source"]] = None   # theme_source: D-400
    edits_used: int = 0


class Assumption(BaseModel):
    text: str
    reason: str
    default_applied: Optional[str] = None


class BusinessFact(BaseModel):
    """One thing the owner said about the business, with their own words as the proof (clarification quality, Day 1).
    Record only: nothing reads it yet. Never written or read by a model after intake; code copies it to the brief and plan.
    D-400: `key` may be ANY snake_case string. The keys in clarification/profile.py FACT_KEYS are "known keys" with
    special handling, not the only keys allowed; `label` says what an unknown key means, in plain words."""
    key: str                                   # e.g. "fulfilment", "delivery_radius_km", "branches", "menu_categories"
    label: str = ""                            # plain words for the key ("Opening time on Fridays"); D-400
    value: str                                 # a recipe option value, a plain number as text, or short text
    owner_words: str                           # the exact words from the request (or the answer) that show it
    source: Literal["said", "answered", "chosen_for_you"] = "said"
    sure: bool = False                         # True only when the model was certain and code checked the words and value
    unit: str = ""                             # a counted fact: what is counted, plural ("branches") (D-342)
    sizes: str = ""                            # a counted fact: the feature id whose list it sizes ("location-map")


class FailureInfo(BaseModel):
    """Set when a clarification run cannot continue. While this is set the brief must not be frozen."""
    node: str
    category: Literal["understanding", "missing_info", "system"]
    message: str                               # plain-language text shown to the user
    detail: Optional[str] = None               # technical detail for logs, never shown to the user
    missing: list[str] = Field(default_factory=list)   # for missing_info: what is still unknown
    at: datetime


class ReplyInfo(BaseModel):
    """A message that is not a website request gets a fixed reply chosen by code (D-150); no build run follows."""
    kind: Literal["greeting", "about_forge", "off_topic", "unclear", "prohibited", "two_businesses", "account_action"]
    message: str                               # plain-language text shown to the user


class OutOfScopeInfo(BaseModel):
    reason: str                                # plain-language text shown to the user
    alternatives: list[str] = Field(default_factory=list)


class WishTurn(BaseModel):
    """One turn of a talk about one wish (conversational-fit plan 2.6, D-307, D-308)."""
    who: Literal["forge", "owner"]
    text: str
    decision: Optional[str] = None             # forge turns: the model's fit_decision
    at: Optional[datetime] = None
    note: Optional[str] = None                 # forge re-ask: why the last answer was not enough (D-308)


class WishTalk(BaseModel):
    """A small conversation about one wish that may not fit the business (conversational-fit plan 2.6, 2.8).
    Opened by the first reading (D-307); later turns come from the wish call (D-308)."""
    item_id: str
    owner_words: str                           # the original wish, as the owner wrote it
    turns: list[WishTurn] = Field(default_factory=list)
    follow_ups_used: int = 0
    status: Literal["open", "settled"] = "open"
    outcome: Optional[Literal["fits", "mapped", "accepted", "left_out", "dropped"]] = None
    feature_ids: list[str] = Field(default_factory=list)
    reason: Optional[str] = None               # one short sentence shown on the summary
    changed_mind: Optional[str] = None         # owner words that took back something said earlier
    first_said: Optional[str] = None           # what the owner said before changed_mind ("You first said X, then Y")
    explained: bool = False                    # the owner explained at least once, with words found in a reply (D-308)
    build: Literal["library", "adapt", "custom", "not_possible"] = "library"
    agreed_name: Optional[str] = None
    agreed_description: Optional[str] = None
    adapt_change: Optional[str] = None
    cannot_promise: list[str] = Field(default_factory=list)
    capability_id: Optional[str] = None
    held_facts: list[str] = Field(default_factory=list)   # fact keys kept not sure while the wish is open (D-307)


class ChatTurn(BaseModel):
    """One message of the chat with the owner (forge-chatbot plan 5.4): what the owner wrote, or what FORGE said."""
    who: Literal["owner", "forge"]
    text: str
    at: Optional[datetime] = None
    quick_replies: list[str] = Field(default_factory=list)       # forge turns: the buttons shown under the message


class ClarificationState(BaseModel):
    """Working data of the Clarification Agent. No other agent reads this."""
    locale: SiteLocale = Field(default_factory=SiteLocale)   # where the business is (D-460)
    status: Literal[
        "idle", "analysing", "awaiting_answer", "drafting", "checking",
        "awaiting_confirmation", "generating_tests", "done", "failed", "out_of_scope", "cancelled", "replied",
    ] = "idle"
    detected_language: Optional[str] = None    # e.g. "en", "ur", "ur-Latn" (Roman Urdu)
    romanized: bool = False
    input_flags: list[str] = Field(default_factory=list)   # e.g. "instruction_like_text"
    is_website_request: Optional[bool] = None
    is_business: bool = True                   # a business or organisation (not a personal or event site)
    business_type: Optional[str] = None        # short label written by the agent, e.g. "bakery"
    goal: Optional[str] = None                 # one short sentence written by the agent
    audience: Optional[str] = None             # who the visitors are, when the request says so (D-222)
    style_hint: Optional[str] = None
    personality: Optional[str] = None          # theme feel the user described (agents/theming.py PERSONALITIES)
    hue_family: Optional[str] = None           # colour family the user named (agents/theming.py HUE_FAMILIES)
    brand_colour: Optional[str] = None         # '#rrggbb' the user gave, checked by code
    prefers_dark: bool = False                 # the user asked for a dark site: the theme opens in dark mode
    logo_colour: Optional[str] = None          # colour the user picked from their uploaded logo (D-163)
    screenshot_style: Optional[dict[str, Any]] = None   # {primary, background, is_dark} from a screenshot (D-164)
    reference_url: Optional[str] = None        # a website the user wants to look like (D-165)
    reference_style: Optional[dict[str, Any]] = None    # small style summary read from that site (D-166)
    theme_notice: Optional[str] = None         # plain message about a theme source that could not be used
    theme_source_tries: dict[str, int] = Field(default_factory=dict)   # per source kind, max 3 (D-169)
    pending_theme_source: Optional[dict[str, Any]] = None   # decision waiting for apply_confirmation
    baseline_hint: Optional[str] = None        # set when the user picked a baseline in question A
    requested_items: list[RequestedItem] = Field(default_factory=list)
    slots: list[Slot] = Field(default_factory=list)
    matches: list[FeatureMatch] = Field(default_factory=list)
    proposed_extras: list[ProposedExtra] = Field(default_factory=list)
    removed_feature_ids: list[str] = Field(default_factory=list)   # unticked defaults and features removed by an edit
    assumptions: list[Assumption] = Field(default_factory=list)  # kept here so redrafting the brief keeps them
    questions: list[Question] = Field(default_factory=list)
    pending_question_id: Optional[str] = None
    questions_used: int = 0
    data_choices: dict[str, str] = Field(default_factory=dict)   # answers to data questions (D-244)
    visitor_details: list[str] = Field(default_factory=list)     # details visitors must give, from the request (D-246)
    service_areas: list[str] = Field(default_factory=list)       # places the owner delivers to or serves (D-269)
    profile: list[BusinessFact] = Field(default_factory=list)    # what the owner said, with their words (Day 1; empty = old runs)
    business_words: list[str] = Field(default_factory=list)      # owner's own quotes about the business, checked (D-306)
    core_feature_id: Optional[str] = None      # the model's main feature for the site, id and words checked (D-306)
    wish_talks: list[WishTalk] = Field(default_factory=list)     # talks about wishes that may not fit (D-306; empty on Day 1)
    chat: list[ChatTurn] = Field(default_factory=list)           # the chat with the owner (chat agent, D-313; empty on the old path)
    status_steps: dict[str, list[str]] = Field(default_factory=dict)   # "orders" -> ["New", "Confirmed", ...] the owner moves a row through (D-313)
    owner_rules: list[str] = Field(default_factory=list)         # rules the owner stated, in plain words (data blocks)
    visitor_calls: list["VisitorCall"] = Field(default_factory=list)   # what visitors can do with their own record (D-326)
    promise_checks: int = 0                    # times the promise check ran before the summary (D-315)
    repairs_used: int = 0
    calls_used: int = 0                        # model calls made by this agent, checked against call_hard_cap
    risk_flags: list[str] = Field(default_factory=list)   # triggers for the model review (D-126)
    check: Optional[BriefCheck] = None
    confirmation: ConfirmationState = Field(default_factory=ConfirmationState)
    pending_edit_text: Optional[str] = None    # free-text edit waiting to be interpreted
    out_of_scope: Optional[OutOfScopeInfo] = None
    reply: Optional[ReplyInfo] = None          # set when the message was not a website request
    failure: Optional[FailureInfo] = None


# ---------------------------------------------------------------- brief
class VisitorCall(BaseModel):
    """Something visitors can do with their own record, composed in the chat from the owner's words and checked by code
    (agents/database_generator/recipes.py). It gets its own page; the engine runs the recipe. Never written by a model
    after the chat: code copies it to the brief and the plan."""
    call_id: str                               # a plain word, e.g. "track_orders": the call's name in the site's route list
    title: str                                 # the page's title, e.g. "Track your order"
    intro: str = ""                            # one line under the title
    recipe: dict[str, Any] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)     # input or field name -> the words the visitor sees
    owner_words: str = ""                      # the owner's own words, the proof it was asked for
    plain: str = ""                            # the same thing in plain words, for the summary


class BriefFeature(BaseModel):
    """A feature the site will have. Carries the catalogue featureId only; Retrieval picks components (D-116)."""
    id: str                                    # catalogue featureId, or a slug for custom items
    name: str
    description: str = ""
    priority: Priority
    source: FeatureSource
    tier: Tier = "catalogued"
    requested_item_id: Optional[str] = None
    limitation: Optional[str] = None
    adapt_note: Optional[str] = None           # the one change to the library part, agreed with the owner (D-307)
    page: Optional[str] = None                 # the page the owner wants it on; None = the planner decides (D-400)
    needs_data: bool = False                   # the part stores or reads rows (D-400)
    visitor_action: str = ""                   # what a visitor does with it, in the owner's words (D-400)


class UnsupportedItem(BaseModel):
    """Shown to the user at confirmation and never built. Comes from the unsupported list or a size limit."""
    asked: str                                 # the user's words
    capability_id: Optional[str] = None
    group: Literal["feature", "integration", "unknown", "limit"] = "unknown"
    reason: str = ""
    alternative_text: str = ""
    alternative_feature_ids: list[str] = Field(default_factory=list)
    acknowledged_by_user: bool = False


class AcceptanceTest(BaseModel):
    """
    One acceptance test written from the confirmed brief, before any code exists (D-119).
    Declarative only: no CSS selectors. Later agents must never edit tests (D-120).
    """
    test_id: str
    requirement_ref: str                       # a BriefFeature.id
    kind: Literal["happy_path", "negative", "visual"]
    ears: str                                  # "WHEN ... THE SYSTEM SHALL ..."
    given: str
    when: str
    then: str
    check: Literal["element_present", "text_present", "navigation", "form_submit", "visual_judge"]
    description: str                           # stored in TEST_CASE.description
    expected_result: str                       # stored in TEST_CASE.expected_result


class CoveredRequest(BaseModel):
    """A request that a field the site already has does (Day 3): shown to the owner in plain words, never "not included"."""
    asked: str                                 # the owner's words
    field: str                                 # "table.field" in a data recipe
    how: str                                   # what the owner does, in plain words


class HeardLine(BaseModel):
    """One request in the owner's words and what became of it (Day 4): nothing the owner asked for goes unmentioned."""
    asked: str
    status: Literal["Included", "Your choice", "Not possible", "Left out", "Added as you asked",
                    "Built specially for you"]                 # the last three: wish talks (D-308)
    detail: str = ""
    fixed_by_change: bool = False     # the owner can fix it with "Change something"; the screen says so (D-304)


class ClarifiedBrief(BaseModel):
    """The single output of the Clarification Agent. Versioned and frozen."""
    version: int = 1
    status: Literal["draft", "ready"] = "draft"   # failed runs have no brief
    baseline: Optional[str] = None             # starting template (D-134); None when no baseline fits
    business_type: Optional[str] = None
    goal: str = ""                             # a short summary written by the agent, not a copy of the prompt
    audience: str = ""                         # filled from the intake call since D-222 (was always empty, KI-09)
    content_notes: list[str] = Field(default_factory=list)   # the user's wishes about content, e.g. "show prices" (D-222)
    style_notes: list[str] = Field(default_factory=list)     # look-and-feel words the user used (D-222)
    style_reference: Optional[dict[str, Any]] = None         # what the user's reference site or screenshot looks like (D-237)
    features: list[BriefFeature] = Field(default_factory=list)
    pages: list[dict[str, Any]] = Field(default_factory=list)   # {name, sections: [feature ids]}; name may be any
    # page name, not only a catalogue page kind (D-400)
    locale: SiteLocale = Field(default_factory=SiteLocale)     # D-400
    content_needs: list[str] = Field(default_factory=list)      # keys only; advisory, the plan's content_schema is final
    theme: Optional[dict[str, Any]] = None     # chosen theme: parameters, fonts, radius, tokens (light/dark) (D-159)
    integrations: list[dict[str, str]] = Field(default_factory=list)   # SUPPORTED links and embeds only (map, video, WhatsApp)
    unsupported: list[UnsupportedItem] = Field(default_factory=list)
    assumptions: list[Assumption] = Field(default_factory=list)
    clarified_text: str = ""                   # plain-language summary built by a code template (D-117)
    test_cases: list[AcceptanceTest] = Field(default_factory=list)
    data_choices: dict[str, str] = Field(default_factory=dict)  # the owner's answers to data questions (D-244),
    # "<pattern>.<switch>" -> option value; locked for the planner. "Let FORGE decide" stores nothing.
    visitor_details: list[str] = Field(default_factory=list)  # what visitors must give, in the user's words; each
    # becomes a field in the plan's data (D-246, plan check 30)
    service_areas: list[str] = Field(default_factory=list)    # places the owner delivers to; a required choice (D-269)
    status_steps: dict[str, list[str]] = Field(default_factory=dict)   # the owner's own status steps per kind of record (D-313)
    owner_rules: list[str] = Field(default_factory=list)      # the owner's own rules; each becomes rules in the plan (check 29)
    visitor_calls: list["VisitorCall"] = Field(default_factory=list)   # what visitors can do with their own record (D-326)
    profile: list[BusinessFact] = Field(default_factory=list)  # exact copy of the clarification profile (never sent to a model)
    covered: list[CoveredRequest] = Field(default_factory=list)   # requests an existing field already does (Day 3)
    heard: list[HeardLine] = Field(default_factory=list)          # "What we heard from you", one line per request (Day 4)
    frozen_at: Optional[datetime] = None       # set at freeze, after the user confirms


# ---------------------------------------------------------------- retrieval and plan
class ComponentCandidate(BaseModel):
    component_id: str
    score: float
    feature_id: Optional[str] = None           # the brief feature this candidate was retrieved for


class RetrievalResult(BaseModel):
    candidates: list[ComponentCandidate] = Field(default_factory=list)
    scaffold_info: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------- the build plan (Planning Agent, plan v2)
# The Planning Agent's output. The model designs pages, sections, custom parts, data, API and text; code
# fills the fixed parts, derives everything that follows from them and checks the whole plan (D-202).
NeedKind = Literal["copy", "fact", "list", "image", "setting", "live", "code"]   # as in component_needs.json
FieldType = Literal["text", "long_text", "number", "money", "date", "time", "datetime", "email", "phone", "url",
                    "boolean", "choice", "image"]


class PlannedPage(BaseModel):
    page_id: str                               # "home", "booking"
    route: str                                 # "/", "/booking"; unique
    title: str
    purpose: str = ""                          # one line, for the generators and the SRS
    in_menu: bool = True
    menu_order: int = 0
    section_ids: list[str] = Field(default_factory=list)   # top to bottom


class ExtraProp(BaseModel):
    """A prop a customised component gets in addition to the library part's own (always optional in the code)."""
    name: str
    type: Literal["string", "number", "boolean", "string[]"] = "string"
    sample: Any = None                         # what the page passes, until the owner's own data replaces it


class Customise(BaseModel):
    """A section that keeps its library component but gets a per-site copy with one small change (D-284)."""
    change: str                                # the requested change, one free-text sentence
    extra_props: list[ExtraProp] = Field(default_factory=list)


class PlannedComponent(BaseModel):
    """One section of a page, or a site-wide part (page "all"): header, footer, WhatsApp button."""
    section_id: str                            # "home.hero", "all.footer"; unique
    page: str                                  # a PlannedPage.page_id, or "all"
    order: int = 0                             # position on its page, 0 = top
    role: Literal["layout", "feature", "custom"] = "feature"
    feature_id: Optional[str] = None           # the BriefFeature it serves; None for layout parts
    component_id: Optional[str] = None         # catalogue component; None when custom
    custom: bool = False
    custom_spec_id: Optional[str] = None       # -> CustomComponentSpec when custom
    settings: dict[str, Any] = Field(default_factory=dict)   # layout choices the component allows
    satisfies: list[str] = Field(default_factory=list)       # AcceptanceTest.test_id
    rationale: str = ""                        # why this component, one line
    showcase: Optional[str] = None             # written fresh by the model for this reason; the component is the fallback (D-224)
    customise: Optional[Customise] = None      # a patched copy of the library component; the component is the fallback (D-284)


class Need(BaseModel):
    """One thing a part needs to render fully. Catalogue components get theirs from component_needs.json;
    the Planning Agent writes them for each custom part, with the same kinds (D-201)."""
    name: str                                  # "stamps_for_reward"
    kind: NeedKind
    label: str = ""                            # what the owner sees in the form ("Stamps needed for a free visit")
    type: FieldType = "text"
    required: bool = True
    max_length: Optional[int] = None           # for copy and text facts
    content_key: Optional[str] = None          # catalogue content key when one fits (phone, photos...)
    item_fields: list["Need"] = Field(default_factory=list)  # for kind "list"


class CustomComponentSpec(BaseModel):
    """A part the catalogue cannot build; the frontend generator writes its code from this."""
    spec_id: str                               # "custom-loyalty-card"
    feature_id: str                            # the custom BriefFeature.id
    name: str
    page: str                                  # where it goes (custom features have no page in the brief)
    purpose: str                               # what it is for, one or two sentences
    behaviour: list[str] = Field(default_factory=list)       # what it must do, plain sentences
    needs: list[Need] = Field(default_factory=list)          # owner facts, lists, images, text it needs
    ui_notes: str = ""                         # layout hints; theme tokens only, never colours
    limitation: Optional[str] = None           # copied from BriefFeature.limitation
    satisfies: list[str] = Field(default_factory=list)
    sends: list[str] = Field(default_factory=list)           # fields it sends to the site's backend: it is a form (KI-07)
    # Its data (D-403), filled by code from the API routes that serve its section: the tables it shows live, the table
    # it sends to, and the visitor calls it runs. `own_form`: a part that sends with its own interface (a calculator,
    # a step-by-step picker) instead of the code-built form.
    own_form: bool = False
    reads: list[str] = Field(default_factory=list)
    sends_to: Optional[str] = None
    calls: list[str] = Field(default_factory=list)
    # The contract, fixed by code before any code is written (D-228): the page imports `export_name` from `file`
    # before the file exists; the writer may add files only inside the part's own folder.
    file: str = ""                             # e.g. "components/custom/custom-loyalty-card/custom-loyalty-card.tsx"
    export_name: str = ""                      # e.g. "CustomLoyaltyCard"


class ContentField(BaseModel):
    """One thing the owner gives in the business details form. Derived by code from the needs of the chosen
    components and custom parts; values never enter the state or a model (ContentRef)."""
    key: str                                   # e.g. "phone", "address", "services", "stamps_for_reward"
    label: str
    kind: Literal["fact", "list", "image"] = "fact"
    type: FieldType = "text"
    required: bool = True
    item_fields: list[Need] = Field(default_factory=list)    # for lists: what each item has
    needed_by: list[str] = Field(default_factory=list)       # section ids
    help: str = ""                             # one plain line shown under the field


class TextSlot(BaseModel):
    """A piece of website text written by the model with the pitch rules: never a fact, facts only as
    placeholders such as {business_name}."""
    slot_id: str                               # "home.hero.headline"; unique
    section_id: str
    prop: str                                  # the component input it fills ("headline")
    text: str = ""
    max_length: int
    placeholders: list[str] = Field(default_factory=list)    # content keys used in the text
    alternatives: list[str] = Field(default_factory=list)    # other candidates (hero headline)
    action_word: Optional[str] = None          # the writer's own check of `text` (D-305): its first, action word
    flagged: Optional[list[str]] = None        # ... and the claims or generic phrases it sees in it; None = no answer


# Data model v2 (D-242): what a generated site stores, chosen from fixed menus so code can compile it to SQL.
# A field type the site's data may use: the content types plus a length of time and a link to another record type.
DataFieldType = Literal["text", "long_text", "number", "money", "date", "time", "datetime", "email", "phone", "url",
                        "boolean", "choice", "image", "duration", "reference"]
RuleKind = Literal["unique_together", "no_overlap", "capacity", "within_hours", "lead_time", "max_advance",
                   "status_flow", "range", "required_if", "end_from_duration", "date_order", "computed",
                   "narrows", "copy_from_reference"]


def overlap_resources(params: dict) -> list[str]:
    """The fields a no_overlap rule keeps apart by: none (everything), one, or a combination (two rows clash only
    when they share ALL of them). `resources` (a list) wins over the older single `resource`."""
    return list(params.get("resources") or ([params["resource"]] if params.get("resource") else []))


class DataField(BaseModel):
    name: str
    type: DataFieldType
    required: bool = True
    personal: bool = False                     # personal data: consent and careful handling
    hides_row: bool = False                    # a yes/no field whose "no" hides the row from the site's lists (D-304)
    label: str = ""                            # what the owner sees ("Client phone")
    options: list[str] = Field(default_factory=list)         # allowed values of a "choice" field
    multiple: bool = False                     # several choices, or several links (a stylist does many services)
    reference: Optional[str] = None            # the record type a "reference" field links to
    on_delete: Literal["restrict", "cascade", "set_null"] = "restrict"
    unique: bool = False
    default: Optional[str] = None
    min: Optional[float] = None                # number limits
    max: Optional[float] = None
    max_length: Optional[int] = None
    locked: bool = False                       # set by the owner's answers; no model or edit may change it
    filled_by: Literal["visitor", "owner", "code"] = "visitor"   # who fills it on a submission (data blocks, step 1)


class DataRule(BaseModel):
    """One rule from the fixed menu (D-242); code turns each kind into a constraint or trigger and writes its
    plain-English sentence. `params` hold field names and numbers, checked per kind (planning check 22)."""
    rule_id: str                               # "<entity>.<kind>[.<n>]", set by code
    kind: RuleKind
    params: dict[str, Any] = Field(default_factory=dict)
    label: str = ""                            # the sentence the owner reads, written by code
    enabled: bool = True                       # the owner may turn a rule off on the review screen
    locked: bool = False                       # rules that keep links valid, or set by the owner's answers


class DataEntity(BaseModel):
    """Something the generated site stores, e.g. booking requests."""
    name: str                                  # "booking_requests"
    purpose: str = ""
    fields: list[DataField] = Field(default_factory=list)
    feature_ids: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)           # names of entities it refers to
    label: str = ""                            # "Appointments"
    role: Literal["submission", "catalogue", "setting"] = "submission"   # visitors create / owner manages / settings
    pattern: str = ""                          # the recipe it came from (components/data_patterns.json), or "custom"
    rules: list[DataRule] = Field(default_factory=list)
    sample_rows: int = 0                       # sample rows the preview gets, set by code
    public_status: str = ""                    # a submission table whose rows the public may read once status == this ("Shown")
    public_columns: list[str] = Field(default_factory=list)  # the only columns the public gets back (an allow-list)

    def not_from_visitor(self) -> set[str]:
        """Fields a visitor never sends: the status, fields the owner or code fills, and fields a rule works out."""
        return {"status"} | {f.name for f in self.fields if f.filled_by != "visitor"} | self.rule_filled()

    worked_out = not_from_visitor

    def rule_filled(self) -> set[str]:
        """Fields a rule fills on every saved row: an end worked out from a length, a value worked out from others,
        values copied from the chosen linked row."""
        out = set()
        for r in self.rules:
            if not r.enabled:
                continue
            if r.kind == "end_from_duration":
                out.add(r.params.get("end"))
            elif r.kind == "computed":
                out.add(r.params.get("target"))
            elif r.kind == "copy_from_reference":
                out |= {x.get("own") for x in r.params.get("pairs", [])}
        out.discard(None)
        return out


class ApiRoute(BaseModel):
    """The contract between the generated frontend and backend, fixed before any code is written."""
    route_id: str                              # "POST /api/bookings"
    method: Literal["GET", "POST", "PATCH", "DELETE"]
    path: str
    purpose: str = ""
    entity: Optional[str] = None               # DataEntity.name
    request_fields: list[str] = Field(default_factory=list)
    response_fields: list[str] = Field(default_factory=list)
    validation: list[str] = Field(default_factory=list)      # plain rules, e.g. "phone is required"
    used_by: list[str] = Field(default_factory=list)         # section ids
    satisfies: list[str] = Field(default_factory=list)


class FormRule(BaseModel):
    section_id: str                            # the form section
    route_id: str                              # where it posts
    required_fields: list[str] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)           # e.g. "no two bookings for the same slot"
    success_slot: Optional[str] = None         # TextSlot with the success message
    consent_required: bool = False             # set when it collects personal data
    spam_protection: bool = True


class DashboardView(BaseModel):
    """How the owner sees submissions in their FORGE project dashboard."""
    entity: str
    title: str
    columns: list[str] = Field(default_factory=list)
    statuses: list[str] = Field(default_factory=list)        # e.g. New -> Confirmed -> Done
    default_status: Optional[str] = None


class WorkTask(BaseModel):
    task_id: Literal["frontend", "backend", "database", "integration", "content_form"]
    depends_on: list[str] = Field(default_factory=list)
    skip: bool = False
    skip_reason: str = ""
    owns: list[str] = Field(default_factory=list)            # file paths or folders this task alone writes


class PlanTestLink(BaseModel):
    test_id: str                               # AcceptanceTest.test_id; tests are never changed (D-120)
    targets: list[str] = Field(default_factory=list)         # section ids and route ids that must satisfy it
    sample_input: dict[str, str] = Field(default_factory=dict)   # for form tests


class NotBuilt(BaseModel):
    asked: str
    reason: str = ""
    alternative: str = ""


class DesignDirection(BaseModel):
    """The shape of the site (D-224), chosen by the planner from fixed menus; site_template/app/direction.css maps
    every choice to CSS, so nothing here can ask for something code does not know. The theme gives the colours and
    fonts; this gives spacing, corners, type, surfaces, rhythm, images, headings, and the hero and footer layouts."""
    density: Literal["airy", "balanced", "compact"] = "balanced"
    corners: Literal["sharp", "soft", "round"] = "soft"
    type_scale: Literal["calm", "expressive"] = "calm"
    surfaces: Literal["flat", "cards", "outlined"] = "cards"
    rhythm: Literal["alternating", "continuous"] = "continuous"
    images: Literal["rounded", "square"] = "rounded"
    headings: Literal["plain", "eyebrow", "underline"] = "eyebrow"
    hero_variant: Literal["centred", "split", "full-bleed", "editorial"] = "centred"
    footer_variant: Literal["columns", "centred"] = "columns"
    chosen: bool = False                       # False: the defaults above, not a choice (the variety check flags it)


class BuildPlan(BaseModel):
    version: int = 1
    status: Literal["draft", "approved"] = "draft"
    brief_version: int = 1
    built_by: Literal["model", "code"] = "model"             # "code": no model call was needed, or the fallback
    pages: list[PlannedPage] = Field(default_factory=list)
    footer_links: list[str] = Field(default_factory=list)   # page ids
    direction: DesignDirection = Field(default_factory=DesignDirection)   # the site's shape (D-224)
    direction_preset: str = ""                 # the preset code dealt, e.g. "food-photo-led" (D-239)
    direction_changes: list[dict[str, str]] = Field(default_factory=list)  # the model's kept fit changes (D-239)
    sample_content: dict[str, Any] = Field(default_factory=dict)   # placeholders until the owner's details (D-225)
    accessibility: list[str] = Field(default_factory=list)   # rules every builder follows (D-221)
    components: list[PlannedComponent] = Field(default_factory=list)
    custom_specs: list[CustomComponentSpec] = Field(default_factory=list)
    left_out_details: list[str] = Field(default_factory=list)   # business details it does not have (no phone, D-403)
    locale: SiteLocale = Field(default_factory=SiteLocale)     # copied from the brief (D-403); see agents/site_locale.py
    theme: dict[str, Any] = Field(default_factory=dict)      # exact copy of brief.theme; never written by a model
    profile: list[BusinessFact] = Field(default_factory=list)  # exact copy of brief.profile; never written by a model
    content_schema: list[ContentField] = Field(default_factory=list)  # drives the business details form
    texts: list[TextSlot] = Field(default_factory=list)
    data_entities: list[DataEntity] = Field(default_factory=list)
    data_recipes: list[dict[str, Any]] = Field(default_factory=list)  # D-242: the recipes used, with their final
    # switch values ({pattern, switches, names, labels, feature_ids}); code re-expands them after an edit
    data_problems: list[str] = Field(default_factory=list)   # recipe choices code could not use (check 29)
    visitor_calls: list[VisitorCall] = Field(default_factory=list)   # copied from the brief; each has its own page (D-326)
    api_routes: list[ApiRoute] = Field(default_factory=list)
    form_rules: list[FormRule] = Field(default_factory=list)
    dashboard_views: list[DashboardView] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    execution_order: list[WorkTask] = Field(default_factory=list)
    test_map: list[PlanTestLink] = Field(default_factory=list)
    not_built: list[NotBuilt] = Field(default_factory=list)
    assumptions: list[Assumption] = Field(default_factory=list)
    merged_forms: dict[str, str] = Field(default_factory=dict)   # custom feature -> the ready form it was folded into (D-481)
    approved_at: Optional[datetime] = None


class PlanningState(BaseModel):
    """Working data of the Planning Agent. No other agent reads this."""
    spent_before_usd: float = 0.0              # what the run had spent when planning started (D-216)
    status: Literal["idle", "drafting", "checking", "writing_text", "awaiting_approval", "changing", "done",
                    "failed", "cancelled"] = "idle"
    calls_used: int = 0                        # model calls, checked against the planning limits
    fix_rounds_used: int = 0
    edits_used: int = 0
    text_rewrites_used: int = 0
    issues: list[str] = Field(default_factory=list)          # from the last check
    start_direction: Optional[dict[str, Any]] = None         # dealt by code once per site, reused by re-plans (D-239)
    site_design: Optional[dict[str, Any]] = None             # model output of the site design call, as fixed
    data_design: Optional[dict[str, Any]] = None             # model output of the data and API call
    prewritten_texts: Optional[dict[str, Any]] = None        # texts written while the data call ran (D-404)
    before_change: Optional[dict[str, Any]] = None           # designs and plan before a user change, to undo it
    before_fix: Optional[dict[str, Any]] = None              # designs, plan and issues before a fix round
    pending_change: Optional[str] = None                     # the user's change, waiting to be applied
    notice: Optional[str] = None                             # plain message for the approval screen
    refused_change: Optional[str] = None                     # the change that was undone, shown back to edit (D-263)
    data_base: Optional[list[dict[str, Any]]] = None          # record types as planned, before the owner's edits
    data_edits: list[dict[str, Any]] = Field(default_factory=list)   # the owner's kept edits, replayed (D-244)
    failure: Optional[FailureInfo] = None


# ---------------------------------------------------------------- content (business details)
class ContentRef(BaseModel):
    """
    Status only. The values (phone, address, hours, handles) live in the content
    store table in the database, not in the graph state or its checkpoints, and
    are never sent to a model. The form writes to the database, and the content
    merge node reads the values from there when both the build and the form are ready.
    """
    store_id: Optional[str] = None
    form_status: Literal["not_shown", "shown", "partial", "submitted"] = "not_shown"
    filled_keys: list[str] = Field(default_factory=list)
    skipped_keys: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- artifacts
class FileRef(BaseModel):
    """One entry of the manifest: the file itself is in the file store, never in the state (D-234)."""
    path: str                                  # path inside the site, e.g. "app/page.tsx"
    sha256: str
    kind: Literal["frontend", "backend", "database", "integration", "scaffold", "other"]
    written_by: Literal["code", "model"] = "code"


class PartOutcome(BaseModel):
    """How one part made for this site ended (D-309, conversational-fit plan 2.8): a custom part or a customised library
    part, built or not finished, with a plain reason and what shows instead. Shown to the owner on the build result."""
    name: str
    kind: Literal["custom", "adapted"]
    built: bool
    reason: str = ""                           # plain words, no file names or error codes; empty when built


class AgentArtifacts(BaseModel):
    agent: Literal["frontend", "backend", "database", "integration"]
    status: Literal["pending", "running", "done", "failed"] = "pending"
    attempt: int = 0
    files: list[FileRef] = Field(default_factory=list)
    parts: list[PartOutcome] = Field(default_factory=list)   # frontend only: custom and customised parts (D-309)


# ---------------------------------------------------------------- verification
class CheckResult(BaseModel):
    check: str
    passed: bool
    detail: Optional[str] = None


class Diagnosis(BaseModel):
    target_agent: Literal["frontend", "backend", "database", "integration"]
    summary: str
    attempt: int


class VerificationState(BaseModel):
    builds: Optional[bool] = None
    results: list[CheckResult] = Field(default_factory=list)
    diagnoses: list[Diagnosis] = Field(default_factory=list)
    correction_attempts: int = 0


# ---------------------------------------------------------------- publication and documents
class PublicationState(BaseModel):
    approved_by_user: bool = False
    status: Literal["not_started", "submitted", "published", "failed"] = "not_started"
    url: Optional[str] = None
    provider: Optional[str] = None
    error: Optional[str] = None


class DocumentsState(BaseModel):
    """References to the ER diagram and the SRS, generated by code from the plan and schema."""
    er_diagram_ref: Optional[str] = None
    srs_ref: Optional[str] = None


# ---------------------------------------------------------------- control
class Limits(BaseModel):
    """Every bound in one place. The Orchestrator enforces them, not the prompts."""
    max_questions: int = 4                     # PLACEHOLDER, one question per screen (D-104)
    max_reasks_per_slot: int = 1               # design choice: a slot is asked at most twice
    max_repairs: int = 1                       # design choice
    call_hard_cap: int = 10                    # PLACEHOLDER; one call is always reserved for test generation
    max_confirmation_edits: int = 2            # PLACEHOLDER, set from config
    max_custom_features: int = 8               # custom parts per site (D-135, raised by D-400); no page or test cap (D-212)
    max_variant_sections: int = 3              # library components the model may patch for this site (D-284)
    max_showcase_sections: int = 2             # sections the model may write fresh for creative reasons (D-224)
    max_extras_shown: int = 3                  # PLACEHOLDER (D-131)
    max_agent_retries: int = 2                 # PLACEHOLDER, set from config
    max_correction_attempts: int = 3           # PLACEHOLDER, set from config
    max_plan_fix_rounds: int = 2               # plan v2: model fix rounds after the code checks
    max_plan_edits: int = 5                    # changes the user may make on the plan summary (raised by D-400)
    max_text_rewrites: int = 1                 # rewrite round for website text that fails the pitch rules
    max_data_entities: int = 12                # size caps on the generated backend (plan v2 §4; raised by D-242)
    max_api_routes: int = 16
    max_fields_per_entity: int = 25            # D-242: keeps forms usable
    max_rules_per_entity: int = 10
    max_custom_entities: int = 6               # record types the model adds outside the recipes (raised by D-400)
    max_data_questions: int = 3                # kind-F questions, inside max_questions (D-244)
    max_data_edits: int = 15                   # structured edits on the review screen, no model call (D-244)
    max_wish_followups: int = 2                # follow-up questions per wish talk, inside max_questions (D-306)
    wish_talk: bool = True                     # False: wishes take the old path exactly (D-306; nothing reads it on Day 1)
    chat_agent: bool = False                   # read by nothing in the clarification since D-458: the chat is the only path
    model_promise_check: bool = False          # True: a model call also reads the chat before the summary (D-466); code always checks
    max_chat_steps: int = 8                    # tool steps per owner message
    max_chat_messages: int = 40                # owner messages per chat, the first request included (the contract's
    # "max_owner_messages"; raised by D-400)
    max_promise_checks: int = 2                # promise checks before the summary; later findings are shown as "please check"
    max_run_cost_usd: float = 1.00             # PLACEHOLDER: spending cap per run, checked before each call (D-216)


class ErrorRecord(BaseModel):
    stage: str
    agent: Optional[str] = None
    message: str
    recoverable: bool = True
    at: datetime


# Raise when a change to the state or the graph means runs saved by older code can no longer be continued.
# 2: typed BuildPlan and the planning slice (D-202).
# 3: brief locale, feature page/data fields, fact labels, larger limits (D-400).
# 4: the clarification is chat only; a run paused at an old fixed question cannot continue (D-458, Plan B).
STATE_VERSION = 4


class RunConfig(BaseModel):
    """
    Snapshot of configuration taken when the run starts, written once by the
    Orchestrator and never changed. It makes a run reproducible (which models,
    which limits, which catalogue) and stops any agent from editing its own limits.
    """
    limits: Limits = Field(default_factory=Limits)
    preview: bool = False                       # start the live preview while the site is built (D-240)
    build_gate: bool = False                    # type-check and build the site after writing it (D-240)
    database: bool = False                      # gate and provision the site's own schema (D-243)
    state_version: int = STATE_VERSION          # code version that started the run; checked before a resume
    model_per_task: dict[str, str] = Field(default_factory=dict)   # task -> "provider/model"
    catalogue_version: Optional[str] = None     # which feature catalogue and component catalogue were used
    catalogue_hash: Optional[str] = None
    unsupported_list_hash: Optional[str] = None
    baselines_hash: Optional[str] = None
    embedding_model: Optional[str] = None
    prompt_versions: dict[str, str] = Field(default_factory=dict)  # node -> prompt version
    roman_urdu_enabled: bool = False            # experimental flag
    benchmark_run_id: Optional[str] = None


class ControlState(BaseModel):
    stage: Stage = Stage.CLARIFYING     # coarse stage; the one source of truth for routing
    retry_counts: dict[str, int] = Field(default_factory=dict)   # per agent
    failed: bool = False
    failure_reason: Optional[str] = None   # plain-language reason shown to the user


# ---------------------------------------------------------------- usage
class UsageSummary(BaseModel):
    """
    Running totals only. The per-call records (agent, model, tokens, latency,
    cost, token source) are written by the LLM gateway straight to the database
    (the LLM calls table), not appended to the state. Appending every call would
    make each checkpoint grow with the length of the run.
    """
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    unknown_token_calls: int = 0        # calls where the provider gave no token count
    total_latency_ms: int = 0
    estimated_cost_usd: float = 0.0


# ---------------------------------------------------------------- reducers
def merge_dict(old: dict, new: dict) -> dict:
    """Parallel branches write different keys, so merge them."""
    return {**(old or {}), **(new or {})}


def budget_left(state, spent_before_usd: float = 0.0) -> float:
    """What the run may still spend. `usage` is the run's total in the Orchestrator and Clarification, but only
    Planning's own calls inside the planning subgraph (it does not receive the run total, FX-01), so Planning
    passes what was spent before it started. Calls inside one step are added after the step, so a step can pass
    the cap by its own calls. shortcut: at most one step's calls over the cap; track per call if that matters."""
    usage = state.get("usage")
    spent = spent_before_usd + (usage.estimated_cost_usd if usage else 0.0)
    return state["run_config"].limits.max_run_cost_usd - spent


def sum_usage(old: Optional[UsageSummary], new: Optional[UsageSummary]) -> UsageSummary:
    """Each node returns the usage of its own calls as a delta. Deltas are added."""
    old = old or UsageSummary()
    if new is None:
        return old
    return UsageSummary(
        calls=old.calls + new.calls,
        prompt_tokens=old.prompt_tokens + new.prompt_tokens,
        completion_tokens=old.completion_tokens + new.completion_tokens,
        unknown_token_calls=old.unknown_token_calls + new.unknown_token_calls,
        total_latency_ms=old.total_latency_ms + new.total_latency_ms,
        estimated_cost_usd=old.estimated_cost_usd + new.estimated_cost_usd,
    )


# ---------------------------------------------------------------- the graph state
class GraphState(TypedDict, total=False):
    request: RequestInfo
    run_config: RunConfig                                          # written once
    clarification: ClarificationState
    brief: Optional[ClarifiedBrief]                                # current version
    retrieval: Optional[RetrievalResult]
    plan: Optional[BuildPlan]
    planning: PlanningState                                        # the Planning Agent's working data
    content: ContentRef                                            # status only, values in the database
    artifacts: Annotated[dict[str, AgentArtifacts], merge_dict]    # keyed by agent
    verification: VerificationState
    publication: PublicationState
    documents: DocumentsState
    control: ControlState
    usage: Annotated[UsageSummary, sum_usage]                      # totals; details go to the database
    errors: Annotated[list[ErrorRecord], operator.add]


# ---------------------------------------------------------------- ownership and views
SLICE_OWNER = {
    "request": "orchestrator (once)",
    "run_config": "orchestrator (once)",
    "clarification": "clarification",
    "brief": "clarification",
    "retrieval": "context_retrieval",
    "plan": "planning",
    "planning": "planning",
    "content": "content_form node (status only)",
    "artifacts": "frontend | backend | database | integration (one key each)",
    "verification": "review_test_debug",
    "publication": "publication service",
    "documents": "documentation service",
    "control": "orchestrator join and routing nodes only, never a parallel branch",
    "usage": "every node returns its own delta",
    "errors": "any node (append only)",
}

# Slices an agent may read. Plan sections are cut by plan_section() below.
AGENT_READS = {
    "clarification": ["request", "clarification", "run_config"],
    "context_retrieval": ["brief"],
    "planning": ["brief", "retrieval", "planning", "run_config"],
    "frontend": ["plan"],
    "backend": ["plan"],
    "database": ["plan"],
    "integration": ["plan", "artifacts"],
    "content_form": ["plan", "content"],
    # An LLM-based agent never receives business detail values. Review/Test/Debug
    # gets only the content status, and tests run on sample data.
    "review_test_debug": ["brief", "plan", "artifacts", "content", "verification"],
    "orchestrator": list(SLICE_OWNER),
}

_PLAN_PARTS = {
    "frontend": ["pages", "footer_links", "components", "custom_specs", "theme", "content_schema", "texts",
                 "api_routes", "form_rules"],
    "backend": ["data_entities", "api_routes", "form_rules", "dependencies"],
    "database": ["data_entities"],
    "content_form": ["content_schema"],
}


def plan_section(plan: Optional[BuildPlan], agent: str) -> Optional[dict[str, Any]]:
    """Only the part of the build plan that a generator needs, to keep prompts small."""
    if plan is None or agent not in _PLAN_PARTS:
        return None
    full = plan.model_dump()
    return {k: full[k] for k in _PLAN_PARTS[agent]}


def view_for(agent: str, state: GraphState) -> dict[str, Any]:
    """Return only the slices an agent is allowed to read."""
    view = {k: state.get(k) for k in AGENT_READS[agent] if k in state}
    if agent in _PLAN_PARTS:
        view["plan"] = plan_section(state.get("plan"), agent)
    return view


# ---------------------------------------------------------------- the freeze gate
def can_freeze(state: GraphState) -> tuple[bool, list[str]]:
    """
    The only way a brief becomes final. Returns (ok, reasons). The freeze node must call this
    and route to FAILED or back to the loop when it returns False.
    A missing check, an unresolved requested item, a pending extra or a recorded failure all block it.
    """
    reasons: list[str] = []
    c: ClarificationState = state.get("clarification") or ClarificationState()
    brief: Optional[ClarifiedBrief] = state.get("brief")
    if c.failure is not None:
        reasons.append(f"clarification failed in node '{c.failure.node}': {c.failure.message}")
    if brief is None:
        reasons.append("no brief was produced")
    if c.check is None:
        reasons.append("the brief was not checked (C5 did not run)")
    elif not c.check.passed:
        reasons.append("the brief check failed: " + "; ".join(c.check.issues or ["no detail"]))
    unresolved = [i.text for i in c.requested_items if i.resolution == "unresolved"]
    if unresolved:
        reasons.append("requested items with no resolution: " + ", ".join(unresolved))
    pending = [e.name for e in c.proposed_extras if e.status == "pending"]
    if pending:
        reasons.append("proposed extras still waiting for the user: " + ", ".join(pending))
    if c.confirmation.decision != "confirm":
        reasons.append("the user has not confirmed the brief")
    if brief is not None and brief.unsupported and not c.confirmation.limits_notice_shown:
        reasons.append("unsupported items exist but the limits notice was not shown")
    if brief is not None and not brief.test_cases:
        reasons.append("no acceptance tests were generated")
    for slot in c.slots:
        if slot.importance == "blocking" and slot.status != "answered":
            reasons.append(f"blocking slot '{slot.name}' was not answered")
    return (not reasons), reasons


def initial_state(
    request: RequestInfo,
    config: Optional[RunConfig] = None,
    seed_brief: Optional[ClarifiedBrief] = None,
    seed_plan: Optional[BuildPlan] = None,
) -> GraphState:
    """
    A revision is a NEW run (new request id and thread, parent_request_id set),
    seeded with the previous brief and plan loaded from the database. History of
    earlier versions stays in the database, not in the state.
    """
    return GraphState(
        request=request,
        run_config=config or RunConfig(),
        clarification=ClarificationState(),
        brief=seed_brief,
        retrieval=None,
        plan=seed_plan,
        planning=PlanningState(),
        content=ContentRef(),
        artifacts={},
        verification=VerificationState(),
        publication=PublicationState(),
        documents=DocumentsState(),
        control=ControlState(),
        usage=UsageSummary(),
        errors=[],
    )


# ---------------------------------------------------------------- checkpoint serialisation
def msgpack_allowlist() -> list[tuple[str, str]]:
    """
    (module, class) pairs for every model and enum in this file, for LangGraph's
    JsonPlusSerializer(allowed_msgpack_modules=...). Needed so checkpoints keep loading
    when LangGraph blocks unregistered types.

        from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
        serde = JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())
        checkpointer = SqliteSaver(conn, serde=serde)    # or MemorySaver(serde=serde)
    """
    mod = sys.modules[__name__]
    return [
        (__name__, name)
        for name, obj in vars(mod).items()
        if inspect.isclass(obj) and obj.__module__ == __name__
        and (issubclass(obj, BaseModel) or issubclass(obj, enum.Enum))
    ]


# ---------------------------------------------------------------- changes from version 2
# Found by running the version 2 results of the 15 test inputs against this design, and by
# adding the new catalogue (featureId, inclusion, notFor) and the unsupported list.
# 1. Failure is now representable: ClarificationState.failure, status "failed", and can_freeze().
#    The test run reported failed runs as ready_for_planning with stand-in features.
# 2. Added RequestedItem. Every thing the user asked for must resolve to a feature, a custom item,
#    an unsupported item or an explicit drop. This is what the coverage check (C5) compares against.
# 3. Added ProposedExtra (pending, accepted, rejected). Extras are not in the brief until accepted.
#    Version 2 had no place to hold them.
# 4. Added BriefCheck and ConfirmationState, so the C5 result and the C6 decision are in the state.
# 5. brief.unsupported is a typed UnsupportedItem (capability_id, group feature or integration, reason,
#    alternative components) instead of dict[str, str]. brief.integrations now means supported
#    links and embeds only.
# 6. FeatureMatch and BriefFeature carry requested_item_id, evidence, component_hint_ids and limitation
#    (for the "partial" tier in the unsupported list). ComponentCandidate carries feature_id.
# 7. FeatureSource: removed "assumed_accepted" (could mean "added silently"); added "user_delegated".
# 8. Language detection moved out of RequestInfo (which only the Orchestrator writes) into
#    clarification.detected_language and romanized. RequestInfo.language is the interface language.
# 9. RunConfig now records catalogue_version and hashes, embedding_model, prompt_versions and the
#    Roman Urdu flag, so benchmark runs can be reproduced after the catalogue changes.
# 10. Limits: added max_questions_per_round, call budgets for clear and vague requests, and
#     max_confirmation_edits. calls_used is counted in the clarification slice.
# 11. brief.goal is a summary written by the agent. The raw prompt is not copied into the brief or
#     the retrieval query. input_flags records instruction-like text in the prompt.
# 12. Added msgpack_allowlist() for checkpoint serialisation, and a warning that nodes with interrupt()
#     re-run from the top on resume.


# ---------------------------------------------------------------- changes from version 3 (2026-10-17)
# Clarification Agent v6 (design: FORGE_Clarification_Agent_Plan_v6, decisions D-101 - D-140).
# 1. Stage: added OUT_OF_SCOPE and CANCELLED. ESCALATED was removed earlier (D-005).
# 2. Slot is the fixed checklist (purpose, visitor_actions, style); importance is set by code (D-102).
# 3. RequestedItem carries the model's candidates (feature, alternative, capability), is_core and
#    retracted; code checks every id (D-113). New resolutions: "ambiguous" and "noted".
# 4. Question has kind A-E, typed options, multi-select and the answer (D-104, D-105).
# 5. FailureInfo has a category (understanding, missing_info, system) and a plain message (D-121).
# 6. ClarifiedBrief: baseline (D-134), business_type, clarified_text (D-117), test_cases (D-119).
#    component_hint_ids removed from FeatureMatch and BriefFeature (D-116). preset replaced by baseline.
# 7. FeatureSource: added baseline_default (D-139).
# 8. Limits: max_questions, max_reasks_per_slot, call_hard_cap, max_pages, max_extras_shown,
#    max_test_cases replace the round and budget fields (D-104, D-135).
# 9. can_freeze(): also requires acceptance tests and answered blocking slots.


# ---------------------------------------------------------------- changes for the Planning Agent (2026-11, D-202)
# 1. BuildPlan is typed: PlannedPage, PlannedComponent (section id, order, role, feature and tests it serves),
#    CustomComponentSpec with its own Needs, ContentField (kind, type, item fields), TextSlot (website text),
#    DataEntity, ApiRoute, FormRule, DashboardView, WorkTask (dependency graph), PlanTestLink, NotBuilt.
#    db_schema_ref was replaced by data_entities; pages and api_routes are no longer plain dicts.
# 2. Need has the same kinds as components/component_needs.json, so custom parts ask the owner for what they
#    need exactly like catalogue components (D-201).
# 3. Added the planning working slice (PlanningState) and its read rights; plan views now give each generator
#    and the business details form only its part of the plan.
# 4. Limits: max_plan_fix_rounds, max_plan_edits, max_text_rewrites, max_data_entities, max_api_routes.
# 5. STATE_VERSION 2: runs saved with the old plan format are not resumed.


# ---------------------------------------------------------------- Phase 0 fixes (2026-11-13)
# 1. Limits: max_pages and max_test_cases removed; every in-scope page and test is built (D-212).
#    Saved runs still load: pydantic ignores the two old fields.
# 2. Limits.max_run_cost_usd; UsageSummary.estimated_cost_usd is now filled by the gateway (D-216);
#    PlanningState.spent_before_usd, set by the retrieval step. New fields with defaults: saved runs still load.
# 3. Phase 2: ClarificationState.audience; ClarifiedBrief.content_notes and style_notes, audience now filled (D-222);
#    BuildPlan.accessibility (D-221). New fields with defaults: saved runs still load.


# ---------------------------------------------------------------- forge-next Phase 0, the shared contract (2026-12-10, D-400)
# 1. ClarifiedBrief.locale (SiteLocale: country_code, currency, time_zone, language) replaces the hard-coded locale.
# 2. BriefFeature: page, needs_data, visitor_action. BusinessFact: label; its key may be any snake_case string.
# 3. ClarifiedBrief.pages[].name may be any page name, not only a catalogue page kind.
# 4. ConfirmationState.decision accepts "theme_source" (the confirmation already sent it).
# 5. Limits: max_custom_features 8, max_custom_entities 6, max_plan_edits 5, max_chat_messages 40.
# 6. STATE_VERSION 3: runs saved before this change are not resumed.
