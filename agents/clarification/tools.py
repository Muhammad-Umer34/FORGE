"""
The tools of the clarification chat agent (forge-chatbot plan 5.4, 5.5, D-313).

The agent talks; these functions are the only way it changes anything. Each one checks its input in code and either
saves it to the draft (the ClarificationState) or refuses with a plain reason the agent reads and acts on. The brief is
always drawn from the draft by brief.py, never from chat text, so only what a tool saved can be built.

Rules every changing tool follows:
- `owner_words` must really appear in the owner's messages (grounding.evidence_found, the same check as the first
  reading), so the agent cannot invent a wish;
- ids must exist in the catalogue, the recipes or the theme lists;
- nothing is added that matches a "cannot" entry of the capability sheet, unless it is that entry's own alternative;
- the size limits are the ones in Limits.

No business type, wish or feature is named in this file: look-ups score the catalogue and the sheet by the words they
share with the question (rarer words count more), and everything else reads the catalogue and the recipes.
"""
import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Literal, Optional

from pydantic import BaseModel, Field

from agents import theming
from agents.catalogue import Catalogue
from agents.clarification.policy import owner_reason
from agents.clarification import brief as briefs
from agents.clarification import grounding, profile, slots, wish
from agents.clarification.grounding import evidence_found
from agents.clarification.schemas import NO_VISITOR_ACTION, VISITOR_ACTION_FEATURES, IntakeFact
from agents.fallback_log import tool_logged
from agents.gateway import ToolResult, ToolSpec
from agents.planning import data_patterns
from agents.state import (Assumption, ClarificationState, ClarifiedBrief, Limits, ReplyInfo, RequestedItem, WishFit,
                          WishTalk)

MAX_REPLY_WORDS = 120
MAX_QUICK_REPLIES = 4
MAX_ASSUMPTIONS = 8
MAX_STATUS_STEPS = 8
MAX_VISITOR_CALLS = 5
END_KINDS = ("off_topic", "two_businesses", "account_action")
LOOK_UPS = ("find_features", "feature_details", "check_limit")      # progress notes: "Checking: ..."
NOT_SHOWN = ("view_draft", "set_language", "note_assumption")
_TOKEN = re.compile(r"[a-z0-9]+")


# ---------------------------------------------------------------- arguments (the model's schema and first check)
class FindFeatures(BaseModel):
    need: str = Field(description="What the owner wants, in a few plain words (not a business type).")


class FeatureDetails(BaseModel):
    feature_id: str = Field(description="A feature id from find_features.")


class CheckLimit(BaseModel):
    need: str = Field(description="The thing the owner wants that may be outside the library: payments, tracking, an "
                                  "app, a login, a special part. Call this before saying yes or no to it.")


class ViewDraft(BaseModel):
    pass


class SetBusiness(BaseModel):
    business_type: str = Field(description="Short label for the business, in a few words.")
    goal: str = Field(description="One short sentence: what the site is for.")
    owner_words: str = Field(description="Exact words from the owner that show what the business or site is.")
    audience: Optional[str] = Field(default=None, description="Who the visitors are, only if the owner said.")
    is_business: bool = Field(default=True, description="False for a personal or event site.")


class SetStyle(BaseModel):
    owner_words: str = Field(description="Exact words from the owner about how the site should look.")
    style_hint: Optional[str] = Field(default=None, description="One short line about the look the owner described.")
    personality: Optional[str] = Field(default=None, description="One of: " + ", ".join(theming.PERSONALITIES))
    hue_family: Optional[str] = Field(default=None, description="One of: " + ", ".join(theming.HUE_FAMILIES))
    brand_colour: Optional[str] = Field(default=None, description="A #rrggbb colour, only if the owner wrote it.")
    prefers_dark: Optional[bool] = Field(default=None, description="True if the owner asked for a dark site.")


class SetLanguage(BaseModel):
    code: str = Field(description="The owner's language: en, ur, or ur-Latn for Urdu written in English letters.")


class AddFeature(BaseModel):
    feature_id: str = Field(description="A real feature id from find_features.")
    owner_words: str = Field(description="Exact words from the owner for this one thing (not the whole message).")
    reason: str = Field(description="One short line: why this feature answers what the owner asked.")


class RemoveFeature(BaseModel):
    feature_id: str
    owner_words: str = Field(description="Exact words from the owner asking to leave it out.")


class AdaptFeature(BaseModel):
    feature_id: str = Field(description="A feature already on the site.")
    change: str = Field(description="The one change to make to that feature, in a plain sentence.")
    owner_words: str


class AddCustomPart(BaseModel):
    name: str = Field(description="Short name of the part.")
    what_it_does: str = Field(description="What the part does for the visitor, in one or two plain sentences.")
    cannot_promise: list[str] = Field(default_factory=list, description="What it will not do, said to the owner.")
    owner_words: str
    page: str = ""                 # D-458: kept as data for the planner, not only in the prose
    visitor_action: str = ""
    needs_data: bool = False
    second_form: bool = False


class RecordFact(BaseModel):
    key: str = Field(description="One key from the fact keys list in your instructions.")
    value: str
    owner_words: str = Field(description="Exact words from the owner that show it.")
    certain: bool = Field(default=True, description="False if the owner only hinted at it.")
    name: Optional[str] = Field(default=None, description="item_price and item_minutes: the item's name as written.")
    number: Optional[float] = Field(default=None, description="item_price: the price as a plain number; item_minutes: minutes.")
    day: Optional[str] = Field(default=None, description="open_hours: the day.")
    opens: Optional[str] = Field(default=None, description="open_hours: HH:MM in 24 hours.")
    closes: Optional[str] = Field(default=None, description="open_hours: HH:MM in 24 hours.")
    closed: bool = Field(default=False, description="open_hours: true when closed that day.")


class SetVisitorDetails(BaseModel):
    details: list[str] = Field(description="What visitors must tell the owner (for example a name, a date, an address).")
    owner_words: str


class SetServiceAreas(BaseModel):
    areas: list[str] = Field(description="Places the owner delivers to or serves, as the owner wrote them.")
    owner_words: str


class NoVisitorActions(BaseModel):
    owner_words: str = Field(description="Exact words from the owner showing visitors only read the site.")


class SetDataChoice(BaseModel):
    recipe_switch: str = Field(description="'recipe.switch' from feature_details, for example the one it lists.")
    value: str = Field(description="One of the options feature_details lists for that choice.")
    owner_words: str = Field(default="", description="Exact words from the owner; empty only when forge_decides is true.")
    forge_decides: bool = Field(default=False, description="True when the owner asked FORGE to decide; saved as an assumption.")


class SetStatusSteps(BaseModel):
    table: str = Field(description="The record type from feature_details, for example the one that lists status steps.")
    steps: list[str] = Field(description="The steps the owner moves a row through, in order, starting with the first status.")
    owner_words: str
    proposed: bool = Field(default=False, description="True when some step names are FORGE's suggestion that the owner accepted.")


class CallInput(BaseModel):
    name: str = Field(description="A plain lower-case word for what the visitor types, for example phone.")
    match: str = Field(description="'code' for the code the visitor was given after sending, or the column of the record the typed "
                                   "value must equal (a phone or email column the visitor gave).")


class AddVisitorCall(BaseModel):
    title: str = Field(description="The page's title in the owner's words, for example 'Track your order'.")
    intro: str = Field(default="", description="One short line under the title.")
    table: str = Field(description="The record type from feature_details whose rows visitors reach (their own order, booking, request).")
    op: Literal["find", "list", "set"] = Field(description="find: show one record of theirs. list: show all of theirs. set: change one "
                                                           "field of one record to a fixed choice (for example cancel).")
    inputs: list[CallInput] = Field(description="What the visitor types to prove the record is theirs: at least one phone or email "
                                                "they gave. find and set need two (usually the code and the phone).")
    returns: list[str] = Field(description="Columns shown back, never personal ones. 'code' and 'created_at' are allowed too.")
    set_field: str = Field(default="", description="For set: the choice column to change, usually status.")
    set_to: str = Field(default="", description="For set: the option to change it to, from the column's own options.")
    owner_words: str


class RemoveVisitorCall(BaseModel):
    title: str = Field(description="The title of the visitor call the owner no longer wants.")
    owner_words: str


class NoteNotIncluded(BaseModel):
    capability_id: Optional[str] = Field(default=None, description="The id from check_limit; empty for an outside service not on the list.")
    asked: str = Field(description="What the owner asked for, in a few words.")
    owner_words: str
    offer_taken: bool = Field(default=False, description="True when the owner accepted the closest alternative.")
    is_core: bool = Field(default=False, description="True when this was the main purpose of the site.")
    reason: str = Field(default="", description="Why FORGE cannot do it, one plain sentence, the same as you told the owner. Always give it: the summary shows this, not the list entry's wording.")
    alternative: str = Field(default="", description="The closest thing FORGE can do, one plain sentence, as you told the owner. Empty if none.")


class NoteAssumption(BaseModel):
    text: str = Field(description="What you decided for the owner.")
    reason: str = Field(description="Why.")


