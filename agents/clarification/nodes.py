# D:\FYP\FORGE-1\agents\clarification\nodes.py
"""
Clarification Agent nodes (v6 Section 7). Each node is thin: it copies its state slice, calls the
modules that hold the rules (grounding, slots, brief, acceptance) or the LLM gateway, and returns
the updated slices. Nodes never write to the database (D-133).

Interrupt nodes (ask_user, await_confirmation) do nothing with side effects before interrupt(),
because LangGraph re-runs a node from its first line when the run resumes (D-122).
"""
from datetime import datetime, timezone
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.types import interrupt

from agents.catalogue import Catalogue, load_catalogue
from agents.clarification import acceptance, grounding, intent, policy, profile, prompts, slots, wish
from agents.clarification import brief as briefs
from agents.clarification.schemas import (
    ChatAnswer, PromiseFindings, NO_VISITOR_ACTION, AnswerInterpretation, BriefReview, ConfirmationDecision, EditInterpretation, WishTurnDecision,
    IntakeOutput, GeneratedTests, UserAnswer,
)
from agents import reference_style, theming
from agents.fallback_log import differs, fallback_decided
from agents.planning import data_patterns
from agents.clarification.tools import ShowSummary, Toolbox
from agents import gateway
from agents.gateway import (
    AgentMessage, run_agent_turn,
    SPENDING_LIMIT, SPENDING_LIMIT_MESSAGE, CallUsage, InvalidOutputError, ModelCallError, call_structured, usage_of,
)
from agents.state import (
    Assumption, BriefCheck, ChatTurn, ClarificationState, ClarifiedBrief, FailureInfo, GraphState, Limits,
    UsageSummary, WishTurn, budget_left, can_freeze, sum_usage,
)

TASK = "clarification"

FAILURE_MESSAGES = {   # D-121: three categories, three different messages
    "understanding": "We couldn't understand the request. Please describe your website in a sentence or two.",
    "missing_info": "We still need a few details before we can build your website.",
    "system": "FORGE had a technical problem. Your request was fine. Please try again in a few minutes.",
}


# ---------------------------------------------------------------- helpers
def _ctx(state: GraphState) -> tuple[ClarificationState, Limits, Catalogue]:
    return state["clarification"].model_copy(deep=True), state["run_config"].limits, load_catalogue()


def _fail(c: ClarificationState, node: str, category: str, detail: str | None = None,
          missing: list[str] | None = None) -> ClarificationState:
    message = SPENDING_LIMIT_MESSAGE if detail == SPENDING_LIMIT else FAILURE_MESSAGES[category]
    if missing:
        message += " Please start again and include: " + "; ".join(missing) + "."
    c.failure = FailureInfo(node=node, category=category, message=message, detail=detail,
                            missing=missing or [], at=datetime.now(timezone.utc))
    c.status = "failed"
    return c


def _call(state: GraphState, c: ClarificationState, schema, system: str, user: str) -> tuple[Any, UsageSummary]:
    """One gateway call; counts it against the budget even when it fails. If the model cannot be reached at all,
    the ModelCallError is not caught by the steps: the run stops before the step, its checkpoint stays, and the
    user can continue it later (persistence plan). Output the model got wrong twice (InvalidOutputError) is
    handled by each step."""
    usage = CallUsage()
    try:
        result, usage = call_structured(TASK, schema, system, user, budget_left(state))
        return result, _summary(usage)
    finally:
        c.calls_used += max(usage.calls, 1)


def _spent(error: BaseException) -> UsageSummary:
    """What a failed call spent before it raised: billed all the same, so it counts toward the run total (D-273)."""
    return _summary(usage_of(error))


def _summary(u: CallUsage) -> UsageSummary:
    return UsageSummary(calls=u.calls, prompt_tokens=u.prompt_tokens, completion_tokens=u.completion_tokens,
                        unknown_token_calls=u.unknown_token_calls, total_latency_ms=u.latency_ms,
                        estimated_cost_usd=u.cost_usd)


def _prompt(state: GraphState) -> str:
    return prompts.sanitise(state["request"].prompt, prompts.MAX_PROMPT_CHARS)[0]


def _pending_question(c: ClarificationState):
    return next(q for q in c.questions if q.question_id == c.pending_question_id)


def question_payload(q, max_questions: int, reask: bool = False) -> dict:
    """What the client sees for a question (v6 Section 4). `reask`: the last answer did not fill this slot (D-153).
    A wish question (kind M) may also carry `context` (FORGE's last question and the owner's reply) and `note` (why
    the last answer was not enough); both are left out when empty, so other questions look as before (D-308)."""
    payload = {
        "type": "question",
        "question_id": q.question_id, "number": q.number, "max_questions": max_questions, "reask": reask,
        "kind": q.kind, "slot": q.slot, "text": q.text,
        "options": [o.model_dump() for o in q.options],
        "multi_select": q.multi_select, "max_selections": q.max_selections,
        "allow_you_decide": q.allow_you_decide, "allow_other_text": q.allow_other_text,
    }
    if q.context:
        payload["context"] = q.context
    if q.note:
        payload["note"] = q.note
    return payload


