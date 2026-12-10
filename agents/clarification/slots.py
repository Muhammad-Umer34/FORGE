# D:\FYP\FORGE-1\agents\clarification\slots.py
"""
The fixed slot checklist, gap detection and question selection (code, no model) - decisions
D-101, D-102, D-104, D-105, D-112. The model only extracts values; this module decides what is
missing, what blocks the build, which question comes next, and applies option answers.
"""
from dataclasses import dataclass, field

from agents.catalogue import Catalogue
from agents.clarification import grounding, profile, wish
from agents.clarification.schemas import NO_VISITOR_ACTION, VISITOR_ACTION_FEATURES, UserAnswer
from agents.planning import data_patterns
from agents.state import Assumption, BusinessFact, ClarificationState, Limits, OutOfScopeInfo, Question, QuestionOption, Slot


# "You decide" for visitor actions picks the baseline's usual way of being contacted.
_DEFAULT_VISITOR_ACTION = {"booking": "booking", "catalog": "order-request"}
VISITOR_ACTION_LABELS = {
    "contact-form": "A contact form",
    "order-request": "Send an order request",
    "booking": "Book a time",
    "whatsapp-chat": "Message on WhatsApp",
    NO_VISITOR_ACTION: "Just show information",
}


def init_slots() -> list[Slot]:
    return [
        Slot(name="purpose", importance="blocking"),
        Slot(name="visitor_actions", importance="optional"),   # D-459: a choice, never a gate
        Slot(name="style", importance="optional"),
    ]


def get_slot(c: ClarificationState, name: str) -> Slot:
    return next(s for s in c.slots if s.name == name)


def fill_slots_from_items(c: ClarificationState) -> None:
    """Fill slots that the request itself already answers. Never overwrites an answered slot."""
    actions = get_slot(c, "visitor_actions")
    if actions.status != "answered":
        found = [m.feature_id for m in c.matches if m.feature_id in VISITOR_ACTION_FEATURES]
        if found:
            actions.status, actions.values, actions.source = "answered", found, "user_stated"


@dataclass
class Gap:
    kind: str            # question kind A-G, R, M
    key: str             # slot name, "item:<id>" or "custom_limit"
    missing: str         # plain words for a missing_info failure
    item_id: str | None = None
    extra: dict = field(default_factory=dict)


def open_gaps(c: ClarificationState, cat: Catalogue, limits: Limits) -> list[Gap]:
    """Blocking gaps in the order they are asked: purpose, core unsupported, visitor actions, ambiguity, size."""
    gaps: list[Gap] = []
    if get_slot(c, "purpose").status != "answered":
        gaps.append(Gap("A", "purpose", "what the website is for"))
    for item in grounding.core_unsupported_items(c):
        gaps.append(Gap("D", f"item:{item.item_id}", f"whether to continue without '{item.text}'", item.item_id))
    for talk in c.wish_talks:                            # D-307: a wish to talk about, in the model's own words
        if talk.status == "open":
            gaps.append(Gap("M", f"item:{talk.item_id}", f"what '{talk.owner_words}' should do", talk.item_id))
    if get_slot(c, "visitor_actions").status != "answered":
        gaps.append(Gap("B", "visitor_actions", "how visitors should contact you or order"))
    for item in c.requested_items:
        if item.resolution == "ambiguous":
            gaps.append(Gap("C", f"item:{item.item_id}", f"what you meant by '{item.text}'", item.item_id))
    for item in c.requested_items:                       # Day 3: a wish we meet halfway is a choice, not "not included"
        cap = cat.capabilities.get(item.resolved_to or "")
        if item.resolution == "unsupported" and cap and cap.ask and not item.retracted:
            gaps.append(Gap("R", f"item:{item.item_id}", f"how to handle '{item.text}'", item.item_id))
    if len(grounding.custom_items(c)) > limits.max_custom_features:
        gaps.append(Gap("E", "custom_limit", "which special features to keep"))
    return gaps


def times_asked(c: ClarificationState, key: str) -> int:
    return sum(1 for q in c.questions if q.slot == key)


