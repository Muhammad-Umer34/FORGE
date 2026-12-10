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
from datetime import datetime, timezone
from typing import Callable, Literal, Optional

from pydantic import BaseModel, Field

from agents import theming
from agents.catalogue import Catalogue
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


class RecordFact(BaseModel):
    key: str = Field(description="One key from the fact keys list in your instructions.")
    value: str
    owner_words: str = Field(description="Exact words from the owner that show it.")
    certain: bool = Field(default=True, description="False if the owner only hinted at it.")
    name: Optional[str] = Field(default=None, description="item_price and item_minutes: the item's name as written.")
    number: Optional[float] = Field(default=None, description="item_price: rupees; item_minutes: minutes.")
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


# ---------------------------------------------------------------- the toolbox
class Toolbox:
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

    # ---- running
    def specs(self) -> list[ToolSpec]:
        return [ToolSpec(name=n, description=d, args=a) for n, (d, a, _) in self._tools.items()]

    def run(self, name: str, args: BaseModel) -> ToolResult:
        """The gateway's `run_tool`. A refusal is a normal answer the agent reads; every call is logged."""
        result = self._tools[name][2](args)
        tool_logged(name, not result.content.startswith("Not saved"), args.model_dump_json(exclude_none=True), result.content)
        if self.notify and (note := self._note(name, args, result)):
            self.notify(note)
        return result

    @staticmethod
    def _note(name: str, args: BaseModel, result: ToolResult) -> str | None:
        """The line the owner sees while the agent works. It says what was looked up or what was saved, never what
        FORGE concluded: the agent's own message says that."""
        if name in LOOK_UPS:
            return f"Checking: {_line(getattr(args, 'need', None) or getattr(args, 'feature_id', ''), 80)}"
        if name in NOT_SHOWN or not result.content.startswith("Saved"):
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
        return self.cat.capabilities.get(cap_id) if cap_id else None

    def _cannot_text(self, cap) -> str:
        features = [self.cat.features[f].name + f" ({f})" for f in cap.alternative_feature_ids if f in self.cat.features]
        offer = f" What FORGE can do instead: {cap.alternative_text}" if cap.alternative_text else ""
        return (f"{cap.capability_id} is on the cannot list. {cap.reason}{offer}"
                + (f" Closest features: {', '.join(features)}." if features else ""))

    def _on_site(self) -> set[str]:
        return {fid for fid, _ in grounding.site_feature_ids(self.c, self.cat)}

    # ---- look-ups
    def find_features(self, a: FindFeatures) -> ToolResult:
        docs = {f.feature_id: " ".join([f.name, *f.user_phrases, *(self.cat.components[cid].description for cid in f.component_ids)])
                for f in self.cat.features.values() if f.inclusion != "always"}
        found = _ranked(a.need, docs, 5)
        if not found:
            return ToolResult("No library feature fits those words. Try check_limit, or other words for the need.")
        lines = []
        for fid in found:
            f = self.cat.features[fid]
            does = " ".join(dict.fromkeys(self.cat.components[cid].description.strip() for cid in f.component_ids))
            lines.append(f"- {fid}: {f.name}. {does}")
        return ToolResult("\n".join(lines))

    def feature_details(self, a: FeatureDetails) -> ToolResult:
        f = self.cat.features.get(a.feature_id)
        if f is None:
            return ToolResult(f"There is no feature {a.feature_id}. Use an id from find_features.")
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
                                 "Change them with set_status_steps; the dashboard builds exactly the steps saved.")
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
            return ToolResult("Nothing on the sheet matches. If find_features has no match either, it may be a small custom "
                              "part (add_custom_part checks it again).")
        lines = []
        for key in keys[:3]:
            kind, _, ident = key.partition(":")
            if kind == "can":
                p = cat.provided[ident]
                lines.append(f"CAN DO ({p.provided_id}): {p.name}. {p.what}" + ("" if p.covers else " (information only; not a feature to build)"))
            elif kind == "half":
                h = next(x for x in cat.halfway if x.halfway_id == ident)
                lines.append(f"HALFWAY ({h.halfway_id}): FORGE cannot {h.need}. It can: {h.offer}")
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
            return self._no(f"{a.feature_id} is not a feature id. Use find_features to get a real one.")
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
            return self._no(f"{a.feature_id} is not on the site. Add it first with add_feature.")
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
        if len(grounding.custom_items(c)) >= self.limits.max_custom_features:
            return self._no(f"a site can have {self.limits.max_custom_features} custom parts. Ask the owner which to keep.")
        docs = {f.feature_id: " ".join([f.name, *f.user_phrases, *(self.cat.components[cid].description for cid in f.component_ids)])
                for f in self.cat.features.values() if f.inclusion != "always"}
        close = _ranked(f"{name} {what}", docs, 1)
        cannot = [_line(x, 120) for x in a.cannot_promise if _line(x, 120)][:5]
        item = RequestedItem(item_id=f"i{len(c.requested_items) + 1}", text=name, kind="feature",
                             evidence=_line(a.owner_words, 200), resolution="custom",
                             fit=WishFit(decision="accept_with_reason", build="custom", agreed_name=name,
                                         agreed_description=what, cannot_promise=cannot))
        c.requested_items.append(item)
        if "custom_item" not in c.risk_flags:
            c.risk_flags.append("custom_item")
        hint = f" Note: the library feature {close[0]} looks close; check feature_details if it would do instead." if close else ""
        return ToolResult(f"Saved: custom part '{name}'. It is built from scratch, so tell the owner what it will not do.{hint}")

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
            return self._no(f"{a.recipe_switch} is not a data choice. feature_details lists them as recipe.switch.")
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
            return self._no(f"{a.capability_id} is not on the cannot list. Use an id from check_limit, or leave it empty.")
        if not self._said(a.owner_words):
            return self._not_said()
        asked = _line(a.asked, 120) or _line(a.owner_words, 120)
        if any(i.resolution == "unsupported" and i.resolved_to == (cap.capability_id if cap else None) and i.text == asked
               for i in c.requested_items):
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
        missing = [n for n in ("purpose", "visitor_actions") if slots.get_slot(c, n).status != "answered"]
        if missing:
            return self._no("still missing: " + ", ".join({"purpose": "what the site is for (set_business)",
                                                          "visitor_actions": "what visitors do on the site (add_feature, or no_visitor_actions)"}[m]
                                                         for m in missing) + ".")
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
            return self._no(f"kind must be one of {', '.join(END_KINDS)}. For anything else keep talking with ask_owner.")
        if c.business_type or c.matches or any(i.resolution != "unresolved" for i in c.requested_items):
            return self._no("something about the site is already saved, so this is a website chat. Keep talking with ask_owner.")
        message = _line(a.message, 600)
        if not message:
            return self._no("write the message as plain text without tags.")
        c.reply = ReplyInfo(kind=a.kind, message=message)
        c.status = "replied"
        return ToolResult("The chat ends with your message.", ends_turn=True)