def confirmation_view(state: GraphState) -> dict:
    c, limits = state["clarification"], state["run_config"].limits
    edit_allowed = chat_messages_left(c, limits) > 0 if limits.chat_agent else slots.free_text_allowed(c, limits)
    return briefs.confirmation_payload(state["brief"], c, limits, edit_allowed=edit_allowed)


# ---------------------------------------------------------------- the chat agent (forge-chatbot Day 5, D-315)
SUMMARY_LINE = "Here is the summary of your site. Check it, then press Confirm, or tell me what to change."
STUCK_LINE = ("I could not finish thinking that through. Could you say it another way, or tell me the one thing you most "
              "want on the site?")


def chat_messages_left(c: ClarificationState, limits: Limits) -> int:
    """Owner messages still allowed: the first request counts as one."""
    return max(0, limits.max_chat_messages - 1 - sum(1 for t in c.chat if t.who == "owner"))


def chat_payload(state: GraphState) -> dict:
    """What the client sees while the chat waits for the owner (forge-chatbot plan 5.9)."""
    c, limits = state["clarification"], state["run_config"].limits
    last = next((t for t in reversed(c.chat) if t.who == "forge"), None)
    first = [{"who": "owner", "text": _prompt(state)}]
    return {
        "type": "chat",
        "messages": first + [{"who": t.who, "text": t.text, "quick_replies": t.quick_replies} for t in c.chat],
        "quick_replies": list(last.quick_replies) if last and c.chat[-1] is last else [],
        "owner_messages_left": chat_messages_left(c, limits),
        "max_messages": limits.max_chat_messages,
    }


def _chat_history(request: str, c: ClarificationState) -> list[AgentMessage]:
    """The chat as the model reads it: owner words inside <user_text> tags. Tool calls of earlier turns are not kept; the
    draft in the instructions shows what they saved."""
    wrap = lambda text: f"<user_text>\n{text}\n</user_text>"       # noqa: E731
    messages = [AgentMessage(role="user", content=wrap(request))]
    for t in c.chat:
        messages.append(AgentMessage(role="user", content=wrap(t.text)) if t.who == "owner"
                        else AgentMessage(role="assistant", content=t.text))
    return messages


def _promise_check(state: GraphState, c: ClarificationState, cat: Catalogue, limits: Limits, tb: Toolbox,
                   spent: list[UsageSummary]):
    """The check before the summary (plan 5.5, check 4): one small model call reads the chat and the draft and lists what
    FORGE promised and did not save, what the owner asked and nobody covered, and a yes said to a cannot. The first
    `max_promise_checks` findings go back to the agent to fix; after that they are shown as "please check" notes."""
    def check(_c: ClarificationState, brief) -> list[str]:
        c.promise_checks += 1
        talk = [("owner", _prompt(state))] + [(t.who, t.text) for t in c.chat]
        try:
            out, usage = _call(state, c, PromiseFindings, prompts.PROMISE_SYSTEM,
                               prompts.promise_user(talk, tb.view_draft(None).content, cat.unsupported_summary()))
        except InvalidOutputError as error:                 # a broken check never blocks the owner
            spent.append(_spent(error))
            return []
        spent.append(usage)
        findings = ([f"you told the owner yes, but it is not saved: {x}" for x in out.said_yes_not_saved]
                    + [f"the owner asked for it and it is neither saved nor told as not included: {x}" for x in out.asked_not_covered]
                    + [f"you said yes to something on the cannot list: {x}" for x in out.said_yes_to_cannot])
        if c.promise_checks <= limits.max_promise_checks:
            return findings + ["Fix these with tools or tell the owner, then call show_summary again."] * bool(findings)
        c.assumptions += [Assumption(text=f"Please check: {x}", reason="Found when the summary was prepared.") for x in findings]
        return []
    return check


def _progress_writer():
    """Sends a plain line to the screen's progress stream (D-233); nothing when the graph is not streaming."""
    try:
        writer = get_stream_writer()
    except RuntimeError:                                   # outside a graph run (scripts)
        return None
    return lambda message: writer({"agent": "clarification", "message": message})


FRONT_MAX_CHARS = 120      # a longer owner message always goes to the agent (D-331); length is no word list


def _stream_writer():
    """Sends text as it is written to the screen's stream (D-331); nothing when the graph is not streaming."""
    try:
        writer = get_stream_writer()
    except RuntimeError:
        return None
    return lambda text: writer({"agent": "clarification", "stream": text})


def _front_reply(c: ClarificationState, limits: Limits, request: str, has_summary: bool) -> tuple[str, CallUsage] | None:
    """Small talk answered by a fast model (D-331): a model reads the newest message and either answers it or hands over
    to the agent. No tools, so it can change nothing; it sees only the last few messages. None: the agent answers."""
    if has_summary or not gateway.front_enabled() or (c.chat and chat_messages_left(c, limits) == 0):
        return None                                        # the summary is open or the chat is at its end: the agent handles it
    if any(t.who == "forge" for t in c.chat):
        return None      # FORGE has asked something, so the owner's message answers it: the agent must read it (D-337)
    newest = c.chat[-1].text if c.chat and c.chat[-1].who == "owner" else request
    if len(newest) > FRONT_MAX_CHARS:                      # a long message is a real request, never small talk
        return None
    talk = _chat_history(request, c)[-5:]
    if talk[0].role != "user":
        talk = talk[1:]
    emit = _stream_writer() or (lambda text: None)
    text, usage = gateway.stream_reply("clarification_front", prompts.FRONT_SYSTEM, talk, emit, hold=prompts.FRONT_HANDOFF[:2])
    return None if text is None else (" ".join(text.split()), usage)


