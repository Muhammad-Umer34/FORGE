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
from agents.clarification import acceptance, grounding, intent, policy, profile, prompts, slots
from agents.clarification import brief as briefs
from agents.clarification.schemas import ChatAnswer, ConfirmationDecision, GeneratedTests, PromiseFindings
from agents import reference_style, theming
from agents.clarification.tools import ShowSummary, Toolbox
from agents.gateway import (
    AgentMessage, run_agent_turn,
    SPENDING_LIMIT, SPENDING_LIMIT_MESSAGE, CallUsage, InvalidOutputError, call_structured, usage_of,
)
from agents.state import (
    Assumption, BriefCheck, ChatTurn, ClarificationState, ClarifiedBrief, FailureInfo, GraphState, Limits,
    UsageSummary, budget_left, can_freeze, sum_usage,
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
    edit_allowed = chat_messages_left(c, limits) > 0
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


def code_promise_findings(c: ClarificationState, cat: Catalogue, request: str) -> list[str]:
    """The promise check in code (D-466): anything on the impossible list that came up in the chat, from the owner or
    from FORGE, must be saved as not included; every custom part has its page and what a visitor does with it."""
    flagged = {i.resolved_to for i in c.requested_items if i.resolution == "unsupported"}
    talk = [request] + [t.text for t in c.chat]
    findings = []
    for cap_id in dict.fromkeys(filter(None, (grounding._phrase_capability(text, cat) for text in talk))):
        if cap_id not in flagged:
            cap = cat.capabilities[cap_id]
            findings.append(f"'{cap.phrases[0]}' ({cap_id}) came up in the chat and FORGE cannot build it: tell the owner "
                            "in one line and save it with flag(kind=not_included)")
    for item in grounding.custom_items(c):
        fit = item.fit
        if fit and (not fit.page or not fit.visitor_action):
            findings.append(f"the custom part '{fit.agreed_name or item.text}' needs its page and what a visitor does with it")
    return findings


def _promise_check(state: GraphState, c: ClarificationState, cat: Catalogue, limits: Limits, tb: Toolbox,
                   spent: list[UsageSummary]):
    """The check before the summary (plan 5.5, check 4): one small model call reads the chat and the draft and lists what
    FORGE promised and did not save, what the owner asked and nobody covered, and a yes said to a cannot. The first
    `max_promise_checks` findings go back to the agent to fix; after that they are shown as "please check" notes."""
    def check(_c: ClarificationState, brief) -> list[str]:
        c.promise_checks += 1
        findings = code_promise_findings(c, cat, _prompt(state))
        if limits.model_promise_check and not findings:     # D-466: the model reading is optional, off by default
            talk = [("owner", _prompt(state))] + [(t.who, t.text) for t in c.chat]
            try:
                out, usage = _call(state, c, PromiseFindings, prompts.PROMISE_SYSTEM,
                                   prompts.promise_user(talk, tb.view_draft(None).content, cat.unsupported_summary(), cat.every_site_summary()))
            except InvalidOutputError as error:             # a broken check never blocks the owner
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


def _stream_writer():
    """Sends text as it is written to the screen's stream (D-331); nothing when the graph is not streaming."""
    try:
        writer = get_stream_writer()
    except RuntimeError:
        return None
    return lambda text: writer({"agent": "clarification", "stream": text})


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

    if chat_messages_left(c, limits) == 0 and c.chat:                              # the message limit: summary with defaults
        tb.promise_check = None
        c.assumptions.append(Assumption(text="The chat limit was reached, so FORGE filled any gaps with defaults",
                                        reason="Nothing was left to ask. Check the summary; it cannot be changed further."))
        if (result := tb.show_summary(ShowSummary())).content.startswith("Not saved"):     # D-459: only the purpose can be missing
            return {"clarification": _fail(c, "agent_turn", "missing_info", result.content,
                                           missing=["what the site is for"])}
        text, stopped = "", "tool"
        usage = UsageSummary()
    else:
        system = prompts.chat_system(cat, profile.key_help())            # fixed for the whole chat: cacheable (D-467)
        history = _chat_history(request, c)
        context = prompts.chat_context(tb.view_draft(None).content, briefs.theme_candidates(c) if c.business_type else None)
        history[-1] = AgentMessage(role="user", content=f"{history[-1].content}\n\n{context}")
        turn = run_agent_turn("clarification_chat", system, history, tb.specs(), tb.run,
                              max_steps=limits.max_chat_steps, budget_usd=budget_left(state),
                              last_step_tools={"reply"},    # never end a turn with nothing said (D-335, D-342)
                              ender_shares_step=True,       # D-467: reply runs last in the same step; the toolbox guards it
                              on_step=tb.new_step,
                              stream_to=("reply", "message", stream) if (stream := _stream_writer()) else None)   # D-336
        usage = _summary(turn.usage)
        text, stopped = turn.text, turn.stopped_by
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
        c.chat.append(ChatTurn(who="forge", text=tb.summary_line or " ".join(text.split()) or SUMMARY_LINE, at=datetime.now(timezone.utc)))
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


def _read_reference(c: ClarificationState, url: str) -> None:
    """Read one page of the site (separate browser process). A failure is a notice, never a failed run."""
    c.theme_source_tries["website"] = c.theme_source_tries.get("website", 0) + 1
    try:
        c.reference_style = reference_style.read_reference(url)
        c.reference_url = c.reference_style["url"]
        c.theme_notice = None
    except reference_style.ReferenceSiteError as error:
        c.theme_notice = f"{error} You can upload a screenshot of the site instead."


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
    """Code checks on a redrawn brief (a new theme source). The chat's promise check ran before the summary first
    opened, so no model review runs here (D-458)."""
    c, limits, cat = _ctx(state)
    issues = briefs.code_checks(state["brief"], c, cat, limits)
    c.check = BriefCheck(passed=not issues, issues=issues, reviewed_by_model=False, repaired=c.repairs_used > 0)
    if issues and c.repairs_used >= limits.max_repairs:
        _fail(c, "check_brief", "system", "brief failed code checks: " + "; ".join(issues))
    return {"clarification": c}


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

    if decision == "edit":                                   # D-315: a change is another chat message
        text = (c.pending_edit_text or "").strip()
        c.pending_edit_text = None
        if text and chat_messages_left(c, limits) > 0:
            c.chat.append(ChatTurn(who="owner", text=" ".join(text.split()), at=datetime.now(timezone.utc)))
            c.check, c.status = None, "analysing"
        return {"clarification": c}                          # no text or no message left: the summary is shown again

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
    """Ready parts get tests written by code from the catalogue (D-465); the model is called only when the brief has
    custom parts, and it sees only those."""
    c, limits, _ = _ctx(state)
    brief: ClarifiedBrief = state["brief"].model_copy(deep=True)
    total = UsageSummary()
    drafts = acceptance.template_tests(brief)
    tests, issues = acceptance.validate_tests(drafts, brief)
    custom = [f for f in brief.features if f.tier == "custom"]
    if custom:
        only = brief.model_copy(update={"features": custom, "pages": [], "unsupported": []})
        view = briefs.brief_view_for_model(only)
        for attempt in range(2):             # first try + one regeneration with the issues listed
            if attempt and c.calls_used >= limits.call_hard_cap:
                break
            try:
                out, usage = _call(state, c, GeneratedTests, prompts.TESTS_SYSTEM,
                                   prompts.tests_user(view, issues and [i for i in issues if any(f.id in i for f in custom)]))
            except InvalidOutputError as error:
                return {"clarification": _fail(c, "generate_tests", "system", str(error)),
                        "usage": sum_usage(total, _spent(error))}
            total = sum_usage(total, usage)
            tests, issues = acceptance.validate_tests(drafts + [t for t in out.tests if t.requirement_ref in {f.id for f in custom}], brief)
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