def free_text_allowed(c: ClarificationState, limits: Limits) -> bool:
    """Free text costs a model call; one call is always reserved for test generation."""
    return c.calls_used < limits.call_hard_cap - 1


NOT_A_BUSINESS = "not-a-business"


def business_gap(c: ClarificationState, limits: Limits) -> Gap | None:
    """D-261: the purpose is known but not the kind of business ("show my work and take bookings"). Asked once, right
    after the purpose, so the later questions fit the business. Needs a typed answer, so only while a call is free."""
    if (c.business_type or c.is_business is False or get_slot(c, "purpose").status != "answered"
            or times_asked(c, "business_type") or not free_text_allowed(c, limits)):
        return None
    return Gap("G", "business_type", "what kind of business it is")


def build_question(gap: Gap, c: ClarificationState, cat: Catalogue, limits: Limits) -> Question:
    """Template wording, options from the catalogue (D-105, D-125)."""
    number = len(c.questions) + 1
    other = free_text_allowed(c, limits)
    common = dict(question_id=f"q{number}", number=number, kind=gap.kind, slot=gap.key)

    if gap.kind == "F":
        switch = gap.extra["switch"]
        hinted, _ = profile.switch_hint(c, switch)          # the owner's own words beat the fixed recommendation
        return Question(**common, text=switch["question"], allow_you_decide=True,
                        options=[QuestionOption(option_id=o["value"], label=o["label"],
                                                recommended=(o["value"] == hinted) if hinted else bool(o.get("recommended")))
                                 for o in switch["options"]])

    if gap.kind == "G":
        return Question(**common, text="What kind of business is it? For example: bakery, hair salon, event decorators.",
                        options=[QuestionOption(option_id=NOT_A_BUSINESS, label="It's not a business")],
                        allow_other_text=True)

    if gap.kind == "A":
        return Question(**common, text="What is this website for?",
                        options=[QuestionOption(option_id=b.baseline_id, label=b.label) for b in cat.baselines],
                        allow_other_text=other)

    if gap.kind == "B":
        recommended = _DEFAULT_VISITOR_ACTION.get(grounding.choose_baseline(c, cat) or "", "contact-form")
        return Question(**common, text="How should visitors contact you or order?", multi_select=True,
                        options=[QuestionOption(option_id=o, label=VISITOR_ACTION_LABELS[o], recommended=o == recommended)
                                 for o in (*VISITOR_ACTION_FEATURES, NO_VISITOR_ACTION)],
                        allow_you_decide=True, allow_other_text=other)

    item = next((i for i in c.requested_items if i.item_id == gap.item_id), None)
    if gap.kind == "M" and (talk := wish.talk_for(c, gap.item_id)):
        at = max(n for n, t in enumerate(talk.turns) if t.who == "forge")       # the model's question (checked)
        last, before = talk.turns[at], talk.turns[:at]
        said = next((t.text for t in reversed(before) if t.who == "owner"), None)
        asked = next((t.text for t in reversed(before) if t.who == "forge"), None)
        # D-308: reads like a talk. D-309: only FORGE's last question; the owner's reply is not shown back to them (it
        # may be rude or off-topic), the screen says a short neutral line instead
        context = {"asked": asked} if said and asked else None
        return Question(**common, text=last.text, allow_you_decide=True, allow_other_text=other,
                        note=last.note, context=context,
                        options=[QuestionOption(option_id=f, label=cat.features[f].name) for f in talk.feature_ids]
                        + [QuestionOption(option_id=wish.LEAVE_OUT, label="Leave it out")])

    if gap.kind == "C" and item:
        ids = [item.candidate_feature_id, item.alternative_feature_id]
        said = " ".join((item.evidence or item.text).split())          # the owner's own words, not the model's summary
        return Question(**common, text=f'You wrote "{said}". Which of these did you mean?',
                        options=[QuestionOption(option_id=f, label=cat.features[f].name) for f in ids],
                        allow_you_decide=True, allow_other_text=other)

    if gap.kind == "R" and item:
        ask = cat.capabilities[item.resolved_to].ask
        return Question(**common, text=ask["text"], allow_you_decide=True,
                        options=[QuestionOption(option_id=o["id"], label=o["label"], recommended=bool(o.get("recommended")))
                                 for o in ask["options"]])

    if gap.kind == "D" and item:
        cap = cat.capabilities.get(item.resolved_to or "")
        alternative = cap.alternative_text if cap and cap.alternative_text else "We can build the rest of the site without it."
        return Question(**common, text=f'We can\'t build "{item.text}". {alternative} Continue with that?',
                        options=[QuestionOption(option_id="yes", label="Yes, use that", recommended=True),
                                 QuestionOption(option_id="no", label="No, stop")])

    # custom_limit (there is no page limit, D-212)
    return Question(**common, multi_select=True, max_selections=limits.max_custom_features,
                    text=f"We can build up to {limits.max_custom_features} special features on one site. Which should we keep?",
                    options=[QuestionOption(option_id=i.item_id, label=i.text) for i in grounding.custom_items(c)])


