# D:\FYP\FORGE-1\agents\planning\nodes.py
"""
Planning Agent nodes (plan v2 §5). Each node is thin: it copies its slices, calls the modules that hold the
rules (fixed, assemble, checks, texts) or the LLM gateway, and returns the updated slices. Nodes never write
to the database.

await_plan_approval does nothing with side effects before interrupt(), because LangGraph re-runs a node from
its first line when the run resumes.
"""
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from langgraph.types import interrupt

from agents import gateway
from agents.catalogue import load_catalogue
from agents.clarification.prompts import sanitise
from agents.gateway import (SPENDING_LIMIT, SPENDING_LIMIT_MESSAGE, CallUsage, InvalidOutputError, call_structured,
                            usage_of)
from agents.planning import assemble, checks, data_edits, data_patterns, direction, fixed, owner_words, prompts, texts
from agents.planning.schemas import DataDesign, PlanDecision, PlanPatch, SiteDesign, SiteTexts
from agents.state import (Assumption, BuildPlan, FailureInfo, GraphState, PlanningState, UsageSummary, budget_left,
                          sum_usage)

logger = logging.getLogger(__name__)

FAILURE_MESSAGE = "We could not finish planning your site. Please try again."
_HERO_NOTE = "The main headline may not say clearly what you offer: pick another one or change it."
MAX_CHANGE_CHARS = 500


# ---------------------------------------------------------------- helpers
def _p(state: GraphState) -> PlanningState:
    return state["planning"].model_copy(deep=True)


def _fail(p: PlanningState, node: str, detail: str) -> PlanningState:
    """Planning runs on a confirmed brief, so a failure is always a system problem (plan v2 §10)."""
    message = SPENDING_LIMIT_MESSAGE if detail == SPENDING_LIMIT else FAILURE_MESSAGE
    p.failure = FailureInfo(node=node, category="system", message=message, detail=detail[:2000],
                            at=datetime.now(timezone.utc))
    p.status = "failed"
    return p


def _call(state: GraphState, p: PlanningState, task: str, schema, system: str, user: str) -> tuple[Any, UsageSummary]:
    """One gateway call, counted even when it fails. A model that cannot be reached raises ModelCallError, which
    stops the run before this step so it can be continued later; output wrong twice is handled by each step."""
    usage = CallUsage()
    try:
        result, usage = call_structured(task, schema, system, user, budget_left(state, p.spent_before_usd))
        return result, _summary(usage)
    finally:
        p.calls_used += max(usage.calls, 1)


def _summary(u: CallUsage) -> UsageSummary:
    return UsageSummary(calls=u.calls, prompt_tokens=u.prompt_tokens, completion_tokens=u.completion_tokens,
                        unknown_token_calls=u.unknown_token_calls, total_latency_ms=u.latency_ms,
                        estimated_cost_usd=u.cost_usd)


def _spent(error: BaseException) -> UsageSummary:
    """What a failed call spent before it raised: billed all the same, so it counts toward the run total (D-273)."""
    return _summary(usage_of(error))


def _brief_view(state: GraphState) -> dict:
    """The brief as the model sees it: no theme colours, no clarified text written for the user."""
    brief = state["brief"]
    view = brief.model_dump(mode="json", exclude={"theme", "clarified_text", "frozen_at", "status", "version", "profile",
                                                  "heard", "covered", "test_cases"})   # D-404: code uses those, not the model
    view["features"] = [f for f in view["features"] if f["tier"] != "unsupported"]
    view["visitor_calls"] = [{"call_id": c.call_id, "title": c.title, "what_it_does": c.plain}
                             for c in brief.visitor_calls]          # where it goes is the planner's call (D-334)
    return view


def _site(p: PlanningState) -> SiteDesign:
    return SiteDesign.model_validate(p.site_design)


def _data(p: PlanningState) -> DataDesign | None:
    return DataDesign.model_validate(p.data_design) if p.data_design else None


def _build(state: GraphState, p: PlanningState) -> BuildPlan:
    old = state.get("plan")
    return assemble.build_plan(state["brief"], state["retrieval"], _site(p), _data(p), load_catalogue(),
                               old.texts if old else None, p.start_direction)


def _owner_fields(plan: BuildPlan) -> list:
    from agents.backend_generator.site_lists import owner_fields   # here: the backend agent imports planning
    return owner_fields(plan)