def agent_turn(state: GraphState) -> dict:
    """One turn of the chat (D-315): the agent reads the chat and the draft, calls tools and either asks the owner,
    opens the summary or ends the chat. Everything it saves is on a copy, so a turn that fails halfway changes nothing.
    The pause for the owner is the next node, so a resume never runs the model again."""
    c, limits, cat = _ctx(state)
    request = _prompt(state)
    if not c.chat and (category := policy.code_guard(policy.mask_private(state["request"].prompt))):
        return {"clarification": _reply(c, "prohibited", "", category)}          # D-255, layer 1, as in intake
    tb = Toolbox(c, cat, limits, request)
    spent: list[UsageSummary] = []
    tb.promise_check = _promise_check(state, c, cat, limits, tb, spent)
    tb.notify = _progress_writer()
    previous = state.get("brief")
    c.status = "analysing"

    front = _front_reply(c, limits, request, state.get("brief") is not None)
    if front is not None:                                                          # a greeting: no agent, no tools (D-331)
        c.chat.append(ChatTurn(who="forge", text=front[0], at=datetime.now(timezone.utc)))
        c.status = "awaiting_answer"
        return {"clarification": c, "usage": sum_usage(_summary(front[1]), None)}

    if chat_messages_left(c, limits) == 0 and c.chat:                              # the message limit: summary with defaults
        tb.promise_check = None
        c.assumptions.append(Assumption(text="The chat limit was reached, so FORGE filled any gaps with defaults",
                                        reason="Nothing was left to ask. Check the summary; it cannot be changed further."))
        if (result := tb.show_summary(ShowSummary())).content.startswith("Not saved"):
            missing = slots.apply_defaults(c, cat, limits)
            result = tb.show_summary(ShowSummary())
            if result.content.startswith("Not saved"):
                return {"clarification": _fail(c, "agent_turn", "missing_info", result.content, missing=missing or None)}
        text, stopped, ender = "", "tool", "show_summary"
        usage = UsageSummary()
    else:
        system = prompts.chat_system(cat, profile.key_help(), tb.view_draft(None).content)
        turn = run_agent_turn("clarification_chat", system, _chat_history(request, c), tb.specs(), tb.run,
                              max_steps=limits.max_chat_steps, budget_usd=budget_left(state),
                              last_step_tools={"ask_owner", "show_summary"},    # never end a turn with nothing said (D-335)
                              stream_to=("ask_owner", "message", stream) if (stream := _stream_writer()) else None)   # D-336
        usage = _summary(turn.usage)
        text, stopped, ender = turn.text, turn.stopped_by, turn.ender
    total = sum_usage(usage, None)
    for part in spent:
        total = sum_usage(total, part)
    update: dict = {"clarification": c, "usage": total}

    if stopped == "budget":
        update["clarification"] = _fail(c, "agent_turn", "system", SPENDING_LIMIT)
    elif c.reply is not None:                                                       # end_not_a_website
        c.chat.append(ChatTurn(who="forge", text=c.reply.message, at=datetime.now(timezone.utc)))
    elif tb.brief is not None:                                                      # show_summary passed every check
        tb.brief.version = previous.version + 1 if previous else 1
        c.check = BriefCheck(passed=True)
        c.status = "checking"
        c.chat.append(ChatTurn(who="forge", text=" ".join(text.split()) or SUMMARY_LINE, at=datetime.now(timezone.utc)))
        update["brief"] = tb.brief
    else:
        message = tb.outbox.message if tb.outbox else (" ".join(text.split()) if stopped == "text" and text.strip() else STUCK_LINE)
        c.chat.append(ChatTurn(who="forge", text=message, quick_replies=tb.outbox.quick_replies if tb.outbox else [],
                               at=datetime.now(timezone.utc)))
        c.status = "awaiting_answer"
    return update


def await_owner(state: GraphState) -> dict:
    """Interrupt only: the chat waits for the owner's message (a typed message or the text of a button). Nothing before
    interrupt() changes anything, because a resume runs this node again from its first line (D-122)."""
    raw = interrupt(chat_payload(state), response_schema=ChatAnswer)
    answer = ChatAnswer.model_validate(raw if isinstance(raw, dict) else raw.model_dump())
    c = state["clarification"].model_copy(deep=True)
    clean, flags = prompts.sanitise(answer.text, prompts.MAX_PROMPT_CHARS)
    c.input_flags += [f for f in flags if f not in c.input_flags]
    if category := next((f.split(":", 1)[1] for f in flags if f.startswith("prohibited:")), None):
        return {"clarification": _reply(c, "prohibited", "", category)}
    if clean:
        c.chat.append(ChatTurn(who="owner", text=" ".join(clean.split()), at=datetime.now(timezone.utc)))
        c.status = "analysing"
    return {"clarification": c}