def data_gap(c: ClarificationState, limits: Limits) -> Gap | None:
    """The next data question (kind F, D-244): a recipe switch marked `ask`, for the recipe that best fits each data
    feature the site has. Optional: asked only when nothing else is open and questions are left; an unasked switch
    keeps its default and the planner may set it."""
    if sum(1 for q in c.questions if q.kind == "F") >= limits.max_data_questions:
        return None
    asked = {q.slot for q in c.questions}
    settled, _ = profile.locked_choices(c)                   # what the owner already said is not asked again
    for fid in dict.fromkeys(m.feature_id for m in c.matches):
        recipes = data_patterns.recipes_for(fid, c.business_type)
        if not recipes:
            continue
        recipe = data_patterns.load()[recipes[0]]
        for s in sorted((s for s in recipe["switches"] if s.get("ask")), key=lambda s: s.get("priority", 9)):
            if s.get("quiet_when_fact") and any(f.key == s["quiet_when_fact"] and f.sure and f.source == "said" for f in c.profile):
                continue                  # the owner already described how orders work; the safe default applies
            key = f"data:{recipe['id']}.{s['id']}"
            if key not in asked and f"{recipe['id']}.{s['id']}" not in {**settled, **c.data_choices}:
                return Gap("F", key, s["question"], extra={"recipe": recipe["id"], "switch": s})
    return None


def select_next(c: ClarificationState, cat: Catalogue, limits: Limits) -> tuple[str, object]:
    """
    ("ask", Question) | ("draft", None) | ("defaults", None).
    When the questions run out with gaps left, the caller applies stated defaults (D-219, replaces D-112).
    Data questions (kind F) come last and only while questions are left; they never block the draft.
    """
    wish.close_spent(c, limits.max_wish_followups, cat)  # D-307, D-308: a wish whose follow-ups ran out is settled
    gaps = open_gaps(c, cat, limits)
    if (not gaps or gaps[0].key != "purpose") and c.questions_used < limits.max_questions \
            and (business := business_gap(c, limits)):
        return "ask", build_question(business, c, cat, limits)
    if not gaps:
        gap = data_gap(c, limits) if c.questions_used < limits.max_questions else None
        return ("ask", build_question(gap, c, cat, limits)) if gap else ("draft", None)
    gap = gaps[0]
    if c.questions_used >= limits.max_questions or times_asked(c, gap.key) > limits.max_reasks_per_slot:
        return "defaults", None
    if gap.key in ("purpose", "visitor_actions"):
        get_slot(c, gap.key).asks += 1
    return "ask", build_question(gap, c, cat, limits)


def validate_answer(q: Question, answer: UserAnswer) -> str | None:
    """Return an error message when the answer does not fit the question (the API turns it into HTTP 422)."""
    if answer.question_id != q.question_id:
        return f"answer is for {answer.question_id}, but the open question is {q.question_id}"
    allowed = {o.option_id for o in q.options}
    if answer.kind == "option":
        if not answer.option_ids or any(o not in allowed for o in answer.option_ids):
            return "option_ids must be chosen from the question's options"
        if not q.multi_select and len(answer.option_ids) != 1:
            return "this question takes exactly one option"
        if NO_VISITOR_ACTION in answer.option_ids and len(answer.option_ids) > 1:
            return '"Just show information" cannot be chosen with other options'
        if q.max_selections and len(answer.option_ids) > q.max_selections:
            return f"choose at most {q.max_selections} options"
    elif answer.kind == "you_decide" and not q.allow_you_decide:
        return "'You decide' is not allowed for this question"
    elif answer.kind == "other" and (not q.allow_other_text or not (answer.text or "").strip()):
        return "a typed answer is not allowed for this question, or the text is empty"
    return None