def _field_labels(plan: BuildPlan, entity: str) -> dict[str, str]:
    e = next((x for x in plan.data_entities if x.name == entity), None)
    return {f.name: f.label for f in e.fields if f.label} if e else {}


def fill_samples(text: str, samples: dict) -> str:
    """Placeholders as the site will show them until the owner gives details: the sample value, else plain words
    ("{city}" -> "your city"), never the raw "{business_name}" (D-263)."""
    def one(m: re.Match) -> str:
        value = samples.get(m.group(1))
        return value if isinstance(value, str) and value else "your " + m.group(1).replace("_", " ")
    return re.sub(r"\{([a-z0-9_]+)\}", one, text or "")


def plan_view(plan: BuildPlan, p: PlanningState, limits) -> dict:
    """The short plan summary the user approves (plan v2 step 8)."""
    cat = load_catalogue()
    specs = {s.spec_id: s.name for s in plan.custom_specs}
    names = {c.section_id: specs.get(c.custom_spec_id) if c.custom else
             cat.components[c.component_id].name if c.component_id in cat.components else
             fixed.CODE_PART_NAMES.get(c.component_id or "", c.section_id)
             for c in plan.components}
    hero = next((t for t in plan.texts if t.slot_id == assemble.HERO_HEADLINE), None)
    return {
        "type": "plan_approval",
        "pages": [{"title": pg.title, "route": pg.route, "in_menu": pg.in_menu,
                   "sections": [names[s] for s in pg.section_ids]} for pg in plan.pages],
        "site_wide": [names[c.section_id] for c in plan.components if c.page == "all"],
        "hero_headline": fill_samples(hero.text, plan.sample_content or {}) if hero else "",
        "hero_alternatives": [fill_samples(a, plan.sample_content or {}) for a in hero.alternatives] if hero else [],
        "custom_parts": [{"name": s.name, "purpose": s.purpose} for s in plan.custom_specs],
        "adjusted_parts": [{"name": names[c.section_id], "change": c.customise.change}      # D-285: a library part changed for this site
                           for c in plan.components if c.customise],
        "stored": [{"title": v.title, "statuses": v.statuses,
                    "columns": [owner_words.column_label(c, _field_labels(plan, v.entity)) for c in v.columns]}
                   for v in plan.dashboard_views],
        "data": data_edits.view(plan.data_entities),                # "What your site will keep" (D-244)
        "data_edits_left": max(limits.max_data_edits - len(p.data_edits), 0),
        "can_undo_data_edit": bool(p.data_edits),
        "data_types": list(data_edits.SIMPLE_TYPES),
        "details_needed": [owner_words.detail_label(f.label) for f in _owner_fields(plan)],
        "not_built": [n.model_dump() for n in plan.not_built],
        "assumptions": [a.text for a in plan.assumptions],
        "changes_left": max(limits.max_plan_edits - p.edits_used, 0),
        "notice": p.notice,
        "refused_change": p.refused_change,
    }


# ---------------------------------------------------------------- steps 1-2
def check_input(state: GraphState) -> dict:
    p = _p(state)
    p.status = "drafting"
    problems = fixed.check_input(state.get("brief"), state.get("retrieval"), load_catalogue())
    return {"planning": _fail(p, "check_input", "; ".join(problems)) if problems else p}


# ---------------------------------------------------------------- steps 3-5
def design_site(state: GraphState) -> dict:
    p, cat, limits = _p(state), load_catalogue(), state["run_config"].limits
    brief, retrieval = state["brief"], state["retrieval"]
    opts = fixed.options(brief, retrieval, cat)
    if not p.start_direction:                            # dealt once per site; a re-plan keeps it (D-239)
        seed = state["request"].request_id if state.get("request") else f"{brief.business_type}:{brief.version}"
        p.start_direction = direction.start(brief.business_type, seed, brief.style_reference)
    user = prompts.site_user(_brief_view(state), fixed.fixed_view(brief, retrieval, cat), opts,
                             assemble.component_inputs([c for ids in opts.values() for c in ids]), limits,
                             p.start_direction)
    total = None
    for attempt in (1, 2):
        try:
            out, usage = _call(state, p, "planning", SiteDesign, prompts.site_system(cat, limits), user)
        except InvalidOutputError as error:
            return {"planning": _fail(p, "design_site", str(error)), "usage": sum_usage(total, _spent(error))}
        total = sum_usage(total, usage)
        if out.sections:
            break
        # D-327: a design with no sections at all cannot be repaired by a patch (the repair rounds took 3 minutes and did
        # not help, seen live); ask for the design again once, then say plainly what came back.
        logger.warning("[design_site] attempt %d returned %d pages and no sections. Parsed: %s. As the model sent it: %s",
                       attempt, len(out.pages), out.model_dump_json()[:800], gateway.last_answer_preview())
    else:
        return {"planning": _fail(p, "design_site", "the page design came back with no sections twice"), "usage": total}
    p.site_design = assemble.tidy(out, assemble.one_page(state.get("brief"))).model_dump(mode="json")
    return {"planning": p, "usage": total}