# ---------------------------------------------------------------- N0 - N2
def load_resources(state: GraphState) -> dict:
    c = state["clarification"].model_copy(deep=True)
    try:
        load_catalogue()
    except Exception as error:   # missing or inconsistent data files
        return {"clarification": _fail(c, "load_resources", "system", str(error))}
    if not c.slots:
        c.slots = slots.init_slots()
    c.status = "analysing"
    return {"clarification": c}


def sanitise_input(state: GraphState) -> dict:
    c = state["clarification"].model_copy(deep=True)
    _, flags = prompts.sanitise(state["request"].prompt, prompts.MAX_PROMPT_CHARS)
    c.input_flags += [f for f in flags if f not in c.input_flags]
    return {"clarification": c}


def _reply(c: ClarificationState, kind: str, text: str, category: str | None = None) -> ClarificationState:
    """Not a website request (or one FORGE will not build, D-255): a fixed reply, no build run (D-150)."""
    c.is_website_request = False
    c.reply = intent.reply_for(kind, text, category)
    c.status = "replied"
    return c


def areas(names: list[str]) -> list[str]:
    """Delivery areas as the owner wrote them: trimmed, no repeats, at most 20 of 60 characters (D-269)."""
    out = {" ".join(n.split())[:60]: None for n in names if n and n.strip()}
    return list(out)[:20]


def intake(state: GraphState) -> dict:
    c, limits, cat = _ctx(state)
    if category := policy.code_guard(policy.mask_private(state["request"].prompt)):     # D-255, layer 1
        return {"clarification": _reply(c, "prohibited", "", category)}
    text = _prompt(state)
    obvious = intent.prefilter(text)          # greetings and word-less text: no model call (D-151)
    if obvious:
        return {"clarification": _reply(c, obvious, text)}
    try:
        business, features, unsupported = prompts.fit_blocks(c, cat)                     # D-306
        out, usage = _call(state, c, IntakeOutput, prompts.INTAKE_SYSTEM,
                           prompts.intake_user(text, features, unsupported, profile.key_help(),
                                                data_patterns.switch_help(), business))
    except InvalidOutputError as error:
        return {"clarification": _fail(c, "intake", "understanding", str(error)), "usage": _spent(error)}

    if out.message_kind != "website_request":    # N3: greeting, question about FORGE, off-topic, unclear
        return {"clarification": _reply(c, out.message_kind, text, out.prohibited_category), "usage": usage}
    c.is_website_request = True

    c.detected_language, c.romanized = out.detected_language, out.romanized
    c.is_business, c.business_type, c.goal, c.style_hint = out.is_business, out.business_type, out.goal, out.style_hint
    c.audience = out.audience
    c.visitor_details = [" ".join(d.split())[:60] for d in out.visitor_details if d.strip()][:10]   # D-246
    c.service_areas = areas(out.service_areas)                                                       # D-269
    c.profile, fact_flags = profile.facts_from_model(out.facts, text)                                # Day 1: record only
    c.business_words, c.core_feature_id = grounding.business_from_model(out, text, cat)               # D-306
    c.input_flags += fact_flags
    c.personality = out.personality if out.personality in theming.PERSONALITIES else None
    c.hue_family = out.hue_family if out.hue_family in theming.HUE_FAMILIES else None
    # A hex code in the user's own words wins over the model's reading of it (D-158).
    c.brand_colour = theming.find_hex(text) or theming.normalise_hex(out.brand_colour)
    c.prefers_dark = out.prefers_dark
    c.reference_url = reference_url(out.reference_link, text)     # 'make it look like www.example.com' (D-165)
    if out.purpose_known and (out.business_type or out.goal):
        purpose = slots.get_slot(c, "purpose")
        purpose.status, purpose.values, purpose.source = "answered", [out.business_type or out.goal], "user_stated"
    if out.no_visitor_actions:
        actions = slots.get_slot(c, "visitor_actions")
        actions.status, actions.values, actions.source = "answered", [NO_VISITOR_ACTION], "user_stated"
    dropped = grounding.items_from_model(c, out.items, text, cat)                  # D-307: with the fit judgement
    c.input_flags += dropped
    if dropped:
        c.risk_flags.append("dropped_unverified_item")
    return {"clarification": c, "usage": usage}


def reference_url(model_link: str | None, text: str) -> str | None:
    """The model's reference link when the user's words hold it (D-305); else the old address pattern decides, and the
    log says so, so paid runs show whether the pattern is still needed."""
    found, given = reference_style.find_url(text), reference_style.link_from_model(model_link, text)
    if given is None and found:
        fallback_decided("reference_link", found)
    elif given and given.lower() != (found or "").lower():
        differs("reference_link", f"model '{given}', pattern '{found}'")
    return given or found


def _read_reference(c: ClarificationState, url: str) -> None:
    """Read one page of the site (separate browser process). A failure is a notice, never a failed run."""
    c.theme_source_tries["website"] = c.theme_source_tries.get("website", 0) + 1
    try:
        c.reference_style = reference_style.read_reference(url)
        c.reference_url = c.reference_style["url"]
        c.theme_notice = None
    except reference_style.ReferenceSiteError as error:
        c.theme_notice = f"{error} You can upload a screenshot of the site instead."