def apply_option_answer(c: ClarificationState, q: Question, option_ids: list[str], cat: Catalogue,
                        delegated: bool = False) -> None:
    """Apply chosen options by code (no model call). `delegated` marks a 'You decide' choice."""
    source = "user_delegated" if delegated else "user_confirmed"

    if q.kind == "A":
        baseline = next(b for b in cat.baselines if b.baseline_id == option_ids[0])
        c.baseline_hint = baseline.baseline_id
        c.goal = c.goal or baseline.label
        slot = get_slot(c, "purpose")
        slot.status, slot.values, slot.source = "answered", [baseline.baseline_id], source

    elif q.kind == "B":
        slot = get_slot(c, "visitor_actions")
        slot.status, slot.values, slot.source = "answered", option_ids, source
        for fid in option_ids:
            if fid != NO_VISITOR_ACTION:
                grounding.add_match(c, cat, fid, source)

    elif q.kind == "C":
        item = next(i for i in c.requested_items if f"item:{i.item_id}" == q.slot)
        item.resolution, item.resolved_to = "feature", option_ids[0]
        grounding.add_match(c, cat, option_ids[0], source, item)

    elif q.kind == "D":
        item = next(i for i in c.requested_items if f"item:{i.item_id}" == q.slot)
        cap = cat.capabilities.get(item.resolved_to or "")
        if option_ids[0] == "yes":
            item.alternative_accepted = True
            if cap and cap.alternative_feature_ids:
                grounding.add_match(c, cat, cap.alternative_feature_ids[0], "user_confirmed", item)
        else:
            reason = cap.reason if cap else "This is not something FORGE can build."
            c.out_of_scope = OutOfScopeInfo(
                reason=f'FORGE can\'t build "{item.text}". {reason}',
                alternatives=[cap.alternative_text] if cap and cap.alternative_text else [],
            )

    elif q.kind == "R":                                  # the owner chose how the wish is met: its features join the site
        item = next(i for i in c.requested_items if f"item:{i.item_id}" == q.slot)
        option = next(o for o in cat.capabilities[item.resolved_to].ask["options"] if o["id"] == option_ids[0])
        for fid in option["add"]:
            grounding.add_match(c, cat, fid, source, item)
        if option.get("fact"):                           # what the choice means for the plan (the planner reads it)
            c.profile = [f for f in c.profile if f.key != option["fact"]["key"]] + [   # not a fact the model may extract
                BusinessFact(key=option["fact"]["key"], value=option["fact"]["value"], owner_words=option["label"][:80],
                             source="answered", sure=True)]
        item.resolution, item.resolved_to = "feature", option["add"][0]
        item.alternative_accepted = True

    elif q.kind == "M":                                  # a suggested feature or "Leave it out" (D-307)
        label = next((o.label for o in q.options if o.option_id == option_ids[0]), option_ids[0])
        wish.answer_by_button(c, q.slot.removeprefix("item:"), option_ids[0], label, cat, source)

    elif q.kind == "G":                                  # the only option: not a business (typed answers: nodes)
        c.is_business = False

    elif q.kind == "F":                                  # "<recipe>.<switch>" -> the owner's answer, locked (D-244)
        c.data_choices[q.slot.removeprefix("data:")] = option_ids[0]
        recipe_id, _, switch_id = q.slot.removeprefix("data:").partition(".")
        switch = next((x for x in data_patterns.load().get(recipe_id, {}).get("switches", []) if x["id"] == switch_id), {})
        label = next((o.label for o in q.options if o.option_id == option_ids[0]), "")
        if switch.get("fact") and label:                     # the owner's answer joins the profile
            profile.merge(c, [BusinessFact(key=switch["fact"], value=option_ids[0], owner_words=label[:80],
                                           source="answered", sure=True)])

    elif q.slot == "custom_limit":
        for item in grounding.custom_items(c):
            if item.item_id not in option_ids:
                item.resolution, item.resolved_to = "unsupported", "limit"