def design_data(state: GraphState) -> dict:
    """Call 2, skipped when the site sends and shows no stored data."""
    p = _p(state)
    draft = assemble.build_plan(state["brief"], state["retrieval"], _site(p), None, load_catalogue())
    sections = assemble.data_sections(draft)
    brief = state["brief"]
    wants = data_patterns.wants_reviews(brief)
    if not assemble.needs_data(draft, wants):
        p.data_design = None
        return {"planning": p}
    locked = brief.data_choices
    candidates = ["reviews"] if wants else []                 # the owner's choice: offered first, the planner proposes it
    for fid in dict.fromkeys(s["feature_id"] for s in sections):
        candidates += [r for r in data_patterns.recipes_for(fid, brief.business_type)[:2] if r not in candidates]
    recipes = [data_patterns.prompt_view(r, locked) for r in candidates]
    others = [data_patterns.one_line(r["id"]) for r in data_patterns.load().values() if r["id"] not in candidates]
    texts_job = _start_texts(state, p, draft)                # D-404: the texts are written while the data is designed
    try:
        out, usage = _call(state, p, "planning", DataDesign, prompts.data_system(state["run_config"].limits),
                           prompts.data_user(_brief_view(state), sections, recipes, others))
    except InvalidOutputError as error:
        return {"planning": _fail(p, "design_data", str(error)), "usage": sum_usage(_spent(error), _finish_texts(p, texts_job))}
    p.data_design = out.model_dump(mode="json")
    return {"planning": p, "usage": sum_usage(usage, _finish_texts(p, texts_job))}


_TEXT_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="plan-texts")


def _start_texts(state: GraphState, p: PlanningState, draft: BuildPlan):
    """The text call for the draft's sections, started in the background (D-404). Its sections come from the site
    design alone, so they are the plan's unless a fix round changes the design (then write_texts writes again)."""
    p.prewritten_texts = None
    if not draft.texts:
        return None
    rules = texts.rules_for(state["brief"], draft)
    user = prompts.text_user(_text_context(state), _slot_view(draft), sorted(rules.placeholders))
    budget = budget_left(state, p.spent_before_usd)
    return _TEXT_POOL.submit(call_structured, "planning", SiteTexts, prompts.TEXT_SYSTEM, user, budget)


def _finish_texts(p: PlanningState, job) -> UsageSummary | None:
    """Keep the background texts with the design they were written for; a failed text call is only lost time,
    write_texts then makes its own call."""
    if job is None:
        return None
    try:
        out, usage = job.result()
    except Exception as error:                            # noqa: BLE001: write_texts tries again on its own
        p.calls_used += 1
        logger.info("background text call failed: %s", type(error).__name__)
        return _spent(error)
    p.calls_used += max(usage.calls, 1)
    p.prewritten_texts = {"design": _design_key(p.site_design), "texts": out.model_dump(mode="json")}
    return _summary(usage)


def _design_key(site_design: dict | None) -> str:
    import hashlib
    import json as _json
    return hashlib.sha256(_json.dumps(site_design, sort_keys=True, default=str).encode()).hexdigest()


def assemble_plan(state: GraphState) -> dict:
    plan, p = _build(state, state["planning"]), _p(state)
    p.data_base = [e.model_dump(mode="json") for e in plan.data_entities]
    if p.data_edits:                                     # the owner's edits survive a plain-English change (D-244)
        plan.data_entities, p.data_edits = data_edits.replay(p.data_base, p.data_edits, state["run_config"].limits)
        assemble.route_fields(plan, _added(p.data_edits))
    return {"plan": plan, "planning": p}


def _added(edits: list[dict]) -> set[str]:
    return {f"{e['entity']}.{data_edits._slug(e.get('label') or '')}" for e in edits if e.get("op") == "add_field"}


