"""
Talks about wishes that may not fit the business (conversational-fit plan 2.5, D-307). Code, no model.

The model judges fit with its own reasoning; this module only checks what it returned: real ids, quotes really in the
owner's words, an "accept" only after the owner explained, the build fields agree with each other, and the question is
plain text. Then it opens a WishTalk (kind M question), applies a settled decision, and keeps facts from the wish's
own words not sure until the wish is settled.
"""
import re
from datetime import datetime, timezone

from agents.catalogue import Catalogue
from agents.clarification import grounding
from agents.clarification.schemas import IntakeItem, WishTurnDecision
from agents.fallback_log import fallback_decided, model_decided
from agents.state import Assumption, BusinessFact, ClarificationState, RequestedItem, WishFit, WishTalk, WishTurn

MAX_QUESTION_CHARS = 300
LEAVE_OUT = "leave-out"                # option id of the "Leave it out" button on a kind M question
_TAG = re.compile(r"<[^>]*>")


def from_intake(it: IntakeItem, owner_text: str, cat: Catalogue) -> WishFit | None:
    """The checked judgement of a wish from the first message (turn 0). None when it simply fits: today's path.
    None too when the model gave no judgement (D-310): needs_judgement sees it, logs it and asks the model again."""
    if it.fit_decision is None:
        return None
    model_decided("wish_fit", f"'{(it.evidence or it.text)[:40]}': {it.fit_decision}, build {it.build}, "
                              f"ids {it.fit_feature_ids or [it.candidate_feature_id, it.alternative_feature_id]}")
    if it.fit_decision == "fits" and it.build == "library":
        return None
    ids = it.fit_feature_ids or ([it.candidate_feature_id] if it.fit_decision == "fits" and it.candidate_feature_id else [])
    raw = WishFit(decision=it.fit_decision, feature_ids=ids, evidence=it.fit_evidence, question=it.fit_question,
                  reason=it.fit_reason, build=it.build, agreed_name=it.agreed_name,
                  agreed_description=it.agreed_description, adapt_change=it.adapt_change,
                  cannot_promise=it.cannot_promise, capability_id=it.candidate_capability_id)
    return check(raw, it.evidence or it.text, owner_turns=[owner_text], explained_turns=[], cat=cat)


def check(fit: WishFit, owner_words: str, owner_turns: list[str], explained_turns: list[str],
          cat: Catalogue) -> WishFit:
    """
    The checks of plan 2.5. owner_turns: everything the owner wrote in this talk (turn 0 is the first message);
    explained_turns: the owner's replies after FORGE's first question. A decision that fails a check becomes
    ask_what_you_mean, logged.
    """
    ids = [f for f in dict.fromkeys(fit.feature_ids) if f in cat.features]
    cap = fit.capability_id if fit.capability_id in cat.capabilities else None
    quotes = [q.strip() for q in fit.evidence if any(grounding.evidence_found(q, t) for t in owner_turns)]
    explained = [q for q in quotes if any(grounding.evidence_found(q, t) for t in explained_turns)]
    fixed = fit.model_copy(update={"feature_ids": ids, "evidence": quotes, "capability_id": cap,
                                   "cannot_promise": [" ".join(n.split())[:160] for n in fit.cannot_promise if n.strip()]})

    problem = None
    if fit.decision in ("map_to_feature", "accept_with_reason", "owner_drops") and not quotes:
        problem = "no owner words behind the decision"
    elif fit.decision == "map_to_feature" and not ids:
        problem = "no real feature to map to"
    elif fit.decision == "accept_with_reason" and not explained:
        problem = "not explained by the owner yet"                 # turn 0, or only the first words repeated
    elif fit.decision in ("fits", "map_to_feature", "accept_with_reason"):
        problem = build_problem(fixed)
    if problem:
        fallback_decided("wish_check", f"'{owner_words[:40]}': {fit.decision} -> ask ({problem})")
        fixed.decision = "ask_what_you_mean"
    fixed.question = question_text(fit.question, owner_words) if fixed.decision == "ask_what_you_mean" else None
    return fixed