def _default_choice(gap: Gap, q: Question, c: ClarificationState, cat: Catalogue) -> list[str]:
    """The answer "You decide" would give; for the questions without that button, the safe choice."""
    baseline = grounding.choose_baseline(c, cat)
    if gap.kind == "A":
        return [baseline or "brochure"]
    if gap.kind == "B":
        return [_DEFAULT_VISITOR_ACTION.get(baseline or "", "contact-form")]
    if gap.kind == "C":
        item = next(i for i in c.requested_items if i.item_id == gap.item_id)
        return [item.candidate_feature_id]
    if gap.kind == "D":
        return ["yes"]                                   # build the rest of the site without it
    if gap.kind == "R":
        return [next(o.option_id for o in q.options if o.recommended)]
    return [o.option_id for o in q.options][:q.max_selections or len(q.options)]   # custom_limit: keep the first


def apply_defaults(c: ClarificationState, cat: Catalogue, limits: Limits) -> list[str]:
    """
    The questions are used up and gaps remain (D-219, replaces D-112). Each gap gets the default "You decide" would
    give, logged as an assumption the user sees on the confirmation screen (where Edit or Cancel can undo it).
    Returns what is still missing: only when nothing about the site is known, so a default would be a guess.
    """
    for _ in range(20):                                  # each default closes one gap
        gaps = open_gaps(c, cat, limits)
        if not gaps:
            return []
        gap = gaps[0]
        if gap.kind == "A" and not (c.business_type or c.goal or c.matches):
            return [g.missing for g in gaps]
        if gap.kind == "M":                              # no question left for this wish: the "ran out" rule (D-307, D-308)
            wish.run_out(c, gap.item_id, cat, "There were no questions left to ask about it.")
            continue
        q = build_question(gap, c, cat, limits)
        choice = _default_choice(gap, q, c, cat)
        apply_option_answer(c, q, choice, cat, delegated=True)
        labels = [o.label for o in q.options if o.option_id in choice]
        c.assumptions.append(Assumption(
            text=f"{', '.join(labels)} (chosen for you)",
            reason=f'Not answered within the question limit: "{q.text}". Change it with Edit.',
            default_applied=", ".join(choice),
        ))
        if "defaults_applied" not in c.risk_flags:
            c.risk_flags.append("defaults_applied")
    return [g.missing for g in open_gaps(c, cat, limits)]


def apply_you_decide(c: ClarificationState, q: Question, cat: Catalogue) -> None:
    """'You decide': pick the default and log it as an Assumption the user will see (source user_delegated)."""
    if q.kind == "F":                                    # nothing stored: the planner chooses (D-244)
        return
    if q.kind == "M":                                    # "You decide" on a wish means leave it out (D-307)
        wish.leave_out(c, q.slot.removeprefix("item:"), "You chose \"You decide\", so we left it out.")
        return
    if q.kind == "R":
        choice = next(o.option_id for o in q.options if o.recommended)
        apply_option_answer(c, q, [choice], cat, delegated=True)
        c.assumptions.append(Assumption(
            text=f"{next(o.label for o in q.options if o.option_id == choice)} (chosen for you)",
            reason=f'You chose "You decide" for: {q.text}', default_applied=choice))
        return
    if q.kind == "B":
        choice = _DEFAULT_VISITOR_ACTION.get(grounding.choose_baseline(c, cat) or "", "contact-form")
    else:  # C
        item = next(i for i in c.requested_items if f"item:{i.item_id}" == q.slot)
        choice = item.candidate_feature_id
    apply_option_answer(c, q, [choice], cat, delegated=True)
    c.assumptions.append(Assumption(
        text=f"{cat.features[choice].name} chosen for you",
        reason=f'You chose "You decide" for: {q.text}',
        default_applied=choice,
    ))
    if "you_decide_used" not in c.risk_flags:
        c.risk_flags.append("you_decide_used")