def apply_data_edit(state: GraphState, p: PlanningState, edit) -> dict:
    """One owner edit on the plan screen, by code; the screen comes back with the result or a notice."""
    limits, plan = state["run_config"].limits, state["plan"].model_copy(deep=True)
    if p.data_base is None:
        p.data_base = [e.model_dump(mode="json") for e in plan.data_entities]
    if edit is None:
        p.notice = "Nothing to change."
    elif edit.op == "undo":
        if p.data_edits:
            plan.data_entities, p.data_edits = data_edits.replay(p.data_base, p.data_edits[:-1], limits)
    elif len(p.data_edits) >= limits.max_data_edits:
        p.notice = "No more changes can be made to the data. Approve the plan, or undo one."
    else:
        entities, _ = data_edits.replay(p.data_base, p.data_edits, limits)
        try:
            data_edits.apply_one(entities, edit, limits)
            plan.data_entities = entities
            p.data_edits.append(edit.model_dump(mode="json"))
        except data_edits.EditRefused as refused:
            p.notice = str(refused)
    assemble.route_fields(plan, _added(p.data_edits))
    p.status = "awaiting_approval"
    return {"planning": p, "plan": plan}


# ---------------------------------------------------------------- step 6
def check_plan(state: GraphState) -> dict:
    p, plan, limits = _p(state), state["plan"], state["run_config"].limits
    p.issues = checks.run_checks(plan, state["brief"], state["retrieval"], load_catalogue(), limits)
    update: dict = {"planning": p}
    if p.before_fix:
        before, p.before_fix = p.before_fix, None
        if not fix_helped(before["issues"], p.issues):   # worse or a swap (seen live): keep the earlier design
            p.site_design, p.data_design, p.issues = before["site_design"], before["data_design"], before["issues"]
            plan = update["plan"] = BuildPlan.model_validate(before["plan"])
    if not p.issues:
        p.status = "writing_text"
        return update
    if p.status == "changing" and p.before_change:        # the user's change broke the plan: undo it
        return _undo_change(p, state)
    if p.fix_rounds_used >= limits.max_plan_fix_rounds:
        update["planning"] = _fail(p, "check_plan", "; ".join(p.issues))
        return update
    p.status = "checking"
    return update


# Why a change was refused, in the owner's words, by the number of the first check it broke (D-263).
_REFUSAL_REASONS = {
    "1": "two pages would share an address, or a page could not be reached from the menu",
    "2": "the site needs exactly one menu and one footer",
    "3": "a feature you asked for earlier would lose its place on the site",
    "4": "it needs a part FORGE cannot build", "5": "it needs a part FORGE cannot build",
    "6": "some text or links on the site would be missing", "7": "the new wording broke the text rules",
    "8": "a form would no longer be connected to where its answers are saved",
    "9": "a form would send details that nothing keeps",
    "11": "a form would collect personal details without a consent tick box",
    "12": "the site would go over FORGE's size limits, or it needs a login or payments, which FORGE cannot build",
    "13": "one of the site's checks would have nothing to test",
    "17": "a page would lose its search title",
}
_DATA_CHECKS = {"24", "25", "27", "28", "29", "30"}
_DATA_HINT = ("the saved data would break its own rules. To change what your site keeps, use "
              "\"What your site will keep\" below: add, remove or make fields optional there")


def refusal_reason(issues: list[str], entities: list | None = None) -> str:
    """The plain reason for the first broken check; a text-only failure has no issues. A broken data rule is named by
    its sentence (docs/data-building-blocks.md), so the owner knows which rule to change."""
    if not issues:
        return "the new wording could not be written within the text rules"
    labels = {r.rule_id: r.label for e in entities or [] for r in e.rules}
    for issue in issues:
        found = re.match(r"22: rule '([^']+)' on '[^']+': (.+)", issue)
        if found and labels.get(found.group(1)):
            return f"the rule \"{labels[found.group(1)]}\" would no longer work ({found.group(2)})"
    check = issues[0].split(":", 1)[0].strip()
    return _DATA_HINT if check in _DATA_CHECKS else _REFUSAL_REASONS.get(check, "it would break the plan's checks")