def build_problem(fit: WishFit) -> str | None:
    """The build fields must agree with each other (plan 2.5 check 4, 2.8)."""
    if fit.build in ("library", "adapt") and not fit.feature_ids:
        return f"build {fit.build} without a real feature"
    if fit.build == "adapt" and not (fit.adapt_change or "").strip():
        return "build adapt without the change"
    if fit.build == "custom" and (not (fit.agreed_description or "").strip() or not fit.evidence):
        return "build custom without a description or the owner's words"
    if fit.build == "not_possible" and not fit.capability_id:
        return "build not_possible without a real capability"
    return None


def question_text(text: str | None, owner_words: str) -> str:
    """The model's question when it is plain, short text; otherwise a short fallback, logged."""
    clean = " ".join((text or "").split())
    if clean and len(clean) <= MAX_QUESTION_CHARS and not _TAG.search(clean) and "<" not in clean:
        return clean
    fallback_decided("wish_question", f"'{owner_words[:40]}': question of {len(clean)} characters")
    said = " ".join(owner_words.split())[:80]
    return f'You asked for "{said}". What should it do on your site?'


# ---------------------------------------------------------------- a wish without a usable judgement (D-310)
def needs_judgement(item: RequestedItem, cat: Catalogue) -> str | None:
    """
    Why the model must judge this wish (again) before it is grounded, or None. Seen by code from the model's own
    fields, no words read: (1) "fits" (or no judgement) while two different features are equally likely, which used to
    become the old fixed "Which of these did you mean?" question; (2) no fit judgement at all for an item the
    catalogue matched, which used to count as "fits" silently.
    """
    if item.resolution != "unresolved" or item.retracted or item.fit is not None or item.covered_by:
        return None
    if item.candidate_capability_id in cat.capabilities:
        return None                                                     # the "Not possible" way, as today
    feature = item.candidate_feature_id if item.candidate_feature_id in cat.features else None
    other = item.alternative_feature_id if item.alternative_feature_id in cat.features else None
    if feature and other and other != feature and not grounding.same_kind(feature, other, cat):
        return f"two features equally likely ({feature}, {other})"
    if item.fit_missing and feature:
        return "no fit judgement from the model"
    return None


def suggested(item: RequestedItem, cat: Catalogue) -> list[str]:
    """The features the owner might mean, from the model's own ids (the buttons of the question)."""
    return [f for f in dict.fromkeys([item.candidate_feature_id, item.alternative_feature_id]) if f in cat.features]


def from_decision(out: WishTurnDecision, item: RequestedItem, owner_turns: list[str], cat: Catalogue) -> WishFit:
    """The model's first look at a wish that had no usable judgement (D-310), checked like any other (turn 0: an
    accept becomes a question). "fits" without ids means the one feature the model matched, when there was only one."""
    ids = out.feature_ids
    if out.fit_decision == "fits" and not ids and not item.alternative_feature_id and item.candidate_feature_id:
        ids = [item.candidate_feature_id]
    raw = WishFit(decision=out.fit_decision, feature_ids=ids, evidence=out.evidence, question=out.question,
                  reason=_plain(out.reason), build=out.build, agreed_name=_plain(out.agreed_name, 80),
                  agreed_description=_plain(out.agreed_description, 400), adapt_change=_plain(out.adapt_change),
                  cannot_promise=out.cannot_promise, capability_id=out.capability_id)
    fit = check(raw, item.evidence or item.text, owner_turns, [], cat)
    if fit.decision == "ask_what_you_mean" and not fit.feature_ids:
        fit.feature_ids = suggested(item, cat)
    model_decided("wish_fit", f"'{(item.evidence or item.text)[:40]}': judged again: {fit.decision}, ids {fit.feature_ids}")
    return fit


def unjudged(item: RequestedItem, cat: Catalogue, why: str) -> WishFit:
    """No judgement could be had (no call left, or the output was broken twice): unsure, so ask, never "fits" by
    default. The question is the short fixed one, logged by question_text."""
    fallback_decided("wish_fit", f"'{(item.evidence or item.text)[:40]}': {why}, asked")
    return WishFit(decision="ask_what_you_mean", feature_ids=suggested(item, cat),
                   question=question_text(None, item.evidence or item.text))