def read_reference(state: GraphState) -> dict:
    """N2b: when the request names a website to look like, read its style once (D-165)."""
    c = state["clarification"]
    if not c.reference_url or c.reference_style or c.theme_source_tries.get("website"):
        return {}
    c = c.model_copy(deep=True)
    _read_reference(c, c.reference_url)
    return {"clarification": c}


# ---------------------------------------------------------------- N4 - N8
def ground_items(state: GraphState) -> dict:
    c, limits, cat = _ctx(state)
    spent = _judge_wishes(state, c, cat, limits)
    grounding.ground_items(c, cat, limits)
    slots.fill_slots_from_items(c)
    c.status = "analysing"
    return {"clarification": c, "usage": spent} if spent else {"clarification": c}


def _judge_wishes(state: GraphState, c: ClarificationState, cat: Catalogue, limits: Limits) -> UsageSummary | None:
    """
    D-310: a wish with no usable fit judgement (none given, or "fits" while two features are equally likely) is not
    taken as "fits" and never goes to the old fixed question: the model takes one more look with the wish call (the
    first turn of a talk, so its question is in its own words). No call left or output broken twice: unsure, so ask.
    Only while Limits.wish_talk is on.
    """
    if not limits.wish_talk:
        return None
    total = None
    for item in c.requested_items:
        why = wish.needs_judgement(item, cat)
        if not why:
            continue
        fallback_decided("wish_fit", f"'{(item.evidence or item.text)[:40]}': {why}, the model judges it again")
        if not slots.free_text_allowed(c, limits):
            item.fit = wish.unjudged(item, cat, "no model call left")
            continue
        business, features, unsupported = prompts.fit_blocks(c, cat)
        user = prompts.wish_user(_prompt(state), item.evidence or item.text, [], 0, limits.max_wish_followups,
                                 wish.suggested(item, cat), business, features, unsupported, profile.key_help())
        try:
            out, usage = _call(state, c, WishTurnDecision, prompts.WISH_SYSTEM, user)
            item.fit = wish.from_decision(out, item, [_prompt(state), item.evidence or item.text], cat)
        except InvalidOutputError as error:
            item.fit = wish.unjudged(item, cat, "no usable output")
            usage = _spent(error)
        total = sum_usage(total, usage)
    return total


def select_question(state: GraphState) -> dict:
    c, limits, cat = _ctx(state)
    action, value = slots.select_next(c, cat, limits)
    if action == "ask":
        if value.kind == "M":                                 # one more follow-up used for this wish (D-307)
            wish.talk_for(c, value.slot.removeprefix("item:")).follow_ups_used += 1
        c.questions.append(value)
        c.pending_question_id = value.question_id
        c.status = "awaiting_answer"
    elif action == "draft":
        c.status = "drafting"
    elif missing := slots.apply_defaults(c, cat, limits):    # questions used up: stated defaults (D-219)
        _fail(c, "select_question", "missing_info", missing=missing)
    else:
        c.status = "drafting"
    return {"clarification": c}


def ask_user(state: GraphState) -> dict:
    """Interrupt only (N7)."""
    c = state["clarification"]
    q = _pending_question(c)
    reask = sum(1 for other in c.questions if other.slot == q.slot) > 1
    payload = question_payload(q, state["run_config"].limits.max_questions, reask)
    raw = interrupt(payload, response_schema=UserAnswer)
    answer = UserAnswer.model_validate(raw if isinstance(raw, dict) else raw.model_dump())
    c = c.model_copy(deep=True)
    q = _pending_question(c)
    q.answer_kind, q.answer_option_ids = answer.kind, answer.option_ids
    if answer.text:
        q.answer_text = prompts.sanitise(answer.text, prompts.MAX_ANSWER_CHARS)[0]
    return {"clarification": c}