def _undo_change(p: PlanningState, state: GraphState | None = None) -> dict:
    """The user's change broke the plan or its text: back to the plan they saw, with the reason, their text kept to
    edit, and the change not counted (KI-12, D-263)."""
    before = p.before_change
    out: dict = {}
    if state and "data_choices" in before:                         # the owner's answers this change replaced come back too
        brief = state["brief"].model_copy(deep=True)
        brief.data_choices = before["data_choices"]
        out["brief"] = brief
    p.site_design, p.data_design = before["site_design"], before["data_design"]
    if "data_base" in before:            # the owner's field edits replay on the plan they see again (H1, D-264)
        p.data_base, p.data_edits = before["data_base"], before["data_edits"]
    p.notice = f"That change was not made: {refusal_reason(p.issues, state['plan'].data_entities if state else None)}. Your plan is unchanged."
    p.refused_change = before.get("change")
    p.edits_used = max(p.edits_used - 1, 0)
    p.before_change, p.status, p.issues = None, "awaiting_approval", []
    return {**out, "planning": p, "plan": BuildPlan.model_validate(before["plan"])}


def fix_helped(before: list[str], after: list[str]) -> bool:
    """A fix is kept only when it leaves fewer problems and no check fails that passed before (D-214)."""
    failing = lambda issues: {i.split(":", 1)[0] for i in issues}     # check numbers, e.g. "8"
    return len(after) < len(before) and failing(after) <= failing(before)


def fix_plan(state: GraphState) -> dict:
    p = _p(state)
    p.fix_rounds_used += 1
    p.before_fix = {"site_design": p.site_design, "data_design": p.data_design, "issues": p.issues,
                    "plan": state["plan"].model_dump(mode="json")}
    return _redesign(state, p, "fix_plan", prompts.fix_user(_design(p, p.issues), p.issues))


_SITE_ONLY = {"1", "2", "3", "4", "5", "6", "7", "13", "14", "15", "16", "17", "18", "19"}
_DATA_ONLY = {"24", "25", "27", "28", "29", "30", "31", "32", "33"}


def _design(p: PlanningState, problems: list[str] | None = None) -> dict:
    """The design a fix call reads. For code's problems only the half they are about is sent (D-404): a patch
    leaves everything it does not name as it is, so the other half needs no tokens. A user's change sees both."""
    whole = {"site": p.site_design, "data": p.data_design or {}}
    numbers = {re.match(r"(\d+)", x).group(1) for x in problems or [] if re.match(r"\d+", x)}
    if not problems or len(numbers) < len(problems):
        return whole
    if numbers <= _SITE_ONLY:
        return {"site": p.site_design}
    if numbers <= _DATA_ONLY:
        return {"data": p.data_design or {}}
    return whole


def _redesign(state: GraphState, p: PlanningState, node: str, user: str) -> dict:
    try:
        out, usage = _call(state, p, "planning_fix", PlanPatch, prompts.FIX_SYSTEM, user)
    except InvalidOutputError as error:
        return {"planning": _fail(p, node, str(error)), "usage": _spent(error)}
    if node == "apply_change":                           # asked-for fields go in as the owner's own edits (D-269)
        room = state["run_config"].limits.max_data_edits - len(p.data_edits)
        p.data_edits += [{"op": "add_field", "entity": f.entity, "label": f.label.strip()[:60], "type": f.type,
                          "options": f.options, "required": f.required} for f in out.add_fields[:max(room, 0)]]
    site, data = assemble.apply_patch(p.site_design, p.data_design, out,      # only the named items change (D-220)
                                      assemble.one_page(state.get("brief")))
    p.site_design = site.model_dump(mode="json")
    p.data_design = data.model_dump(mode="json") if data else None
    result = {"planning": p, "usage": usage}
    brief = state["brief"]
    later = {f"{r.pattern}.{x.switch}": x.value for r in out.recipes for x in r.switches} if node == "apply_change" else {}
    later = {k: v for k, v in later.items() if k in brief.data_choices and brief.data_choices[k] != v}
    if later:                                            # the owner's change of mind replaces their earlier answer
        p.before_change["data_choices"] = dict(brief.data_choices)
        result["brief"] = brief.model_copy(deep=True)
        result["brief"].data_choices = {**brief.data_choices, **later}
    return result


# ---------------------------------------------------------------- step 7
def _text_context(state: GraphState) -> dict:
    brief = state["brief"]
    return {"business_type": brief.business_type, "goal": brief.goal, "audience": brief.audience,
            "content_notes": brief.content_notes, "style_notes": brief.style_notes,
            "theme": (brief.theme or {}).get("params", {}),
            "features": [f.name for f in brief.features if f.tier != "unsupported"]}