class AskOwner(BaseModel):
    message: str = Field(description=f"What the owner reads: plain text, at most {MAX_REPLY_WORDS} words, in their language.")
    quick_replies: list[str] = Field(default_factory=list, description=f"Up to {MAX_QUICK_REPLIES} short answers shown as buttons.")


class ShowSummary(BaseModel):
    pass


class EndNotAWebsite(BaseModel):
    kind: str = Field(description="One of: " + ", ".join(END_KINDS))
    message: str = Field(description="What the owner reads, plain text.")


# ---------------------------------------------------------------- small helpers
_NEGATIONS = re.compile(r"\b(no|not|don'?t|do not|without|never|instead of)\b", re.IGNORECASE)


def _declined(words: str) -> bool:
    """The owner says they do not want the thing ("No online payment, pay at the door") (D-471)."""
    return bool(_NEGATIONS.search(words or ""))


def _line(text: str | None, limit: int) -> str:
    """One plain line, cut at `limit`; text that holds tags is not plain and is dropped."""
    clean = " ".join((text or "").split())[:limit]
    return "" if "<" in clean else clean


def _tokens(text: str) -> set[str]:
    return {t[:-1] if len(t) > 3 and t.endswith("s") else t for t in _TOKEN.findall(text.lower()) if len(t) > 2}


def _ranked(query: str, documents: dict[str, str], top: int) -> list[str]:
    """Ids of the documents that share the most words with the query. A word in many documents counts for less."""
    docs = {k: _tokens(v) for k, v in documents.items()}
    frequency = Counter(t for tokens in docs.values() for t in tokens)
    wanted = _tokens(query)
    scores = {k: sum(math.log((len(docs) + 1) / (frequency[t] + 0.5)) for t in wanted & tokens) for k, tokens in docs.items()}
    return [k for k, s in sorted(scores.items(), key=lambda kv: -kv[1]) if s > 0][:top]


@dataclass
class Outbox:
    """What the owner reads after the turn: the message and its buttons."""
    message: str
    quick_replies: list[str] = field(default_factory=list)


def _collects(feature_id: str) -> bool:
    """True when a ready part is a form that saves what visitors send (a recipe gives it a submission record type)."""
    return any(feature_id in p["features"] and any(e.get("role") == "submission" for e in p["entities"])
               for p in data_patterns.load().values())


def _status_tables() -> dict[str, dict]:
    """Record types an owner moves rows through, from the recipes: name -> {recipe, start, options}."""
    out: dict[str, dict] = {}
    for recipe in data_patterns.load().values():
        for entity in recipe["entities"]:
            for f in entity["fields"]:
                if f["name"] == "status" and f.get("options"):
                    # a recipe may have one status field per way of working (orders: delivery or pickup): keep them all
                    t = out.setdefault(entity["name"], {"recipe": recipe["id"], "label": entity["label"],
                                                        "start": f.get("default") or f["options"][0], "options": [], "variants": []})
                    t["options"] = list(dict.fromkeys(t["options"] + list(f["options"])))
                    t["variants"].append(list(f["options"]))
    return out


# ---------------------------------------------------------------- the seven tools the model sees (D-342)
# One flat object per tool: a `kind` from a fixed list plus optional fields. Each kind is checked by the old per-job
# method above, so every check stays; only the model's view is smaller. No union schemas: OpenAI refuses a tool whose
# parameters are not one object, and the Sonnet fallback refuses oneOf at the top.
FACT_EXTRA_KINDS = ("count", "service_area", "visitor_detail")
MAX_COUNT = 10_000
MAX_OWNER_RULES = 8
MAX_FREE_FACTS = 12


class LookUp(BaseModel):
    kind: Literal["features", "feature", "limit", "draft"] = Field(
        description="features: ready parts that fit a need. feature: details of one ready part (what it already has, "
                    "its choices and steps); call it before recording a change to that part. limit: can FORGE do this "
                    "(every site has it, partly, not possible). draft: what is saved.")
    need: str = Field(default="", description="features and limit: what the owner wants, in a few plain words.")
    feature_id: str = Field(default="", description="feature: a ready part's id.")


class SaveBusiness(BaseModel):
    owner_words: str = Field(description="Exact words from the owner for what you save.")
    what: str = Field(default="", description="What the business is, a few words.")
    goal: str = Field(default="", description="What the site is for, one short sentence.")
    audience: Optional[str] = Field(default=None, description="Who the visitors are, only if the owner said.")
    is_business: bool = Field(default=True, description="False for a personal or event site.")
    visitors_only_read: bool = Field(default=False, description="True when visitors only read the site: nothing to order, book or send.")
    style_hint: Optional[str] = Field(default=None, description="One short line about the look the owner described.")
    personality: Optional[str] = Field(default=None, description="One of: " + ", ".join(theming.PERSONALITIES))
    hue_family: Optional[str] = Field(default=None, description="One of: " + ", ".join(theming.HUE_FAMILIES))
    brand_colour: Optional[str] = Field(default=None, description="A #rrggbb colour, only if the owner wrote it.")
    prefers_dark: Optional[bool] = Field(default=None, description="True if the owner asked for a dark site.")
    country_code: str = Field(default="", description="Dialling code digits of the business's country, e.g. 44, only if the owner's words show the country.")
    currency: str = Field(default="", description="Symbol or code shown before prices, e.g. £ or Rs., only if known from the owner's words.")
    time_zone: str = Field(default="", description="IANA time zone of the business, e.g. Europe/London, only if known.")
    language: str = Field(default="", description="The site's language code, e.g. en, only if the owner asked for another.")


class AddPart(BaseModel):
    kind: Literal["library", "custom", "visitor_lookup"] = Field(
        description="library: a ready part by id. custom: a small new part no ready part covers. visitor_lookup: a page "
                    "where visitors track, list or cancel their own order, booking or request.")
    owner_words: str = Field(description="Exact words from the owner for this one thing.")
    feature_id: str = Field(default="", description="library: the ready part's id.")
    change: str = Field(default="", description="library: one small agreed change, in a plain sentence. Empty if none.")
    reason: str = Field(default="", description="library: why this part answers the owner, one short line.")
    name: str = Field(default="", description="custom: short name of the part.")
    shows: str = Field(default="", description="custom: what the part shows.")
    visitor_action: str = Field(default="", description="custom: who uses it and what happens when they do.")
    page: str = Field(default="", description="custom: the page it goes on (any name, e.g. Home, Courses, Fees).")
    needs_data: bool = Field(default=False, description="custom: True when it saves what visitors send or shows saved items "
                                                         "(a quiz that emails results, a list the owner updates).")
    cannot_promise: list[str] = Field(default_factory=list, description="custom: what it will not do, as told to the owner.")
    second_form: bool = Field(default=False, description="custom: True only when the owner asked for a separate form beside "
                                                         "a ready part that already takes the same thing.")
    title: str = Field(default="", description="visitor_lookup: the page title in the owner's words, e.g. 'Track your order'.")
    intro: str = Field(default="", description="visitor_lookup: one short line under the title.")
    table: str = Field(default="", description="visitor_lookup: the record type from look_up(feature) visitors reach.")
    op: str = Field(default="", description="visitor_lookup: find (one of theirs), list (all of theirs) or set (change one field, e.g. cancel).")
    inputs: list[CallInput] = Field(default_factory=list, description="visitor_lookup: what the visitor types to prove it is theirs.")
    returns: list[str] = Field(default_factory=list, description="visitor_lookup: columns shown back, never personal ones.")
    set_field: str = Field(default="", description="visitor_lookup with set: the choice column to change.")
    set_to: str = Field(default="", description="visitor_lookup with set: the option to change it to.")


class RemovePart(BaseModel):
    id: str = Field(description="A ready part's id, a custom part's name, or the title of a visitor page.")
    owner_words: str = Field(description="Exact words from the owner asking to take it off.")


class Record(BaseModel):
    kind: Literal["fact", "choice", "steps", "rule"] = Field(
        description="fact: one thing the owner told you (a FACT KEY). choice: the answer to a ready part's data choice. "
                    "steps: the steps an order, booking or request moves through on the dashboard. rule: a rule about "
                    "what visitors send or pick (no two bookings with the same car and slot, a fee worked out from others, "
                    "only cars of the chosen branch).")
    owner_words: str = Field(default="", description="Exact words from the owner; empty only for a choice FORGE decides.")
    key: str = Field(default="", description="fact: a key from FACT KEYS, or your own short snake_case key for anything else.")
    label: str = Field(default="", description="fact with your own key: what it means in plain words, e.g. 'Parking'.")
    value: str = Field(default="", description="fact: the value. count: the number. choice: one of the options.")
    unit: str = Field(default="", description="fact count: what is counted, plural, e.g. branches.")
    sizes: str = Field(default="", description="fact count: the id of the ready part on the site whose list it sizes, or empty.")
    certain: bool = Field(default=True, description="fact: False if the owner only hinted at it.")
    name: Optional[str] = Field(default=None, description="item_price, item_minutes: the item's name.")
    number: Optional[float] = Field(default=None, description="item_price: the price as a plain number; item_minutes: minutes.")
    day: Optional[str] = Field(default=None, description="open_hours: the day.")
    opens: Optional[str] = Field(default=None, description="open_hours: HH:MM.")
    closes: Optional[str] = Field(default=None, description="open_hours: HH:MM.")
    closed: bool = Field(default=False, description="open_hours: true when closed that day.")
    recipe_switch: str = Field(default="", description="choice: 'recipe.switch' from look_up(feature).")
    forge_decides: bool = Field(default=False, description="choice: True when the owner left it to FORGE.")
    table: str = Field(default="", description="steps: the record type from look_up(feature).")
    steps: list[str] = Field(default_factory=list, description="steps: in order, starting with the first status.")
    proposed: bool = Field(default=False, description="steps: True when some names are FORGE's, accepted by the owner.")
    rule: str = Field(default="", description="rule: the rule in one plain sentence, e.g. 'An instructor or a car is booked once per slot'.")