def interpret_answer(state: GraphState) -> dict:
    c, limits, cat = _ctx(state)
    q = _pending_question(c)
    answer = UserAnswer(question_id=q.question_id, kind=q.answer_kind or "other",
                        option_ids=q.answer_option_ids, text=q.answer_text)
    c.questions_used += 1
    c.pending_question_id = None
    c.status = "analysing"
    update: dict = {"clarification": c}

    if slots.validate_answer(q, answer):
        return update                       # not usable: the same gap is asked again (counts as a question)
    if answer.kind == "option":
        slots.apply_option_answer(c, q, answer.option_ids, cat)
    elif answer.kind == "you_decide":
        slots.apply_you_decide(c, q, cat)
    else:
        if not slots.free_text_allowed(c, limits):
            return update
        clean, flags = prompts.sanitise(answer.text or "", prompts.MAX_ANSWER_CHARS)
        c.input_flags += [f for f in flags if f not in c.input_flags]
        c.risk_flags.append("free_text_answer")
        talk = wish.talk_for(c, q.slot.removeprefix("item:")) if q.kind == "M" else None
        if talk and talk.status == "open":
            # D-308: the typed words are read by the wish call, which sees the whole talk, instead of the answer call
            talk.turns.append(WishTurn(who="owner", text=" ".join(clean.split()), at=datetime.now(timezone.utc)))
            if spent := _wish_turn(state, c, talk, clean, cat, limits):
                update["usage"] = spent
            return update
        options = [o.model_dump(include={"option_id", "label"}) for o in q.options]
        try:
            out, usage = _call(state, c, AnswerInterpretation, prompts.ANSWER_SYSTEM,
                               prompts.answer_user(q.text, options, clean, cat.feature_summary(), profile.key_help()))
        except InvalidOutputError as error:   # other ModelCallErrors pause the run (persistence plan)
            return {"clarification": _fail(c, "interpret_answer", "system", str(error)), "usage": _spent(error)}
        update["usage"] = usage
        if out.understood:
            allowed = [o for o in out.option_ids if o in {opt.option_id for opt in q.options}]
            if q.kind == "G":                     # D-261: only the business label is taken
                if out.business_type:
                    c.business_type, c.is_business = out.business_type[:60], True
            elif q.kind == "A" and (out.business_type or out.goal):
                c.business_type, c.goal = out.business_type or c.business_type, out.goal or c.goal
                if out.is_business is not None:
                    c.is_business = out.is_business
                purpose = slots.get_slot(c, "purpose")
                purpose.status, purpose.values, purpose.source = "answered", [c.business_type or c.goal], "user_confirmed"
            elif allowed:
                slots.apply_option_answer(c, q, allowed if q.multi_select else allowed[:1], cat)
            if q.kind in ("C", "M"):
                pass                      # the typed words belong to the item asked about, handled below
            elif out.new_items:
                c.input_flags += grounding.items_from_model(c, out.new_items, answer.text or "")
            new_facts, fact_flags = profile.facts_from_model(out.facts, clean, source="answered")   # Day 2
            profile.merge(c, new_facts)
            c.input_flags += fact_flags
            _details_and_areas(c, out.visitor_details, out.service_areas)                         # D-308
        if q.kind == "C":
            # "None of these fit, I'll type my own": the typed words end the question (friend test B6, D-301). They
            # describe the very item asked about, so they are not a new item that would be asked about again.
            item = next((i for i in c.requested_items if f"item:{i.item_id}" == q.slot), None)
            if item and item.resolution in ("unresolved", "ambiguous"):
                item.resolution, item.resolved_to = "custom", None
                item.text = " ".join(clean.split())[:160] or item.text
                if "custom_item" not in c.risk_flags:
                    c.risk_flags.append("custom_item")

    if c.out_of_scope:
        c.status = "out_of_scope"
    return update


def _details_and_areas(c: ClarificationState, details: list[str], places: list[str]) -> None:
    """What visitors must tell the owner and the areas served, from a typed answer: added to what is known, with the
    same trimming as the first reading (D-246, D-269, D-308)."""
    c.visitor_details = list(dict.fromkeys(c.visitor_details + [" ".join(d.split())[:60] for d in details
                                                                  if d.strip()]))[:10]
    if places:
        c.service_areas = areas(c.service_areas + places)


def _wish_turn(state: GraphState, c: ClarificationState, talk, clean: str, cat: Catalogue,
               limits: Limits) -> UsageSummary | None:
    """A typed reply on a wish (kind M, D-308): the model reads the business, the features, the first request and the
    whole talk and returns a decision; wish.apply_turn checks and applies it. Output broken twice is a "not
    understood" turn with a fallback question, never a failed run."""
    business, features, unsupported = prompts.fit_blocks(c, cat)
    turns = [(t.who, t.text) for t in talk.turns]
    user = prompts.wish_user(_prompt(state), talk.owner_words, turns, talk.follow_ups_used, limits.max_wish_followups,
                             talk.feature_ids, business, features, unsupported, profile.key_help())
    try:
        out, usage = _call(state, c, WishTurnDecision, prompts.WISH_SYSTEM, user)
    except InvalidOutputError as error:
        wish.apply_turn(c, talk.item_id, None, _prompt(state), cat)
        return _spent(error)
    new_facts = []
    if out.understood:
        new_facts, fact_flags = profile.facts_from_model(out.facts, clean, source="answered")
        c.input_flags += fact_flags
        _details_and_areas(c, out.visitor_details, out.service_areas)
    wish.apply_turn(c, talk.item_id, out, _prompt(state), cat, new_facts)
    return usage


# ---------------------------------------------------------------- N9 - N11
def draft_brief(state: GraphState) -> dict:
    c, limits, cat = _ctx(state)
    grounding.add_implied(c, cat)                        # Day 3: a fact the owner gave may need a feature
    grounding.propose_extras(c, cat, limits)
    previous = state.get("brief")
    brief = briefs.draft_brief(c, cat, version=previous.version if previous else 1)
    c.status = "checking"
    return {"clarification": c, "brief": brief}


def _implied_by_facts(c: ClarificationState, cat: Catalogue, feature_id: str) -> bool:
    return grounding.implied(c, cat.features[feature_id])