# ---------------------------------------------------------------- applying a judgement
def start(c: ClarificationState, item: RequestedItem, cat: Catalogue) -> None:
    """Called by grounding.ground_items for an item with a fit judgement, before the old branches: either open a talk
    (ask) or apply the settled decision. A non-fitting wish no longer becomes custom code by itself."""
    fit = item.fit
    if any(t.item_id == item.item_id for t in c.wish_talks):
        return                                                    # judged once
    talk = WishTalk(item_id=item.item_id, owner_words=item.evidence or item.text, feature_ids=list(fit.feature_ids),
                    reason=fit.reason, build=fit.build, agreed_name=fit.agreed_name,
                    agreed_description=fit.agreed_description, adapt_change=fit.adapt_change,
                    cannot_promise=list(fit.cannot_promise), capability_id=fit.capability_id)
    c.wish_talks.append(talk)
    if fit.decision == "ask_what_you_mean":
        talk.turns.append(WishTurn(who="forge", text=fit.question, decision=fit.decision, at=datetime.now(timezone.utc)))
        item.resolution = "talk"
        hold_facts(c, item, talk)
        if "wish_talk" not in c.risk_flags:                      # D-310: the review rewrites the goal afterwards
            c.risk_flags.append("wish_talk")
        return
    settle(c, item, talk, fit.decision, cat)


def settle(c: ClarificationState, item: RequestedItem, talk: WishTalk, decision: str, cat: Catalogue,
           source: str = "user_stated") -> None:
    """Apply a settled decision as its build says (plan 2.8)."""
    talk.status = "settled"
    if decision == "owner_drops":
        talk.outcome = "dropped"
        item.resolution = "dropped_by_user"
        return
    talk.outcome = {"fits": "fits", "map_to_feature": "mapped", "accept_with_reason": "accepted"}.get(decision, "mapped")
    if talk.build == "custom" and (cap := custom_capability(talk, cat)):
        fallback_decided("custom_capability", f"'{talk.owner_words[:40]}': custom part needs {cap}, not possible")
        talk.build, talk.capability_id = "not_possible", cap        # W-26: no payments or login in a custom part
        if item.fit:
            item.fit = item.fit.model_copy(update={"build": "not_possible", "capability_id": cap})
    if talk.build == "not_possible":
        item.resolution, item.resolved_to = "unsupported", talk.capability_id
    elif talk.build == "custom":
        item.resolution, item.resolved_to = "custom", None
        if "custom_item" not in c.risk_flags:
            c.risk_flags.append("custom_item")
    else:                                                        # library or adapt
        item.resolution, item.resolved_to = "feature", talk.feature_ids[0]
        for fid in talk.feature_ids:
            grounding.add_match(c, cat, fid, source, item)
    release_facts(c, talk, cat)


def custom_capability(talk: WishTalk, cat: Catalogue) -> str | None:
    """A custom part whose agreed name or description needs something FORGE never builds (payments, login), found by
    the checks that already exist (D-309, W-26): the capability's own phrases (grounding._phrase_capability) and its
    `nameParts` (the plan check on record types and routes). What it will not do (cannot_promise) is not read."""
    from agents.planning.checks import forbidden_capability     # here: planning imports this package
    text = f"{talk.agreed_name or ''} {talk.agreed_description or ''}"
    found = grounding._phrase_capability(text, cat) or forbidden_capability(text, cat)
    return found if found in cat.impossible_capabilities() else None      # D-461: only impossible ones refuse


def talk_for(c: ClarificationState, item_id: str | None) -> WishTalk | None:
    return next((t for t in c.wish_talks if t.item_id == item_id), None)


# ---------------------------------------------------------------- later turns: the owner typed an answer (D-308)
NOT_UNDERSTOOD = "We could not use your last answer for this. Please tell us what it should do on your site."
ONE_MORE = "Thanks. One more question so we get it right."


def _plain(text: str | None, limit: int = 200) -> str | None:
    """Model text shown to the owner: one line, no tags, capped; None when empty or not plain."""
    clean = " ".join((text or "").split())[:limit]
    return clean if clean and "<" not in clean else None


def owner_replies(talk: WishTalk) -> list[str]:
    return [t.text for t in talk.turns if t.who == "owner"]