class Flag(BaseModel):
    kind: Literal["not_included", "assumption"] = Field(
        description="not_included: the owner was told FORGE cannot do it. assumption: a default you chose.")
    text: str = Field(description="not_included: what the owner asked for, a few words. assumption: what you decided.")
    reason: str = Field(description="Why, one plain sentence, as you told the owner.")
    owner_words: str = Field(default="", description="not_included: exact words from the owner. Not needed for an assumption.")
    capability_id: Optional[str] = Field(default=None, description="not_included: the id from look_up(limit), if any.")
    alternative: str = Field(default="", description="not_included: the closest thing FORGE can do, as told to the owner.")
    offer_taken: bool = Field(default=False, description="not_included: True when the owner took the alternative.")
    is_core: bool = Field(default=False, description="not_included: True when it was the main purpose of the site.")


class Reply(BaseModel):
    kind: Literal["wait", "summary", "end"] = Field(
        description="wait: ask the owner and wait. summary: open the summary screen (code checks first). end: the chat is "
                    "not about a website.")
    message: str = Field(default="", description=f"wait: what the owner reads, plain English, at most {MAX_REPLY_WORDS} words.")
    buttons: list[str] = Field(default_factory=list, description=f"wait: up to {MAX_QUICK_REPLIES} short answers shown as buttons.")
    closing: str = Field(default="", description="summary or end: one short line the owner reads.")
    end_kind: str = Field(default="", description="end: one of " + ", ".join(END_KINDS))


PUBLIC_TOOLS = ("look_up", "save_business", "add_part", "remove_part", "record", "flag", "reply")


class _SevenTools:
    """Mixed into Toolbox: the seven tools, each sending its kind to the old per-job method."""

    def look_up(self, a: LookUp) -> ToolResult:
        if a.kind == "draft":
            return self.view_draft(ViewDraft())
        if a.kind == "feature":
            return self.feature_details(FeatureDetails(feature_id=a.feature_id)) if a.feature_id else \
                self._no("kind feature needs feature_id.")
        if not a.need.strip():
            return self._no(f"kind {a.kind} needs need: the owner's wish in a few words.")
        return (self.find_features(FindFeatures(need=a.need)) if a.kind == "features"
                else self.check_limit(CheckLimit(need=a.need)))

    def save_business(self, a: SaveBusiness) -> ToolResult:
        if not self._said(a.owner_words):
            return self._not_said()
        done: list[str] = []
        if a.what or a.goal:
            done.append(self.set_business(SetBusiness(business_type=a.what, goal=a.goal, owner_words=a.owner_words,
                                                      audience=a.audience, is_business=a.is_business)).content)
        if any(v is not None for v in (a.style_hint, a.personality, a.hue_family, a.brand_colour, a.prefers_dark)):
            done.append(self.set_style(SetStyle(owner_words=a.owner_words, style_hint=a.style_hint, personality=a.personality,
                                                hue_family=a.hue_family, brand_colour=a.brand_colour,
                                                prefers_dark=a.prefers_dark)).content)
        if a.visitors_only_read:
            done.append(self.no_visitor_actions(NoVisitorActions(owner_words=a.owner_words)).content)
        if any((a.country_code, a.currency, a.time_zone, a.language)):
            done.append(self._locale(a))
        if not done:
            return self._no("nothing to save: give what and goal, a look, visitors_only_read, or where the business is.")
        return ToolResult(" ".join(done))

    def _locale(self, a: SaveBusiness) -> str:
        """Where the business is (D-460): country code, currency, time zone, language. Each value is checked; a bad one is
        named and the others are still saved."""
        from zoneinfo import ZoneInfo
        loc, bad = self.c.locale, []
        if a.country_code:
            digits = a.country_code.strip().lstrip("+")
            if digits.isdigit() and 1 <= len(digits) <= 3:
                loc.country_code = digits
            else:
                bad.append("country_code must be 1 to 3 digits")
        if a.currency:
            cur = _line(a.currency, 6)
            if cur and not any(ch.isdigit() for ch in cur):
                loc.currency = cur
            else:
                bad.append("currency must be a short symbol or code")
        if a.time_zone:
            try:
                ZoneInfo(a.time_zone.strip())
                loc.time_zone = a.time_zone.strip()
            except Exception:
                bad.append("time_zone must be an IANA name such as Europe/London")
        if a.language:
            if re.fullmatch(r"[a-z]{2,3}(-[A-Za-z]{2,4})?", a.language.strip()):
                loc.language = a.language.strip()
            else:
                bad.append("language must look like en or ur")
        return "Saved where the business is." + (" Not saved: " + "; ".join(bad) + "." if bad else "")

    def add_part(self, a: AddPart) -> ToolResult:
        if a.kind == "library":
            if not a.feature_id:
                return self._no("kind library needs feature_id.")
            added = self.add_feature(AddFeature(feature_id=a.feature_id, owner_words=a.owner_words, reason=a.reason or a.change))
            if added.content.startswith("Not saved") or not a.change.strip():
                return added
            return ToolResult(added.content + " " + self.adapt_feature(
                AdaptFeature(feature_id=a.feature_id, change=a.change, owner_words=a.owner_words)).content)
        if a.kind == "custom":
            missing = [n for n in ("name", "shows", "visitor_action", "page") if not getattr(a, n).strip()]
            if missing:
                return self._no(f"kind custom needs {', '.join(missing)}. Ask the owner until each is clear.")
            what = f"Shows {a.shows.rstrip('.')}. {a.visitor_action.rstrip('.')}."
            return self.add_custom_part(AddCustomPart(name=a.name, what_it_does=what, cannot_promise=a.cannot_promise,
                                                      owner_words=a.owner_words, page=a.page, visitor_action=a.visitor_action,
                                                      needs_data=a.needs_data, second_form=a.second_form))
        if a.op not in ("find", "list", "set"):
            return self._no("kind visitor_lookup needs op: find, list or set.")
        return self.add_visitor_call(AddVisitorCall(title=a.title, intro=a.intro, table=a.table, op=a.op, inputs=a.inputs,
                                                    returns=a.returns, set_field=a.set_field, set_to=a.set_to,
                                                    owner_words=a.owner_words))

    def remove_part(self, a: RemovePart) -> ToolResult:
        if a.id in self.cat.features:
            return self.remove_feature(RemoveFeature(feature_id=a.id, owner_words=a.owner_words))
        wanted = a.id.strip().lower()
        custom = next((i for i in grounding.custom_items(self.c)
                       if wanted in {(i.fit.agreed_name or "").lower() if i.fit else "", i.text.lower()}), None)
        if custom is not None:                                         # KI-13: a custom part can be taken off too
            if not self._said(a.owner_words):
                return self._not_said()
            custom.resolution = "dropped_by_user"
            return ToolResult(f"Saved: the custom part '{custom.fit.agreed_name if custom.fit else custom.text}' is off the site.")
        return self.remove_visitor_call(RemoveVisitorCall(title=a.id, owner_words=a.owner_words))

    def record(self, a: Record) -> ToolResult:
        if a.kind == "choice":
            return self.set_data_choice(SetDataChoice(recipe_switch=a.recipe_switch, value=a.value,
                                                      owner_words=a.owner_words, forge_decides=a.forge_decides))
        if a.kind == "rule":
            return self._rule(a)
        if a.kind == "steps":
            return self.set_status_steps(SetStatusSteps(table=a.table, steps=a.steps, owner_words=a.owner_words,
                                                        proposed=a.proposed))
        if a.key == "service_area":
            return self.set_service_areas(SetServiceAreas(areas=[a.value], owner_words=a.owner_words))
        if a.key == "visitor_detail":
            return self.set_visitor_details(SetVisitorDetails(details=[a.value], owner_words=a.owner_words))
        if a.key == "count":
            return self._count(a)
        if a.key not in profile.FACT_KEYS:
            return self._free_fact(a)
        return self.record_fact(RecordFact(key=a.key, value=a.value, owner_words=a.owner_words, certain=a.certain,
                                           name=a.name, number=a.number, day=a.day, opens=a.opens, closes=a.closes,
                                           closed=a.closed))

    def _free_fact(self, a: Record) -> ToolResult:
        """A fact outside the known keys (D-462): any snake_case key with a plain label, kept for the planner and the
        business details form. The known keys keep their own checks."""
        if not self._said(a.owner_words):
            return self._not_said()
        key = _line(a.key, 40).lower()
        label, value = _line(a.label, 60), _line(a.value, 200)
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", key):
            return self._no("key must be short snake_case, e.g. parking or wheelchair_access.")
        if not label or not value:
            return self._no("a fact with your own key needs label (what it means) and value.")
        if sum(1 for p in self.c.profile if p.key not in profile.FACT_KEYS) >= MAX_FREE_FACTS and \
                not any(p.key == key for p in self.c.profile):
            return self._no(f"at most {MAX_FREE_FACTS} facts of your own can be saved; keep the ones the site needs.")
        fact = profile.BusinessFact(key=key, label=label, value=value, owner_words=_line(a.owner_words, 80),
                                    source="said" if self._said_first(a.owner_words) else "answered", sure=a.certain)
        self.c.profile = [p for p in self.c.profile if p.key != key] + [fact]
        return ToolResult(f"Saved: {label} = {value}.")

    def _rule(self, a: Record) -> ToolResult:
        """A rule the owner stated (data blocks): the planner turns each into rules from its menu, or says why not."""
        if not self._said(a.owner_words):
            return self._not_said()
        text = _line(a.rule, 160)
        if not text:
            return self._no("a rule needs rule = the rule in one plain sentence.")
        if text in self.c.owner_rules:
            return ToolResult("Already saved.")
        if len(self.c.owner_rules) >= MAX_OWNER_RULES:
            return self._no(f"at most {MAX_OWNER_RULES} rules can be saved.")
        self.c.owner_rules.append(text)
        return ToolResult(f"Saved the rule: {text}")

    def _count(self, a: Record) -> ToolResult:
        """A counted fact (D-342): a number, a unit, and the ready part whose list it sizes."""
        from agents.planning.content_schema import load_needs
        if not self._said(a.owner_words):
            return self._not_said()
        unit = _line(a.unit, 40).lower()
        if unit in profile.FACT_KEYS:          # "2 branches" is the typed fact: one fact, one summary line, not two
            return self.record_fact(RecordFact(key=unit, value=a.value, owner_words=a.owner_words, certain=a.certain))
        if not a.value.strip().isdigit() or not 1 <= int(a.value) <= MAX_COUNT or not unit:
            return self._no(f"a count needs value = a whole number from 1 to {MAX_COUNT} and a unit (what is counted).")
        if a.sizes:
            f = self.cat.features.get(a.sizes)
            needs = load_needs()
            if f is None or a.sizes not in self._on_site():
                return self._no(f"sizes must be the id of a ready part on the site; {a.sizes} is not. Leave it empty if no list depends on it.")
            if not any(n["kind"] == "list" for cid in f.component_ids for n in needs.get(cid, {}).get("needs", [])):
                return self._no(f"{f.name} has no list to size. Leave sizes empty.")
        fact = profile.BusinessFact(key="count", value=str(int(a.value)), owner_words=_line(a.owner_words, 80),
                                    source="said" if self._said_first(a.owner_words) else "answered", sure=a.certain,
                                    unit=unit, sizes=a.sizes)
        self.c.profile = [p for p in self.c.profile if not (p.key == "count" and p.unit == unit)] + [fact]
        return ToolResult(f"Saved: {fact.value} {unit}" + (f", sizing {self.cat.features[a.sizes].name}." if a.sizes else "."))

    def flag(self, a: Flag) -> ToolResult:
        if a.kind == "assumption":
            return self.note_assumption(NoteAssumption(text=a.text, reason=a.reason))
        return self.note_not_included(NoteNotIncluded(capability_id=a.capability_id, asked=a.text, owner_words=a.owner_words,
                                                      offer_taken=a.offer_taken, is_core=a.is_core, reason=a.reason,
                                                      alternative=a.alternative))

    def reply(self, a: Reply) -> ToolResult:
        if self._step_aware and self._refused_in_step and a.kind != "end":   # D-467: a tool in this step was not saved
            reasons, self._refused_in_step = self._refused_in_step, []
            return self._no("reply waits: a tool in this step was not saved (" + "; ".join(r[:160] for r in reasons[:3])
                            + "). Fix the call or tell the owner, then reply.")
        if a.kind == "wait":
            return self.ask_owner(AskOwner(message=a.message, quick_replies=a.buttons))
        if a.kind == "end":
            return self.end_not_a_website(EndNotAWebsite(kind=a.end_kind, message=a.closing or a.message))
        result = self.show_summary(ShowSummary())
        if result.ends_turn:
            self.summary_line = _line(a.closing, 300)
        return result