def check_brief(state: GraphState) -> dict:
    c, limits, cat = _ctx(state)
    brief = state["brief"]
    issues = briefs.code_checks(brief, c, cat, limits)
    update: dict = {"clarification": c}

    review_notes: list[str] = []
    reviewed = c.check.reviewed_by_model if c.check else False
    if not issues and c.risk_flags and not reviewed and slots.free_text_allowed(c, limits) and not limits.chat_agent:   # D-315: the promise check replaces it
        answers = [q.answer_text or ", ".join(q.answer_option_ids) for q in c.questions if q.answer_kind]
        try:   # optional call (D-126): a failure only skips the review
            out, usage = _call(state, c, BriefReview, prompts.REVIEW_SYSTEM,
                               prompts.review_user(_prompt(state), answers, briefs.brief_view_for_model(brief)))
            update["usage"] = usage
            reviewed = True
            # Only features read from the request itself can be "invented"; the user chose, delegated or saw the rest (D-148).
            stated = {f.id: f.name for f in brief.features if f.source == "user_stated" and not f.requested_item_id
                      and not _implied_by_facts(c, cat, f.id)}      # Day 4: what the request itself shows is not "added"
            review_notes += [f'We added "{stated[i]}". You may not have asked for it.'
                             for i in out.invented_feature_ids if i in stated]
            review_notes += [f'We may not have covered: "{m}".' for m in out.missed_requests   # Day 2, D-310
                             if not profile.covered(c, m, told=limits.wish_talk)]
            if limits.wish_talk and c.wish_talks and (goal := _goal(out.goal)) and goal != c.goal:
                # D-310: the goal line is rewritten from what was settled, not left as the first message said it
                c.goal = goal
                brief = brief.model_copy(update={"goal": goal})
                brief.clarified_text = briefs.clarified_text(brief, c)
                update["brief"] = brief
        except ModelCallError as error:
            update["usage"] = _spent(error)

    c.check = BriefCheck(passed=not issues, issues=issues or review_notes, reviewed_by_model=reviewed,
                         repaired=c.repairs_used > 0)
    if issues and c.repairs_used >= limits.max_repairs:
        _fail(c, "check_brief", "system", "brief failed code checks: " + "; ".join(issues))
    return update


def _goal(text: str | None) -> str | None:
    """The review's goal sentence when it is plain, short text (D-310); else None and the goal is kept."""
    clean = " ".join((text or "").split())
    return clean if clean and len(clean) <= 200 and "<" not in clean else None


def repair(state: GraphState) -> dict:
    c = state["clarification"].model_copy(deep=True)
    c.repairs_used += 1
    return {"clarification": c, "brief": briefs.repair(state["brief"].model_copy(deep=True), c)}


# ---------------------------------------------------------------- N12 - N14
def build_confirmation(state: GraphState) -> dict:
    c = state["clarification"].model_copy(deep=True)
    c.confirmation.shown = True
    c.confirmation.limits_notice_shown = bool(state["brief"].unsupported)
    c.confirmation.decision = None
    c.status = "awaiting_confirmation"
    return {"clarification": c}


def await_confirmation(state: GraphState) -> dict:
    """Interrupt only (N13). The decision is stored; apply_confirmation acts on it."""
    raw = interrupt(confirmation_view(state), response_schema=ConfirmationDecision)
    decision = ConfirmationDecision.model_validate(raw if isinstance(raw, dict) else raw.model_dump())
    c = state["clarification"].model_copy(deep=True)
    c.confirmation.decision = decision.decision
    if decision.decision == "edit":
        c.pending_edit_text = prompts.sanitise(decision.edit_text or "", prompts.MAX_ANSWER_CHARS)[0]
    elif decision.decision == "theme_source" and decision.theme_source:
        c.pending_theme_source = decision.theme_source.model_dump()
    if decision.decision in ("confirm", "edit"):
        # A change must not undo what the owner already picked (friend test B3): the look, the extras they ticked and
        # the defaults they removed are kept the same way a confirmation keeps them.
        pending = {e.feature_id for e in c.proposed_extras if e.status == "pending"}
        c.confirmation.ticked_feature_ids = [f for f in decision.ticked_extra_ids if f in pending]
        defaults = {f.id for f in state["brief"].features if f.source == "baseline_default"}
        c.removed_feature_ids += [f for f in decision.unticked_default_ids if f in defaults and f not in c.removed_feature_ids]
        if decision.theme_id in {t["theme_id"] for t in briefs.theme_candidates(c)}:
            style = slots.get_slot(c, "style")
            style.status, style.values, style.source = "answered", [decision.theme_id], "user_confirmed"
        if decision.decision == "edit":
            for extra in c.proposed_extras:
                if extra.status == "pending" and extra.feature_id in c.confirmation.ticked_feature_ids:
                    extra.status = "accepted"            # ticked before the change: stays in the site
    return {"clarification": c}