def _slot_view(plan: BuildPlan, only: set[str] | None = None) -> list[dict]:
    pages = {pg.page_id: pg.title for pg in plan.pages}
    sections = {c.section_id: c for c in plan.components}
    required = texts.required_slots(plan)
    return [{"slot_id": t.slot_id, "page": pages.get(sections[t.section_id].page, "every page"),
             "feature": sections[t.section_id].feature_id, "input": t.prop, "max_length": t.max_length,
             "required": t.slot_id in required, "button": texts.is_button(t)}
            for t in plan.texts if only is None or t.slot_id in only]


def _apply_texts(plan: BuildPlan, out: SiteTexts, rules: texts.TextRules, only: set[str] | None = None) -> None:
    written = {t.slot_id: t for t in out.texts if only is None or t.slot_id in only}
    for t in plan.texts:
        if t.slot_id in written:
            w = written[t.slot_id]
            t.text, t.action_word, t.flagged = w.text.strip(), w.action_word, w.flagged      # the writer's check, D-305
    hero = next((t for t in plan.texts if t.slot_id == assemble.HERO_HEADLINE), None)
    if hero and out.hero_headlines and (only is None or hero.slot_id in only):
        sub = next((t.text for t in plan.texts if t.slot_id == "home.hero.subheadline"), "")
        before = hero.text
        hero.text, hero.alternatives = texts.pick_hero(out.hero_headlines, hero, sub, rules)
        if hero.text != before:
            hero.action_word = hero.flagged = None        # the writer's check was about the other text


def _keep_unchanged_texts(plan: BuildPlan, before: dict) -> set[str]:
    """After a user's change, sections that did not change keep their text (KI-12). Returns the kept slot ids."""
    old = BuildPlan.model_validate(before["plan"])
    old_specs = {s.spec_id: s for s in old.custom_specs}
    new_specs = {s.spec_id: s for s in plan.custom_specs}

    def shape(c, specs):
        return c.component_id, c.custom_spec_id, c.settings, specs.get(c.custom_spec_id)
    unchanged = {c.section_id for c in plan.components
                 for o in old.components if o.section_id == c.section_id and shape(o, old_specs) == shape(c, new_specs)}
    old_texts = {t.slot_id: t for t in old.texts}
    kept = set()
    for t in plan.texts:
        if t.section_id in unchanged and t.slot_id in old_texts:
            old_t = old_texts[t.slot_id]
            t.text, t.alternatives, t.action_word, t.flagged = old_t.text, old_t.alternatives, old_t.action_word, old_t.flagged
            kept.add(t.slot_id)
    return kept


def write_texts(state: GraphState) -> dict:
    p, plan = _p(state), state["plan"].model_copy(deep=True)
    rules = texts.rules_for(state["brief"], plan)
    context, only = _text_context(state), None
    if p.before_change:                               # a user's change: rewrite only the changed sections
        only = {t.slot_id for t in plan.texts} - _keep_unchanged_texts(plan, p.before_change)
        context["change_requested_by_owner"] = p.before_change.get("change")
    if only == set():
        p.issues = [f"{k}: {'; '.join(v)}" for k, v in texts.text_problems(plan, rules).items()]
        return {"planning": p, "plan": plan}
    pre, p.prewritten_texts = p.prewritten_texts, None
    if only is None and pre and pre["design"] == _design_key(p.site_design):    # written during the data call (D-404)
        _apply_texts(plan, SiteTexts.model_validate(pre["texts"]), rules)
        only = {t.slot_id for t in plan.texts if not t.text.strip()}            # sections the data step added
        if not only:
            p.issues = [f"{k}: {'; '.join(v)}" for k, v in texts.text_problems(plan, rules).items()]
            return {"planning": p, "plan": plan}
    try:
        out, usage = _call(state, p, "planning", SiteTexts, prompts.TEXT_SYSTEM,
                           prompts.text_user(context, _slot_view(plan, only), sorted(rules.placeholders)))
    except InvalidOutputError as error:
        failed = _undo_change(p, state) if p.before_change else {"planning": _fail(p, "write_texts", str(error))}
        return {**failed, "usage": _spent(error)}
    _apply_texts(plan, out, rules, only)
    p.issues = [f"{k}: {'; '.join(v)}" for k, v in texts.text_problems(plan, rules).items()]
    return {"planning": p, "plan": plan, "usage": usage}