# ---------------------------------------------------------------- the toolbox
class Toolbox(_SevenTools):
    """The tools for one chat. `request_text` is the owner's first message; later owner messages are read from
    `c.chat`. After a turn the node reads `outbox` (the message to show), `brief` (set when the summary is ready) and
    `reply` (set when the chat ended without a website)."""

    def __init__(self, c: ClarificationState, cat: Catalogue, limits: Limits, request_text: str,
                 promise_check: Callable[[ClarificationState, ClarifiedBrief], list[str]] | None = None):
        self.c, self.cat, self.limits, self.request_text = c, cat, limits, request_text
        self.promise_check = promise_check          # Day 5: what FORGE said yes to in chat and did not save
        self.notify: Callable[[str], None] | None = None   # Day 6: a short plain line for the screen's "FORGE is checking"
        self.outbox: Outbox | None = None
        self.brief: ClarifiedBrief | None = None
        self.summary_line = ""                      # reply(summary): the line shown with the summary (D-342)
        self._refused_in_step: list[str] = []       # D-467: refusals the model has not seen yet, cleared by reply
        self._step_aware = False                    # True once the agent loop reports its steps (new_step)
        self._tools: dict[str, tuple[str, type[BaseModel], Callable]] = {}
        for name, args, text, fn in (
            ("find_features", FindFeatures, "Library features whose description fits a need, with what each does.", self.find_features),
            ("feature_details", FeatureDetails, "What one feature shows, what visitors fill in, and the data choices and status steps it has.", self.feature_details),
            ("check_limit", CheckLimit, "Look a need up on the capability sheet: what FORGE already gives every site, what it can only half do, and what it cannot do. Call before you tell the owner yes or no about anything that is not a library feature.", self.check_limit),
            ("view_draft", ViewDraft, "The draft as it stands: what is saved and what is still missing.", self.view_draft),
            ("set_business", SetBusiness, "Save what the business is and what the site is for.", self.set_business),
            ("set_style", SetStyle, "Save how the owner wants the site to look.", self.set_style),
            ("set_language", SetLanguage, "Save the owner's language.", self.set_language),
            ("add_feature", AddFeature, "Put a library feature on the site.", self.add_feature),
            ("remove_feature", RemoveFeature, "Take a feature off the site because the owner asked.", self.remove_feature),
            ("adapt_feature", AdaptFeature, "Record one agreed change to a library feature.", self.adapt_feature),
            ("add_custom_part", AddCustomPart, "Add a small custom part for something no library feature does and the sheet allows.", self.add_custom_part),
            ("record_fact", RecordFact, "Save one fact the owner told you about the business (key, value, their words).", self.record_fact),
            ("set_visitor_details", SetVisitorDetails, "Save what visitors must tell the owner.", self.set_visitor_details),
            ("set_service_areas", SetServiceAreas, "Save the places the owner delivers to or serves.", self.set_service_areas),
            ("no_visitor_actions", NoVisitorActions, "The owner wants visitors only to read the site: nothing to order, book or send.", self.no_visitor_actions),
            ("set_data_choice", SetDataChoice, "Save the owner's answer to a data choice a feature has (from feature_details).", self.set_data_choice),
            ("set_status_steps", SetStatusSteps, "Save the steps the owner moves orders, bookings or requests through on their dashboard.", self.set_status_steps),
            ("add_visitor_call", AddVisitorCall, "Let visitors look up or change their own order, booking or request (track it, cancel it, list theirs) on a page of its own. Code checks it; refused when a stranger could browse or personal data would show.", self.add_visitor_call),
            ("remove_visitor_call", RemoveVisitorCall, "Take a visitor call off the site because the owner asked.", self.remove_visitor_call),
            ("note_not_included", NoteNotIncluded, "The owner asked for something FORGE cannot do and was told so: save it so the summary shows it once.", self.note_not_included),
            ("note_assumption", NoteAssumption, "Save something you decided for the owner, so the summary shows it to check.", self.note_assumption),
            ("ask_owner", AskOwner, "Say something to the owner and wait for the answer. Ends your turn.", self.ask_owner),
            ("show_summary", ShowSummary, "Open the summary screen when nothing important is left. Code checks the draft first.", self.show_summary),
            ("end_not_a_website", EndNotAWebsite, "End the chat when it is not about a website and nothing about the site is known.", self.end_not_a_website),
        ):
            self._tools[name] = (text, args, fn)
        for name, args, text, fn in (                 # the seven the model sees (D-342); the ones above stay for code and tests
            ("look_up", LookUp, "Read only. Find ready parts for a need, see one part's details, check whether FORGE can do something, or see the draft.", self.look_up),
            ("save_business", SaveBusiness, "Save what the business is, what the site is for, who visits, the look, or that visitors only read the site.", self.save_business),
            ("add_part", AddPart, "Put a part on the site: a ready part (with an optional small change), a small custom part, or a page where visitors look up their own order or booking.", self.add_part),
            ("remove_part", RemovePart, "Take a ready part or a visitor page off the site because the owner asked.", self.remove_part),
            ("record", Record, "Save a detail the planner needs: a fact (a FACT KEY, a count, a place served, what visitors must give), the answer to a data choice, or the order or booking steps.", self.record),
            ("flag", Flag, "Save something the owner was told FORGE cannot do, or a default you chose. Both show on the summary.", self.flag),
            ("reply", Reply, "Talk to the owner and end your turn: ask and wait, open the summary, or end a chat that is not about a website. Always alone in its step.", self.reply),
        ):
            self._tools[name] = (text, args, fn)

    # ---- running
    def new_step(self, _n: int) -> None:
        """A new model step: refusals of earlier steps were read by the model, so they no longer hold reply back."""
        self._refused_in_step, self._step_aware = [], True

    def specs(self) -> list[ToolSpec]:
        return [ToolSpec(name=n, description=d, args=a) for n, (d, a, _) in self._tools.items() if n in PUBLIC_TOOLS]

    def run(self, name: str, args: BaseModel) -> ToolResult:
        """The gateway's `run_tool`. A refusal is a normal answer the agent reads; every call is logged."""
        result = self._tools[name][2](args)
        tool_logged(name, not result.content.startswith("Not saved"), args.model_dump_json(exclude_none=True), result.content)
        if name != "reply" and name in PUBLIC_TOOLS and result.content.startswith("Not saved"):
            self._refused_in_step.append(result.content.removeprefix("Not saved: "))
        if self.notify and (note := self._note(name, args, result)):
            self.notify(note)
        return result

    @staticmethod
    def _note(name: str, args: BaseModel, result: ToolResult) -> str | None:
        """The line the owner sees while the agent works. It says what was looked up or what was saved, never what
        FORGE concluded: the agent's own message says that."""
        if name in LOOK_UPS or (name == "look_up" and getattr(args, "kind", "") != "draft"):
            return f"Checking: {_line(getattr(args, 'need', None) or getattr(args, 'feature_id', ''), 80)}"
        if name in NOT_SHOWN or (name == "flag" and getattr(args, "kind", "") == "assumption") or not result.content.startswith("Saved"):
            return None
        return _line(result.content, 120)

    # ---- shared checks
    @property
    def owner_text(self) -> str:
        return "\n".join([self.request_text] + [t.text for t in self.c.chat if t.who == "owner"])

    def _said(self, words: str) -> bool:
        return bool(words.strip()) and evidence_found(words, self.owner_text)

    def _source(self, words: str) -> str:
        return "user_stated" if evidence_found(words, self.request_text) else "user_confirmed"

    @staticmethod
    def _no(reason: str) -> ToolResult:
        return ToolResult(f"Not saved: {reason}")

    def _not_said(self) -> ToolResult:
        return self._no("owner_words must be words the owner really wrote, copied exactly. Quote the owner's own message "
                        "for this one thing, or ask the owner first.")

    def _cannot(self, text: str):
        """The sheet's "cannot" entry that the text asks for, or None (the same checks as the wish talk, KI-68)."""
        from agents.planning.checks import forbidden_capability     # here: planning imports this package
        cap_id = grounding._phrase_capability(text, self.cat) or forbidden_capability(text, self.cat)
        return self.cat.impossible_capabilities().get(cap_id) if cap_id else None   # D-461: custom_ok never refuses

    def _cannot_text(self, cap) -> str:
        features = [self.cat.features[f].name + f" ({f})" for f in cap.alternative_feature_ids if f in self.cat.features]
        offer = f" What FORGE can do instead: {cap.alternative_text}" if cap.alternative_text else ""
        return (f"{cap.capability_id} is on the cannot list. {owner_reason(cap.reason)}{offer}"
                + (f" Closest features: {', '.join(features)}." if features else ""))

    def _on_site(self) -> set[str]:
        return {fid for fid, _ in grounding.site_feature_ids(self.c, self.cat)}

    # ---- look-ups
    def find_features(self, a: FindFeatures) -> ToolResult:
        docs = {f.feature_id: " ".join([f.name, *f.user_phrases, *(self.cat.components[cid].description for cid in f.component_ids)])
                for f in self.cat.features.values() if f.inclusion != "always"}
        found = _ranked(a.need, docs, 5)
        if not found:
            return ToolResult("No ready part fits those words. Try look_up(limit), other words, or a custom part.")
        lines = []
        for fid in found:
            f = self.cat.features[fid]
            does = " ".join(dict.fromkeys(self.cat.components[cid].description.strip() for cid in f.component_ids))
            lines.append(f"- {fid}: {f.name}. {does}")
        return ToolResult("\n".join(lines))

    def feature_details(self, a: FeatureDetails) -> ToolResult:
        f = self.cat.features.get(a.feature_id)
        if f is None:
            return ToolResult(f"There is no feature {a.feature_id}. Use an id from look_up(features).")
        does = " ".join(dict.fromkeys(self.cat.components[cid].description.strip() for cid in f.component_ids))
        lines = [f"{f.feature_id}: {f.name}. {does}", f"Owner provides: {', '.join(f.content_needs) or 'nothing'}.",
                 f"Page: {f.main_page or 'every page'}."]
        for rid in data_patterns.recipes_for(f.feature_id, self.c.business_type)[:1]:
            recipe = data_patterns.load()[rid]
            lines.append("The data choices below change this form and win over the text above (for example a date the "
                         "text calls required is not asked when orders start right away).")
            for s in recipe["switches"]:
                options = ", ".join(f"{o['value']} ({o['label']})" for o in s["options"])
                lines.append(f"Data choice {rid}.{s['id']}: {s.get('question', s['id'])} Options: {options}."
                             + self._applies(rid, recipe, s["id"]))
            for e in recipe["entities"]:
                steps = _status_tables().get(e["name"])
                if steps:
                    lines.append(f"Status steps for table {e['name']} ({e['label']}): unless the owner names their own, a row moves "
                                 f"through {' or '.join(', '.join(v) for v in steps['variants'])} (first: {steps['start']}). "
                                 "Change them with record(kind=steps); the dashboard builds exactly the steps saved.")
        return ToolResult("\n".join(lines))

    def _applies(self, rid: str, recipe: dict, switch_id: str) -> str:
        """When a choice only matters under other choices (its value is used only by rules or fields with a `when`), say
        so, and whether it applies to the choices saved now: a model told "notice: 2 hours" with no condition reads it as
        a rule for every order (D-338)."""
        uses = [x for x in recipe.get("rules", []) + [f for e in recipe["entities"] for f in e["fields"]]
                if f"${switch_id}" in json.dumps(x.get("params", x))]
        conds = [x.get("when") for x in uses]
        if not uses or not all(conds):
            return ""
        saved = {k.partition(".")[2]: v for k, v in self.c.data_choices.items() if k.startswith(rid + ".")}

        def holds(when: dict) -> bool | None:
            got = [saved.get(k) for k in when]
            if None in got:
                return None
            return all(v in (w if isinstance(w, list) else [w]) for v, w in zip(got, when.values()))
        text = " or ".join(", ".join(f"{k} = {'/'.join(v) if isinstance(v, list) else v}" for k, v in w.items()) for w in conds)
        state = [holds(w) for w in conds]
        now = (" It does NOT apply to this site now; never mention it to the owner." if all(x is False for x in state)
               else " It applies now." if any(state) else "")
        return f" Only used when {text}.{now}"

    def check_limit(self, a: CheckLimit) -> ToolResult:
        cat = self.cat
        exact = grounding._phrase_capability(a.need, cat)
        docs = {f"can:{p.provided_id}": f"{p.name} {p.what}" for p in cat.provided.values()}
        docs |= {f"half:{h.halfway_id}": f"{h.need} {h.offer}" for h in cat.halfway}
        docs |= {f"cannot:{k}": f"{' '.join(c.phrases)} {c.reason} {c.alternative_text}" for k, c in cat.capabilities.items()}
        keys = ([f"cannot:{exact}"] if exact else []) + [k for k in _ranked(a.need, docs, 3) if k != f"cannot:{exact}"]
        if not keys:
            return ToolResult("Nothing on the sheet matches. If look_up(features) has no match either, build it as a custom "
                              "part with add_part(kind=custom).")
        lines = []
        for key in keys[:3]:
            kind, _, ident = key.partition(":")
            if kind == "can":
                p = cat.provided[ident]
                lines.append(f"CAN DO ({p.provided_id}): {p.name}. {p.what}" + ("" if p.covers else " (information only; not a feature to build)"))
            elif kind == "half":
                h = next(x for x in cat.halfway if x.halfway_id == ident)
                lines.append(f"HALFWAY ({h.halfway_id}): FORGE cannot {h.need}. It can: {h.offer}")
            elif cat.capabilities[ident].kind == "custom_ok":                  # D-461
                lines.append(f"CUSTOM PART ({ident}): not a ready part, but FORGE builds it as a custom part. Add it with "
                             "add_part(kind=custom) once the owner has said what it shows and where it goes.")
            else:
                lines.append("CANNOT: " + self._cannot_text(cat.capabilities[ident]) + (" [exact match]" if ident == exact else ""))
        return ToolResult("\n".join(lines))

    def view_draft(self, a: ViewDraft) -> ToolResult:
        c, cat = self.c, self.cat
        lines = [f"Business: {c.business_type or 'not saved'}. Goal: {c.goal or 'not saved'}.",
                 f"Purpose saved: {slots.get_slot(c, 'purpose').status == 'answered'}. "
                 f"What visitors do: {slots.get_slot(c, 'visitor_actions').status}."]
        site = [f"{cat.features[fid].name} ({fid})" for fid, _ in grounding.site_feature_ids(c, cat) if fid in cat.features]
        lines.append("On the site: " + (", ".join(site) or "nothing yet") + ".")
        custom = [i for i in grounding.custom_items(c)]
        if custom:
            lines.append("Custom parts: " + ", ".join(i.fit.agreed_name or i.text if i.fit else i.text for i in custom) + ".")
        told = [f"{i.text} ({i.resolved_to or 'outside service'})" for i in c.requested_items if i.resolution == "unsupported"]
        if told:
            lines.append("Told not included: " + ", ".join(told) + ".")
        if c.profile:
            lines.append("Facts: " + "; ".join(f"{f.key}={f.value}" + ("" if f.sure else " (not sure)") for f in c.profile) + ".")
        if c.data_choices:
            lines.append("Data choices: " + "; ".join(f"{k}={v}" for k, v in c.data_choices.items()) + ".")
        if c.owner_rules:
            lines.append("Owner rules: " + "; ".join(c.owner_rules) + ".")
        if c.status_steps:
            lines.append("Status steps: " + "; ".join(f"{k}: {' > '.join(v)}" for k, v in c.status_steps.items()) + ".")
        if c.visitor_calls:
            lines.append("Visitor pages: " + "; ".join(f"{v.title} ({v.plain})" for v in c.visitor_calls))
        if c.visitor_details:
            lines.append("Visitors tell: " + ", ".join(c.visitor_details) + ".")
        if c.service_areas:
            lines.append("Areas: " + ", ".join(c.service_areas) + ".")
        if c.assumptions:
            lines.append("Assumptions: " + "; ".join(a.text for a in c.assumptions) + ".")
        return ToolResult("\n".join(lines))

    # ---- changes
    def set_business(self, a: SetBusiness) -> ToolResult:
        if not self._said(a.owner_words):
            return self._not_said()
        kind, goal = _line(a.business_type, 60), _line(a.goal, 200)
        if not kind or not goal:
            return self._no("business_type and goal must be short plain text.")
        c = self.c
        c.business_type, c.goal, c.is_business, c.is_website_request = kind, goal, a.is_business, True
        c.audience = _line(a.audience, 120) or c.audience
        slot = slots.get_slot(c, "purpose")
        slot.status, slot.values, slot.source = "answered", [kind], self._source(a.owner_words)
        return ToolResult(f"Saved: {kind}. {goal}")

    def set_style(self, a: SetStyle) -> ToolResult:
        if not self._said(a.owner_words):
            return self._not_said()
        c, notes = self.c, []
        if a.personality:
            if a.personality in theming.PERSONALITIES:
                c.personality = a.personality
            else:
                notes.append(f"personality must be one of {', '.join(theming.PERSONALITIES)}")
        if a.hue_family:
            if a.hue_family in theming.HUE_FAMILIES:
                c.hue_family = a.hue_family
            else:
                notes.append(f"hue_family must be one of {', '.join(theming.HUE_FAMILIES)}")
        if a.brand_colour:
            colour = theming.normalise_hex(a.brand_colour)
            if colour and colour == theming.find_hex(self.owner_text):
                c.brand_colour = colour
            else:
                notes.append("brand_colour must be a #rrggbb colour the owner wrote")
        if a.prefers_dark is not None:
            c.prefers_dark = a.prefers_dark
        if a.style_hint and (hint := _line(a.style_hint, 200)):
            c.style_hint = hint
        style = slots.get_slot(c, "style")
        style.status, style.source = "answered", self._source(a.owner_words)
        style.values = [v for v in (c.personality, c.hue_family, c.brand_colour) if v] or [c.style_hint or "stated"]
        return ToolResult("Saved the look." + (" Not saved: " + "; ".join(notes) + "." if notes else ""))

    def set_language(self, a: SetLanguage) -> ToolResult:
        if not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z]{2,4})?", a.code):
            return self._no("the code must look like en, ur or ur-Latn.")
        self.c.detected_language, self.c.romanized = a.code, a.code.endswith("-Latn")
        return ToolResult(f"Saved language {a.code}.")

    def add_feature(self, a: AddFeature) -> ToolResult:
        f = self.cat.features.get(a.feature_id)
        if f is None:
            return self._no(f"{a.feature_id} is not a feature id. Use look_up(features) to get a real one.")
        if f.inclusion == "always":
            return self._no(f"{f.name} is added to every site by FORGE; there is nothing to add.")
        if not self._said(a.owner_words):
            return self._not_said()
        cap = self._cannot(a.owner_words)
        if cap and a.feature_id not in cap.alternative_feature_ids:
            return self._no(self._cannot_text(cap) + " If the owner's words hold two wishes, pass only the words for this one.")
        site = dict(grounding.site_feature_ids(self.c, self.cat))
        if site.get(a.feature_id, "baseline_default") != "baseline_default":      # on the site because someone asked for it
            return ToolResult(f"{f.name} is already on the site.")
        # a baseline default is only there by default: when the owner asks for it, it becomes their choice (and answers
        # "what do visitors do"), otherwise the summary is refused for ever though the feature shows on the site
        item = RequestedItem(item_id=f"i{len(self.c.requested_items) + 1}", text=_line(a.reason, 120) or f.name,
                             kind="feature", evidence=_line(a.owner_words, 200), candidate_feature_id=f.feature_id,
                             resolution="feature", resolved_to=f.feature_id)
        self.c.requested_items.append(item)
        grounding.add_match(self.c, self.cat, f.feature_id, self._source(a.owner_words), item)
        slots.fill_slots_from_items(self.c)
        return ToolResult(f"Saved: {f.name} is on the site.")

    def remove_feature(self, a: RemoveFeature) -> ToolResult:
        c = self.c
        if a.feature_id not in self._on_site():
            return self._no(f"{a.feature_id} is not on the site.")
        if not self._said(a.owner_words):
            return self._not_said()
        if a.feature_id not in c.removed_feature_ids:
            c.removed_feature_ids.append(a.feature_id)
        for item in c.requested_items:
            if item.resolved_to == a.feature_id and item.resolution == "feature":
                item.resolution = "dropped_by_user"
                grounding.remove_item_matches(c, item.item_id)
        c.matches = [m for m in c.matches if m.feature_id != a.feature_id]
        if a.feature_id in VISITOR_ACTION_FEATURES:       # the answer to "what do visitors do" no longer holds
            slot = slots.get_slot(c, "visitor_actions")
            slot.values = [v for v in slot.values if v != a.feature_id]
            if not slot.values:
                slot.status, slot.source = "missing", None
        return ToolResult(f"Saved: {self.cat.features[a.feature_id].name} is off the site.")

    def adapt_feature(self, a: AdaptFeature) -> ToolResult:
        c = self.c
        if a.feature_id not in self.cat.features or a.feature_id not in self._on_site():
            return self._no(f"{a.feature_id} is not on the site. Add it first with add_part(kind=library).")
        if not self._said(a.owner_words):
            return self._not_said()
        change = _line(a.change, 200)
        if not change:
            return self._no("change must be one short plain sentence.")
        if cap := self._cannot(f"{a.owner_words} {change}"):
            return self._no(self._cannot_text(cap))
        item = next((i for i in c.requested_items if i.resolved_to == a.feature_id and i.resolution == "feature"), None)
        adapted = [i for i in c.requested_items if i.fit and i.fit.build == "adapt" and i.resolution == "feature"]
        if (item is None or item not in adapted) and len(adapted) >= self.limits.max_variant_sections:
            return self._no(f"only {self.limits.max_variant_sections} features can be changed on one site. Tell the owner and keep the rest as they are.")
        if item is None:                                   # a feature that came from the baseline: give it an item
            item = RequestedItem(item_id=f"i{len(c.requested_items) + 1}", text=change, kind="feature",
                                 evidence=_line(a.owner_words, 200), candidate_feature_id=a.feature_id,
                                 resolution="feature", resolved_to=a.feature_id)
            c.requested_items.append(item)
            grounding.add_match(c, self.cat, a.feature_id, self._source(a.owner_words), item)
            for m in c.matches:
                if m.feature_id == a.feature_id:
                    m.requested_item_id = item.item_id
        item.fit = WishFit(decision="map_to_feature", feature_ids=[a.feature_id], build="adapt", adapt_change=change)
        return ToolResult(f"Saved: {self.cat.features[a.feature_id].name} will be changed as agreed.")

    def add_custom_part(self, a: AddCustomPart) -> ToolResult:
        c = self.c
        name, what = _line(a.name, 60), _line(a.what_it_does, 300)
        if not name or not what:
            return self._no("name and what_it_does must be short plain text.")
        if not self._said(a.owner_words):
            return self._not_said()
        talk = WishTalk(item_id="check", owner_words=a.owner_words, agreed_name=name, agreed_description=what)
        cap_id = wish.custom_capability(talk, self.cat)
        cap = self.cat.capabilities.get(cap_id) if cap_id else self._cannot(a.owner_words)
        if cap:
            return self._no(self._cannot_text(cap) + " A custom part cannot do this either.")
        docs = {f.feature_id: " ".join([f.name, *f.user_phrases, *(self.cat.components[cid].description for cid in f.component_ids)])
                for f in self.cat.features.values() if f.inclusion != "always"}
        close = _ranked(f"{name} {what}", docs, 1)
        # D-480: a custom form whose closest ready part is a form already on the site would be a second copy of it
        if a.needs_data and close and _collects(close[0]) and not a.second_form \
                and any(m.feature_id == close[0] for m in c.matches):
            ready = self.cat.features[close[0]].name
            return self._no(f"the ready part {close[0]} ({ready}) is already on the site and takes this. Keep it: put the "
                            f"owner's choices on it with add_part(kind=library, feature_id={close[0]}, change=...) and their "
                            "limits with record(kind=rule). A custom part may only add what those cannot do, never a second "
                            "form; set second_form only if the owner asked for a separate form.")
        cannot = [_line(x, 120) for x in a.cannot_promise if _line(x, 120)][:5]
        fit = WishFit(decision="accept_with_reason", build="custom", agreed_name=name, agreed_description=what,
                      cannot_promise=cannot, page=_line(a.page, 40) or None, visitor_action=_line(a.visitor_action, 200),
                      needs_data=a.needs_data)
        def twin(i) -> bool:      # D-480: the same name, or another custom form standing in for the same ready part
            return i.fit.agreed_name.casefold() == name.casefold() or bool(
                a.needs_data and i.fit.needs_data and close
                and _ranked(f"{i.fit.agreed_name} {i.fit.agreed_description}", docs, 1) == close)
        same = next((i for i in grounding.custom_items(c) if i.fit and twin(i)), None)
        if same:                                     # D-474: the same part again is an update, never a second copy
            same.fit, same.text = fit, name
            return ToolResult(f"Saved: custom part '{name}' updated (it was already on the site; still one part).")
        if len(grounding.custom_items(c)) >= self.limits.max_custom_features:
            return self._no(f"a site can have {self.limits.max_custom_features} custom parts. Ask the owner which to keep.")
        item = RequestedItem(item_id=f"i{len(c.requested_items) + 1}", text=name, kind="feature",
                             evidence=_line(a.owner_words, 200), resolution="custom", fit=fit)
        c.requested_items.append(item)
        if "custom_item" not in c.risk_flags:
            c.risk_flags.append("custom_item")
        hint = f" Note: the ready part {close[0]} looks close; check look_up(feature) if it would do instead." if close else ""
        limits = f" Tell the owner it will not: {'; '.join(cannot)}." if cannot else ""     # D-480: only real limits
        return ToolResult(f"Saved: custom part '{name}'.{limits}{hint}")

    def record_fact(self, a: RecordFact) -> ToolResult:
        if a.key not in profile.FACT_KEYS:
            return self._no(f"{a.key} is not a fact key. The keys are:\n{profile.key_help()}")
        fact = IntakeFact(key=a.key, value=a.value, evidence=a.owner_words, certain=a.certain, name=a.name,
                          number=a.number, day=a.day, opens=a.opens, closes=a.closes, closed=a.closed)
        kept, flags = profile.facts_from_model([fact], self.owner_text, source="said" if self._said_first(a.owner_words) else "answered")
        if not kept:
            return self._no(f"{a.key} = '{a.value}' did not hold up: the words must be the owner's, and the value must fit the key "
                            f"({profile.key_help().splitlines()[list(profile.FACT_KEYS).index(a.key)]}).")
        profile.merge(self.c, kept)
        grounding.add_implied(self.c, self.cat)
        slots.fill_slots_from_items(self.c)
        return ToolResult(f"Saved: {kept[0].key} = {kept[0].value}" + ("" if kept[0].sure else " (not sure)") + ".")

    def _said_first(self, words: str) -> bool:
        return evidence_found(words, self.request_text)

    def set_visitor_details(self, a: SetVisitorDetails) -> ToolResult:
        if not self._said(a.owner_words):
            return self._not_said()
        clean = [d for d in (_line(x, 60) for x in a.details) if d]
        self.c.visitor_details = list(dict.fromkeys(self.c.visitor_details + clean))[:10]
        return ToolResult("Saved: visitors tell " + ", ".join(self.c.visitor_details) + ".")

    def set_service_areas(self, a: SetServiceAreas) -> ToolResult:
        if not self._said(a.owner_words):
            return self._not_said()
        from agents.clarification.nodes import areas
        self.c.service_areas = areas(self.c.service_areas + [x for x in a.areas if "<" not in x])
        return ToolResult("Saved: areas " + ", ".join(self.c.service_areas) + ".")

    def no_visitor_actions(self, a: NoVisitorActions) -> ToolResult:
        if not self._said(a.owner_words):
            return self._not_said()
        if any(m.feature_id in VISITOR_ACTION_FEATURES for m in self.c.matches):
            return self._no("a feature that lets visitors act is on the site. Remove it first if the owner does not want it.")
        slot = slots.get_slot(self.c, "visitor_actions")
        slot.status, slot.values, slot.source = "answered", [NO_VISITOR_ACTION], self._source(a.owner_words)
        return ToolResult("Saved: visitors only read the site.")

    def set_data_choice(self, a: SetDataChoice) -> ToolResult:
        recipe_id, _, switch_id = a.recipe_switch.partition(".")
        recipe = data_patterns.load().get(recipe_id)
        switch = next((s for s in (recipe or {}).get("switches", []) if s["id"] == switch_id), None)
        if switch is None:
            return self._no(f"{a.recipe_switch} is not a data choice. look_up(feature) lists them as recipe.switch.")
        option = next((o for o in switch["options"] if o["value"] == a.value), None)
        if option is None:
            return self._no(f"{a.value} is not an option. The options are: {', '.join(o['value'] for o in switch['options'])}.")
        if a.forge_decides:
            self.c.assumptions.append(Assumption(text=f"{switch.get('question', switch_id)} {option['label']}",
                                                 reason="The owner asked FORGE to decide.", default_applied=a.value))
        elif not self._said(a.owner_words):
            return self._not_said()
        self.c.data_choices[a.recipe_switch] = a.value
        if switch.get("fact") and not a.forge_decides:
            profile.merge(self.c, [profile.BusinessFact(key=switch["fact"], value=a.value, owner_words=_line(a.owner_words, 80),
                                                        source="answered", sure=True)])
        return ToolResult(f"Saved: {a.recipe_switch} = {option['label']}.")

    def set_status_steps(self, a: SetStatusSteps) -> ToolResult:
        table = _status_tables().get(a.table)
        if table is None:
            return self._no(f"{a.table} has no status steps. Tables that do: {', '.join(_status_tables())}.")
        if not self._said(a.owner_words):
            return self._not_said()
        steps = list(dict.fromkeys(s for s in (_line(x, 30) for x in a.steps) if s))
        if not 2 <= len(steps) <= MAX_STATUS_STEPS:
            return self._no(f"give 2 to {MAX_STATUS_STEPS} steps, each a few words.")
        if steps[0].lower() != table["start"].lower():
            return self._no(f"the first step is where every new row starts: {table['start']}.")
        free = {table["start"].lower(), *(o.lower() for o in table["options"] if o.lower() == "cancelled")}
        invented = [s for s in steps if s.lower() not in free and not evidence_found(s, self.owner_text)]
        if invented and not a.proposed:
            return self._no(f"these steps are not the owner's words: {', '.join(invented)}. Use the owner's names, or ask "
                            "the owner and set proposed to true when they accept yours.")
        cancel = next((o for o in table["options"] if o.lower() == "cancelled"), None)
        if cancel and cancel.lower() not in {s.lower() for s in steps}:
            steps.append(cancel)                           # an order or booking can always be cancelled
        self.c.status_steps[a.table] = steps
        if invented:
            self.c.assumptions.append(Assumption(text=f"Steps for {table['label']}: {' > '.join(steps)}",
                                                 reason="FORGE suggested these names and the owner accepted them."))
        return ToolResult(f"Saved: {table['label']} move through {' > '.join(steps)}.")

    def _call_tables(self) -> list[dict]:
        """The record types visitors could reach, by their recipes: what the data would hold for the features now on the
        site, as the compiler's table descriptions (the same form the engine checks a recipe against)."""
        from agents.database_generator.compile import compile_schema
        locked = {**profile.locked_choices(self.c)[0], **self.c.data_choices}
        tables: dict[str, dict] = {}
        for fid in sorted(self._on_site()):
            for rid in data_patterns.recipes_for(fid, self.c.business_type)[:1]:
                entities, _ = data_patterns.expand([{"pattern": rid, "switches": {}, "names": {}}], locked)
                for t in compile_schema(entities, "check_chat").schema_json["tables"]:
                    tables.setdefault(t["name"], t)
        return list(tables.values())

    def add_visitor_call(self, a: AddVisitorCall) -> ToolResult:
        from agents.database_generator import recipes
        from agents.state import VisitorCall
        tables = self._call_tables()
        mine = [t["name"] for t in tables if t["role"] == "submission"]
        if a.table not in mine:
            return self._no(f"{a.table} is not a record the site keeps for visitors. Records on this site: "
                            f"{', '.join(mine) or 'none yet; add the feature that takes them first (orders, bookings, requests)'}.")
        if not self._said(a.owner_words):
            return self._not_said()
        if len(self.c.visitor_calls) >= MAX_VISITOR_CALLS:
            return self._no(f"at most {MAX_VISITOR_CALLS} visitor calls per site.")
        title = _line(a.title, 60)
        call_id = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:30]
        if not title or not call_id or not call_id[0].isalpha():
            return self._no("give the page a short title made of words.")
        if any(v.call_id == call_id for v in self.c.visitor_calls):
            return self._no(f"{title} is already on the site.")
        recipe = {"op": a.op, "table": a.table,
                  "inputs": [{"name": i.name, "match": "id_prefix" if i.match == "code" else i.match} for i in a.inputs],
                  "returns": list(a.returns)}
        if a.op == "set":
            recipe["set"] = {"field": a.set_field, "to": a.set_to}
        problems = recipes.problems(recipe, tables)
        if problems:
            return self._no("; ".join(problems) + ". Fix it, or tell the owner this cannot be done and offer the nearest thing.")
        plain = recipes.describe(recipe, tables)
        self.c.visitor_calls.append(VisitorCall(call_id=call_id, title=title, intro=_line(a.intro, 140), recipe=recipe,
                                                owner_words=_line(a.owner_words, 200), plain=plain))
        return ToolResult(f"Saved: the page '{title}'. {plain} It gets a page of its own.")

    def remove_visitor_call(self, a: RemoveVisitorCall) -> ToolResult:
        found = next((v for v in self.c.visitor_calls if v.title.lower() == a.title.strip().lower()), None)
        if found is None:
            return self._no(f"there is no visitor call called {a.title}. Saved: {', '.join(v.title for v in self.c.visitor_calls) or 'none'}.")
        if not self._said(a.owner_words):
            return self._not_said()
        self.c.visitor_calls.remove(found)
        return ToolResult(f"Removed: {found.title}.")

    def note_not_included(self, a: NoteNotIncluded) -> ToolResult:
        c = self.c
        cap = self.cat.capabilities.get(a.capability_id) if a.capability_id else None
        if a.capability_id and cap is None:
            return self._no(f"{a.capability_id} is not on the cannot list. Use an id from look_up(limit), or leave it empty.")
        if cap and cap.kind == "custom_ok":
            return self._no(f"{cap.capability_id} is not refused: FORGE builds it as a custom part. Use add_part(kind=custom).")
        if not self._said(a.owner_words):
            return self._not_said()
        # D-471: code decides what is refused. The owner's own words must ask for something on the cannot list, and
        # not as something they do not want ("no online payment, people pay at the door" is a choice, not a wish).
        said = self._cannot(a.owner_words)
        if said is None:
            return self._no("the owner's words ask for nothing on the cannot list, so nothing is refused. If they asked "
                            "for it, build it: add_part(kind=custom). Do not tell the owner it is not included.")
        if cap is not None and said.capability_id != cap.capability_id:
            cap = said                                   # the list entry the owner's words match, not the guessed id
        cap = cap or said
        parts = [x for x in re.split(r"[.;,!?]+", a.owner_words) if x.strip() and self._cannot(x)]
        if parts and all(_declined(x) for x in parts):
            return self._no("the owner said they do not want it, so there is nothing to refuse. Respect their choice.")
        asked = _line(a.asked, 120) or _line(a.owner_words, 120)
        evidence = _line(a.owner_words, 200)
        if any(i.resolution == "unsupported" and i.resolved_to == (cap.capability_id if cap else None)
               and (i.text == asked or i.evidence == evidence) for i in c.requested_items):    # same words, said again
            return ToolResult("Already saved as not included.")
        item = RequestedItem(item_id=f"i{len(c.requested_items) + 1}", text=asked,
                             kind="feature" if cap and cap.group == "feature" else "integration",
                             evidence=_line(a.owner_words, 200), candidate_capability_id=cap.capability_id if cap else None,
                             is_core=a.is_core, resolution="unsupported", resolved_to=cap.capability_id if cap else None,
                             alternative_accepted=a.offer_taken, own_reason=_line(a.reason, 200), own_alternative=_line(a.alternative, 200))
        c.requested_items.append(item)
        if a.offer_taken and cap and cap.alternative_feature_ids:
            grounding.add_match(c, self.cat, cap.alternative_feature_ids[0], "user_confirmed", item)
            slots.fill_slots_from_items(c)
        return ToolResult(f"Saved: '{asked}' is shown as not included" + (", with the alternative added." if a.offer_taken and cap and cap.alternative_feature_ids else "."))

    def note_assumption(self, a: NoteAssumption) -> ToolResult:
        text, reason = _line(a.text, 200), _line(a.reason, 200)
        if not text or not reason:
            return self._no("text and reason must be short plain text.")
        if len(self.c.assumptions) >= MAX_ASSUMPTIONS:
            return self._no(f"{MAX_ASSUMPTIONS} assumptions are already saved. Ask the owner instead of assuming more.")
        self.c.assumptions.append(Assumption(text=text, reason=reason))
        return ToolResult("Saved: shown on the summary for the owner to check.")

    # ---- conversation
    def ask_owner(self, a: AskOwner) -> ToolResult:
        message = _line(a.message, 1200)
        if not message:
            return self._no("write the message as plain text without tags.")
        if len(message.split()) > MAX_REPLY_WORDS:
            return self._no(f"the message is over {MAX_REPLY_WORDS} words. Shorten it; ask one or two things.")
        previous = [t.text for t in self.c.chat if t.who == "forge"]
        if previous and " ".join(previous[-1].lower().split()) == message.lower():
            return self._no("that is the same message as your last one. Say it differently or use another tool.")
        replies = [r for r in (_line(x, 40) for x in a.quick_replies) if r][:MAX_QUICK_REPLIES]
        self.outbox = Outbox(message=message, quick_replies=list(dict.fromkeys(replies)))
        return ToolResult("Sent to the owner. Wait for the answer.", ends_turn=True)

    def show_summary(self, a: ShowSummary) -> ToolResult:
        c, cat = self.c, self.cat
        slots.fill_slots_from_items(c)
        if slots.get_slot(c, "purpose").status != "answered":            # D-459: the only question that must be settled
            return self._no("still missing: what the site is for (save_business with what and goal).")
        grounding.add_implied(c, cat)
        grounding.propose_extras(c, cat, self.limits)
        brief = briefs.draft_brief(c, cat)
        issues = briefs.code_checks(brief, c, cat, self.limits)
        if not issues and self.promise_check:
            issues = self.promise_check(c, brief)
            if not issues:
                brief = briefs.draft_brief(c, cat)          # the check may have added "please check" notes
        if issues:
            return self._no("the summary cannot open yet: " + "; ".join(issues) + ".")
        self.brief = brief
        return ToolResult("The summary is ready and opens for the owner.", ends_turn=True)

    def end_not_a_website(self, a: EndNotAWebsite) -> ToolResult:
        c = self.c
        if a.kind not in END_KINDS:
            return self._no(f"kind must be one of {', '.join(END_KINDS)}. For anything else keep talking with reply(kind=wait).")
        if c.business_type or c.matches or any(i.resolution != "unresolved" for i in c.requested_items):
            return self._no("something about the site is already saved, so this is a website chat. Keep talking with reply(kind=wait).")
        message = _line(a.message, 600)
        if not message:
            return self._no("write the message as plain text without tags.")
        c.reply = ReplyInfo(kind=a.kind, message=message)
        c.status = "replied"
        return ToolResult("The chat ends with your message.", ends_turn=True)