def apply_confirmation(state: GraphState) -> dict:
    c, limits, cat = _ctx(state)
    decision = c.confirmation.decision

    if decision == "cancel":
        c.status = "cancelled"
        return {"clarification": c}

    if decision == "theme_source":
        source, c.pending_theme_source = c.pending_theme_source or {}, None
        kind = source.get("kind")
        if kind and briefs.sources_left(c).get(kind):
            if kind == "website":
                _read_reference(c, source.get("url") or "")    # counts its own try
            else:
                c.theme_source_tries[kind] = c.theme_source_tries.get(kind, 0) + 1
                colour = theming.normalise_hex(source.get("colour"))
                if kind == "logo" and colour:
                    c.logo_colour, c.theme_notice = colour, None
                elif kind == "screenshot":
                    c.screenshot_style = {"primary": colour, "background": theming.normalise_hex(source.get("background")),
                                          "is_dark": bool(source.get("is_dark"))}
                    c.theme_notice = None
            style = slots.get_slot(c, "style")
            style.status, style.values, style.source = "missing", [], None   # the new source theme becomes the selection
        c.status = "drafting"                 # redraw the brief and the screen with the new theme
        return {"clarification": c}

    if decision == "edit" and limits.chat_agent:             # D-315: a change is another chat message
        text = (c.pending_edit_text or "").strip()
        c.pending_edit_text = None
        if text and chat_messages_left(c, limits) > 0:
            c.chat.append(ChatTurn(who="owner", text=" ".join(text.split()), at=datetime.now(timezone.utc)))
            c.check, c.status = None, "analysing"
        return {"clarification": c}                          # no text or no message left: the summary is shown again

    if decision == "edit":
        update: dict = {"clarification": c}
        text = c.pending_edit_text or ""
        c.pending_edit_text = None
        if not text or c.confirmation.edits_used >= limits.max_confirmation_edits or not slots.free_text_allowed(c, limits):
            return update                    # edit not possible: show the confirmation screen again
        c.confirmation.edits_used += 1
        flags = prompts.sanitise(text, prompts.MAX_ANSWER_CHARS)[1]
        c.input_flags += [f for f in flags if f not in c.input_flags]
        c.risk_flags.append("free_text_edit")
        current = [{"id": f.id, "name": f.name} for f in state["brief"].features]
        business, features, unsupported = prompts.fit_blocks(c, cat)        # D-309: the same blocks as the intake
        try:
            out, usage = _call(state, c, EditInterpretation, prompts.EDIT_SYSTEM,
                               prompts.edit_user(current, text, features, unsupported, business))
        except InvalidOutputError as error:
            return {"clarification": _fail(c, "apply_confirmation", "system", str(error)), "usage": _spent(error)}
        update["usage"] = usage
        if out.understood:
            brief_ids = {f.id for f in state["brief"].features}
            for fid in out.remove_feature_ids:
                if fid in brief_ids and fid not in c.removed_feature_ids:
                    c.removed_feature_ids.append(fid)
                    for item in c.requested_items:
                        if item.resolved_to == fid:
                            item.resolution = "dropped_by_user"
                            grounding.remove_item_matches(c, item.item_id)
            # D-309: with the fit judgement, checked against the change's own words; ground_items opens a talk for a
            # wish the model doubts (only while Limits.wish_talk is on), so it takes the same path as the first message
            c.input_flags += grounding.items_from_model(c, out.add_items, text, cat)
            if out.style_hint:
                c.style_hint = out.style_hint
            if out.service_areas:                              # "I only deliver in DHA and Gulberg" (D-269)
                c.service_areas = areas(out.service_areas)
            _details_and_areas(c, out.visitor_details, [])
        c.check = None                       # the brief changes: check it again, including the review
        c.status = "analysing"
        return update

    # confirm: ticked extras join the brief, the rest are rejected; then redraft and re-run the code checks
    for extra in c.proposed_extras:
        if extra.status == "pending":
            extra.status = "accepted" if extra.feature_id in c.confirmation.ticked_feature_ids else "rejected"
    brief = briefs.draft_brief(c, cat, version=state["brief"].version)
    issues = briefs.code_checks(brief, c, cat, limits)
    if issues:
        return {"clarification": _fail(c, "apply_confirmation", "system", "; ".join(issues))}
    c.status = "generating_tests"
    return {"clarification": c, "brief": brief}


# ---------------------------------------------------------------- N15 - N17
def generate_tests(state: GraphState) -> dict:
    c, limits, _ = _ctx(state)
    brief: ClarifiedBrief = state["brief"].model_copy(deep=True)
    view = briefs.brief_view_for_model(brief)
    total = UsageSummary()
    issues: list[str] | None = None

    for attempt in range(2):                 # first try + one regeneration with the issues listed
        if attempt and c.calls_used >= limits.call_hard_cap:
            break
        try:
            out, usage = _call(state, c, GeneratedTests, prompts.TESTS_SYSTEM,
                               prompts.tests_user(view, issues))
        except InvalidOutputError as error:
            return {"clarification": _fail(c, "generate_tests", "system", str(error)),
                    "usage": sum_usage(total, _spent(error))}
        total = sum_usage(total, usage)
        tests, issues = acceptance.validate_tests(out.tests, brief)
        if not issues:
            break

    coverage = [i for i in issues or [] if i.startswith("no ")]
    if coverage:
        return {"clarification": _fail(c, "generate_tests", "system", "; ".join(coverage)), "usage": total}
    brief.test_cases = tests
    return {"clarification": c, "brief": brief, "usage": total}


def freeze(state: GraphState) -> dict:
    c = state["clarification"].model_copy(deep=True)
    brief = state["brief"].model_copy(deep=True)
    ok, reasons = can_freeze({**state, "clarification": c, "brief": brief})
    if not ok:
        return {"clarification": _fail(c, "freeze", "system", "; ".join(reasons))}
    brief.status = "ready"
    brief.frozen_at = datetime.now(timezone.utc)
    c.status = "done"
    return {"clarification": c, "brief": brief}