def rewrite_texts(state: GraphState) -> dict:
    """One rewrite round for the texts that broke the pitch rules (plan v2 §6)."""
    p, plan = _p(state), state["plan"].model_copy(deep=True)
    rules = texts.rules_for(state["brief"], plan)
    problems = texts.text_problems(plan, rules)
    p.text_rewrites_used += 1
    try:
        out, usage = _call(state, p, "planning_fix", SiteTexts, prompts.REWRITE_SYSTEM,
                           prompts.rewrite_user(_text_context(state), _slot_view(plan, set(problems)),
                                                sorted(rules.placeholders), problems))
    except InvalidOutputError as error:
        failed = _undo_change(p, state) if p.before_change else {"planning": _fail(p, "rewrite_texts", str(error))}
        return {**failed, "usage": _spent(error)}
    if assemble.HERO_HEADLINE not in problems:
        out.hero_headlines = []                    # keep the chosen hero
    _apply_texts(plan, out, rules)
    return {"planning": p, "plan": plan, "usage": usage}


def finish_texts(state: GraphState) -> dict:
    """Optional texts that still break a rule are left out; then the whole plan is checked once more."""
    p, plan = _p(state), state["plan"].model_copy(deep=True)
    rules = texts.rules_for(state["brief"], plan)
    required = texts.required_slots(plan)
    for sid in texts.check_all(plan.texts, rules):
        if sid not in required:
            next(t for t in plan.texts if t.slot_id == sid).text = ""
    p.issues = checks.run_checks(plan, state["brief"], state["retrieval"], load_catalogue(),
                                 state["run_config"].limits, with_texts=True)
    if p.issues:
        if p.before_change:                           # the change broke the text: back to the approved-for-review plan
            return _undo_change(p, state)
        return {"planning": _fail(p, "finish_texts", "; ".join(p.issues)), "plan": plan}
    if not texts.hero_is_relevant(plan.texts, rules) and not any(a.text == _HERO_NOTE for a in plan.assumptions):
        plan.assumptions.append(Assumption(text=_HERO_NOTE, reason="The headline does not name what the business offers"))
    p.status, p.before_change = "awaiting_approval", None
    return {"planning": p, "plan": plan}


# ---------------------------------------------------------------- step 8
def await_plan_approval(state: GraphState) -> dict:
    """Interrupt only. The decision is stored; apply_decision acts on it."""
    raw = interrupt(plan_view(state["plan"], state["planning"], state["run_config"].limits),
                    response_schema=PlanDecision)
    decision = PlanDecision.model_validate(raw if isinstance(raw, dict) else raw.model_dump())
    p = _p(state)
    p.notice = p.refused_change = None
    if decision.decision == "data_edit":
        return apply_data_edit(state, p, decision.edit)
    if decision.decision == "approve":
        p.status = "done"
    elif decision.decision == "cancel":
        p.status = "cancelled"
    else:
        p.status = "changing"
        p.pending_change = sanitise(decision.change_text or "", MAX_CHANGE_CHARS)[0]
    return {"planning": p}


def apply_change(state: GraphState) -> dict:
    p = _p(state)
    limits = state["run_config"].limits
    if not p.pending_change or p.edits_used >= limits.max_plan_edits:
        p.status, p.pending_change = "awaiting_approval", None
        p.notice = ("Please describe the change you want." if p.edits_used < limits.max_plan_edits
                    else "No more changes can be made to this plan. Approve it, or start over.")
        return {"planning": p}
    p.edits_used += 1
    change, p.pending_change = p.pending_change, None
    p.before_change = {"site_design": p.site_design, "data_design": p.data_design,
                       "plan": state["plan"].model_dump(mode="json"), "change": change,
                       "data_base": p.data_base, "data_edits": list(p.data_edits)}
    tables = [{"name": e.name, "label": e.label, "fields": [f.label or f.name for f in e.fields]}
              for e in state["plan"].data_entities]
    brief = state["brief"]
    business = {"business_type": brief.business_type, "goal": brief.goal, "audience": brief.audience}   # D-309
    return _redesign(state, p, "apply_change", prompts.fix_user(_design(p), [], change, tables, business))


# ---------------------------------------------------------------- step 10
def freeze(state: GraphState) -> dict:
    plan = state["plan"].model_copy(deep=True)
    plan.status, plan.approved_at = "approved", datetime.now(timezone.utc)
    p = _p(state)
    p.status = "done"
    return {"planning": p, "plan": plan}