def ask_again(talk: WishTalk, question: str | None, note: str) -> None:
    """FORGE's next question about the wish; never the same question twice (plan 3, "stuck" owner)."""
    asked = {" ".join(t.text.lower().split()) for t in talk.turns if t.who == "forge"}
    said = " ".join(talk.owner_words.split())[:80]
    options = [question_text(question, talk.owner_words) if question else None,
               f'You asked for "{said}". What should it do on your site?',
               f'Tell us in one sentence what "{said}" is for, so we can add the right thing.']
    text = next((q for q in options if q and " ".join(q.lower().split()) not in asked), options[-1])
    if question and text != options[0]:
        fallback_decided("wish_question", f"'{said[:40]}': the same question again, a new one used")
    talk.turns.append(WishTurn(who="forge", text=text, decision="ask_what_you_mean", note=note,
                               at=datetime.now(timezone.utc)))


def apply_turn(c: ClarificationState, item_id: str, out: WishTurnDecision | None, request_text: str, cat: Catalogue,
               new_facts: list[BusinessFact] = ()) -> None:
    """
    The model's decision on the owner's latest typed reply (already the talk's last turn), checked and applied
    (plan 2.5, 3). out None: the output was broken twice, so the turn counts as "not understood". Code does not judge
    the words: it checks ids and quotes, and asks again (never the same question) or settles the wish.
    """
    item = next(i for i in c.requested_items if i.item_id == item_id)
    talk = talk_for(c, item_id)
    replies = owner_replies(talk)
    if out is None or not out.understood:
        if out is None:
            fallback_decided("wish_turn", f"'{talk.owner_words[:40]}': no usable output, not understood")
        ask_again(talk, out.question if out else None, NOT_UNDERSTOOD)
    else:
        raw = WishFit(decision=out.fit_decision, feature_ids=out.feature_ids, evidence=out.evidence,
                      question=out.question, reason=_plain(out.reason), build=out.build,
                      agreed_name=_plain(out.agreed_name, 80), agreed_description=_plain(out.agreed_description, 400),
                      adapt_change=_plain(out.adapt_change), cannot_promise=out.cannot_promise,
                      capability_id=out.capability_id)
        if raw.decision == "accept_with_reason" and not out.owner_explained:   # its own fields must agree
            fallback_decided("wish_check", f"'{talk.owner_words[:40]}': accept -> ask (owner_explained is false)")
            raw.decision = "ask_what_you_mean"
        fit = check(raw, talk.owner_words, [request_text, talk.owner_words, *replies], replies, cat)
        if out.owner_explained and any(grounding.evidence_found(q, r) for q in fit.evidence for r in replies):
            talk.explained = True
        _changed_mind(talk, out.changed_mind, replies)
        if fit.reason:
            talk.reason = fit.reason
        if fit.decision == "ask_what_you_mean":
            talk.feature_ids = fit.feature_ids or talk.feature_ids     # the buttons: what the owner might mean
            ask_again(talk, fit.question, fit.reason or ONE_MORE)
        else:
            item.fit = fit
            talk.feature_ids, talk.build, talk.capability_id = fit.feature_ids, fit.build, fit.capability_id
            talk.agreed_name, talk.agreed_description = fit.agreed_name, fit.agreed_description
            talk.adapt_change, talk.cannot_promise = fit.adapt_change, list(fit.cannot_promise)
            settle(c, item, talk, fit.decision, cat)
    _add_facts(c, talk, list(new_facts), cat)


def _changed_mind(talk: WishTalk, words: str | None, replies: list[str]) -> None:
    """Keep "You first said X, then Y" only when Y is really in a reply; X is what the owner said before it."""
    if not words or not words.strip():
        return
    where = [n for n, r in enumerate(replies) if grounding.evidence_found(words, r)]
    if where:
        talk.changed_mind = " ".join(words.split())[:160]
        talk.first_said = replies[where[-1] - 1] if where[-1] > 0 else talk.owner_words


def _add_facts(c: ClarificationState, talk: WishTalk, facts: list[BusinessFact], cat: Catalogue) -> None:
    """Facts from a reply join the profile. One that could add a feature (catalogue impliedBy) waits like the wish's
    own facts until the wish is settled on a feature that uses it (plan 2.5 check 7)."""
    if not facts:
        return
    from agents.clarification import profile           # here: profile is not needed by the rest of this module
    profile.merge(c, facts)
    implying = {key for f in cat.features.values() for key, _ in f.implied_by}
    for fact in facts:
        if fact.key in implying and fact.key not in talk.held_facts:
            fact.sure = False
            talk.held_facts.append(fact.key)
    if talk.status == "settled":
        release_facts(c, talk, cat)


def run_out(c: ClarificationState, item_id: str, cat: Catalogue, why: str) -> None:
    """No follow-up left (plan 3, "when the follow-ups run out"): the owner explained at least once and the wish names
    a library feature -> added as asked (the owner has the last word); otherwise left out and told."""
    item = next(i for i in c.requested_items if i.item_id == item_id)
    talk = talk_for(c, item_id)
    literal = item.candidate_feature_id if item.candidate_feature_id in cat.features else None
    if talk.explained and literal:
        talk.feature_ids, talk.build = [literal], "library"
        item.fit = WishFit(decision="accept_with_reason", feature_ids=[literal], reason=talk.reason)
        settle(c, item, talk, "accept_with_reason", cat)
        return
    leave_out(c, item_id, why)


def answer_by_button(c: ClarificationState, item_id: str, option_id: str, label: str, cat: Catalogue,
                     source: str = "user_confirmed") -> None:
    """The owner pressed a suggested feature or "Leave it out" (no model call)."""
    item = next(i for i in c.requested_items if i.item_id == item_id)
    talk = talk_for(c, item_id)
    if not talk.turns or talk.turns[-1].who != "owner":          # a typed answer is already recorded
        talk.turns.append(WishTurn(who="owner", text=label, at=datetime.now(timezone.utc)))
    if option_id == LEAVE_OUT:
        settle(c, item, talk, "owner_drops", cat)
        return
    talk.feature_ids, talk.build, talk.reason = [option_id], "library", None   # a pressed button needs no reason
    settle(c, item, talk, "map_to_feature", cat, source)


def leave_out(c: ClarificationState, item_id: str, why: str) -> None:
    """"You decide", or no question left for this wish: it is left out and the owner is told (an assumption)."""
    item = next(i for i in c.requested_items if i.item_id == item_id)
    talk = talk_for(c, item_id)
    talk.status, talk.outcome = "settled", "left_out"
    item.resolution, item.resolved_to = "left_out", None
    c.assumptions.append(Assumption(
        text=f'"{talk.owner_words}" left out',
        reason=f"{why} Use Change to tell us what it is for and we'll add it.",
        default_applied="left_out"))


def close_spent(c: ClarificationState, max_followups: int, cat: Catalogue) -> None:
    """An open talk whose follow-ups are used up and still not settled ends by the "ran out" rule (run_out)."""
    for talk in c.wish_talks:
        if talk.status == "open" and talk.follow_ups_used >= max_followups:
            run_out(c, talk.item_id, cat, "We could not work out what it should do.")


# ---------------------------------------------------------------- facts held back (plan 2.5 check 7)
def _overlaps(a: str, b: str) -> bool:
    return bool(a.strip() and b.strip()) and (grounding.evidence_found(a, b) or grounding.evidence_found(b, a))


def hold_facts(c: ClarificationState, item: RequestedItem, talk: WishTalk) -> None:
    """A sure fact said in the wish's own words ("I also want delivery") waits until the wish is settled, so
    add_implied cannot add a feature behind the talk's back."""
    for fact in c.profile:
        if fact.sure and _overlaps(fact.owner_words, item.evidence or item.text):
            fact.sure = False
            talk.held_facts.append(fact.key)


def release_facts(c: ClarificationState, talk: WishTalk, cat: Catalogue) -> None:
    """A held fact becomes sure again only when a feature the wish settled on uses it (catalogue impliedBy)."""
    used = {key for fid in talk.feature_ids if fid in cat.features for key, _ in cat.features[fid].implied_by}
    for fact in c.profile:
        if fact.key in talk.held_facts and fact.key in used and talk.outcome in ("mapped", "accepted", "fits"):
            fact.sure = True
