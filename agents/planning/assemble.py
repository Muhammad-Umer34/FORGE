# D:\FYP\FORGE-1\agents\planning\assemble.py
"""
Planning step 5 (plan v2 §5), code only: tidy what the model designed, merge it with the fixed parts and work
out everything that follows from it: sections in order, the business details form, the text slots, the data
contract with consent rules, the work plan, the test map and the not-built list.
"""
import os
import re

from agents.catalogue import Catalogue
from agents.database_generator.slots import slot_pick_entities
from agents.planning import data_patterns, direction, fixed
from agents.planning.content_schema import derive_content_schema, list_sizes, load_needs, needs_of, sample_content
from agents.planning.schemas import DataDesign, PlanPatch, SiteDesign
from agents.state import (
    ApiRoute, Assumption, BuildPlan, DesignDirection, ClarifiedBrief, CustomComponentSpec, Customise, DashboardView, FormRule, Need, NotBuilt,
    ExtraProp, PlannedComponent, PlannedPage, PlanTestLink, RetrievalResult, TextSlot, WorkTask,
)

HERO_HEADLINE = "home.hero.headline"



def use_stated_name(plan: BuildPlan) -> None:
    """A business name the owner said (and code checked) is the site's name until they save their details, not
    "Your Salon" (D-299). Set by code after planning, so no model ever reads it."""
    name = next((f.value for f in plan.profile if f.key == "business_name" and f.sure), None)
    if name and "business_name" in (plan.sample_content or {}):
        plan.sample_content["business_name"] = name

def section_id(page_id: str, feature_id: str) -> str:
    return f"{page_id}.{feature_id}"


ONE_PAGE_KEY = "single_page"        # the owner's fact: the whole site is one page (D-475, acceptance U08)


def one_page(brief) -> bool:
    """The owner asked for the whole site on one page (a fact the chat saved; never guessed from the page count)."""
    return any(f.key == ONE_PAGE_KEY for f in getattr(brief, "profile", None) or [])


def tidy(site: SiteDesign, one_page: bool = False) -> SiteDesign:
    """Code fixes first: Home is always at "/" and first, the menu is numbered in page order, drop sections on
    pages that do not exist and a feature repeated on one page, keep footer links to real pages (all pages when
    none are given), and put any page no one can reach into the footer."""
    site = site.model_copy(deep=True)
    if one_page:                         # every section and custom part on Home; no other page
        home = next((p for p in site.pages if p.page_id.strip().lower() == "home"), None) or (site.pages[:1] or [None])[0]
        if home is not None:
            home.page_id, home.route = "home", "/"
            site.pages = [home]
            for item in (*site.sections, *site.custom_specs):
                item.page_id = "home"
            site.footer_links = ["home"]
    for p in site.pages:
        p.page_id, p.route = p.page_id.strip().lower(), "/" + p.route.strip().strip("/").lower()
        if p.page_id == "home":
            p.route = "/"                     # the model sometimes writes "/home" and does not fix it when told
    for item in (*site.sections, *site.custom_specs):
        item.page_id = item.page_id.strip().lower()           # page ids are lower-cased, so references must be (KI-14)
    site.footer_links = [f.strip().lower() for f in site.footer_links]
    site.pages.sort(key=lambda p: p.page_id != "home")
    for order, p in enumerate(p for p in site.pages if p.in_menu):
        p.menu_order = order
    pages = {p.page_id for p in site.pages}
    seen, sections = set(), []
    for s in site.sections:
        key = (s.page_id, s.feature_id)
        if s.page_id in pages and key not in seen:
            seen.add(key)
            sections.append(s)
    site.sections = sections
    site.footer_links = [p for p in dict.fromkeys(site.footer_links) if p in pages] or [p.page_id for p in site.pages]
    site.footer_links += [p.page_id for p in site.pages if not p.in_menu and p.page_id not in site.footer_links]
    return site


def _merge(items: list, new: list, key, remove=()) -> list:
    """Replace items with the same key in place, add new ones at the end, drop removed keys."""
    removed = set(remove)
    out = {key(x): x for x in items if key(x) not in removed}
    for x in new:
        if key(x) not in removed:
            out[key(x)] = x
    return list(out.values())


def apply_patch(site: dict, data: dict | None, patch: PlanPatch, one_page: bool = False) -> tuple[SiteDesign, DataDesign | None]:
    """Merge a fix or a user change into the current design (D-220): only the named items change."""
    s = SiteDesign.model_validate(site)
    d = DataDesign.model_validate(data or {})
    s.pages = _merge(s.pages, patch.pages, lambda p: p.page_id, patch.remove_page_ids)
    s.sections = _merge(s.sections, patch.sections, lambda x: (x.page_id, x.feature_id),
                        [(k.page_id, k.feature_id) for k in patch.remove_sections])
    for order in patch.section_order:
        rank = {fid: n for n, fid in enumerate(order.feature_ids)}
        on_page = [x for x in s.sections if x.page_id == order.page_id]
        on_page.sort(key=lambda x: rank.get(x.feature_id, len(rank)))
        slots = iter(on_page)
        s.sections = [next(slots) if x.page_id == order.page_id else x for x in s.sections]
    s.custom_specs = _merge(s.custom_specs, patch.custom_specs, lambda x: x.spec_id)
    if patch.footer_links is not None:
        s.footer_links = patch.footer_links
    d.recipes = _merge(d.recipes, patch.recipes, lambda r: r.pattern, patch.remove_recipes)
    for name in ("extra_fields", "drop_entities", "remove_fields", "remove_rules", "extra_rules", "owner_rules"):
        if getattr(patch, name) is not None:          # each is replaced whole when the patch gives it
            setattr(d, name, getattr(patch, name))
    d.entities = _merge(d.entities, patch.entities, lambda e: e.name, patch.remove_entities)
    d.routes = _merge(d.routes, patch.routes, lambda r: r.route_id, patch.remove_route_ids)
    d.form_rules = _merge(d.form_rules, patch.form_rules, lambda r: r.section_id)
    d.dashboard_views = _merge(d.dashboard_views, patch.dashboard_views, lambda v: v.entity)
    s.unsure = list(dict.fromkeys(s.unsure + [" ".join(u.split())[:300] for u in patch.unsure if u.strip()]))  # D-309
    return tidy(s, one_page), (d if d.recipes or d.entities or d.routes else None)


def unplanned_changes(brief: ClarifiedBrief, comps: list[PlannedComponent]) -> list[Assumption]:
    """D-309 (plan 4.4): a feature with an agreed change (adapt_note) whose section has neither a customise nor a
    custom part gets a plain note on the plan screen, so the change is not lost without a word."""
    done = {c.feature_id for c in comps if c.customise or c.custom}
    return [Assumption(text=f'"{f.name}": the change you agreed ("{f.adapt_note.rstrip(".")}") is not in this plan '
                            "yet; the usual version is used. Ask for it with Change.",
                       reason="Planned without the agreed change")
            for f in brief.features if f.adapt_note and f.id not in done]


def form_sections(plan: BuildPlan) -> list[str]:
    """Sections that send something to the site's backend: catalogue forms, and custom parts that send fields (KI-07)
    or were given a form rule."""
    specs = {s.spec_id: s for s in plan.custom_specs}
    out = [c.section_id for c in plan.components
           if (c.custom and specs.get(c.custom_spec_id) and specs[c.custom_spec_id].sends)
           or (not c.custom and any(n["name"] == "onSubmit" for n in needs_of(c, specs)))]
    custom = {c.section_id for c in plan.components if c.custom}
    return out + [r.section_id for r in plan.form_rules if r.section_id in custom and r.section_id not in out]


def live_sections(plan: BuildPlan) -> list[str]:
    specs = {s.spec_id: s for s in plan.custom_specs}
    return [c.section_id for c in plan.components if any(n["kind"] == "live" for n in needs_of(c, specs))]


def data_sections(plan: BuildPlan) -> list[dict]:
    """What call 2 is told about each section that sends or shows data."""
    specs = {s.spec_id: s for s in plan.custom_specs}
    out = []
    for c in plan.components:
        needs = needs_of(c, specs)
        spec = specs.get(c.custom_spec_id) if c.custom else None
        sends = spec.sends if spec else [f["name"] for n in needs for f in n.get("submit_fields") or []]
        live = [n["name"] for n in needs if n["kind"] == "live"]
        is_form = bool(spec and spec.sends) or any(n["name"] == "onSubmit" for n in needs)
        if sends or live or is_form:
            out.append({"section_id": c.section_id, "feature_id": c.feature_id, "component_id": c.component_id,
                        "is_form": is_form, "sends": sends, "shows_live": live})
    return out


def custom_file(part_id: str) -> tuple[str, str]:
    """(file, export name) of a model-written part (D-228): its own folder, a PascalCase name from its id."""
    slug = re.sub(r"[^a-z0-9-]+", "-", part_id.lower()).strip("-") or "part"
    name = "".join(w.capitalize() for w in slug.split("-") if w)
    return f"components/custom/{slug}/{slug}.tsx", (name if name[:1].isalpha() else f"Part{name}")


def _spec(spec, page_ids: set[str]) -> CustomComponentSpec:
    needs = [Need(**{**n.model_dump(exclude={"item_fields"}),
                     "item_fields": [Need(**f.model_dump()) for f in n.item_fields]}) for n in spec.needs]
    file, export_name = custom_file(spec.spec_id)
    return CustomComponentSpec(spec_id=spec.spec_id, feature_id=spec.feature_id, name=spec.name,
                               page=spec.page_id if spec.page_id in page_ids else "home", purpose=spec.purpose,
                               behaviour=spec.behaviour, needs=needs, ui_notes=spec.ui_notes,
                               sends=[f.strip() for f in spec.sends if f.strip()], file=file, export_name=export_name,
                               own_form=spec.own_form and bool(spec.sends), calls=list(dict.fromkeys(spec.calls)))


def custom_data(plan: BuildPlan) -> None:
    """Each custom part's data, from the API routes that serve its section (D-403): the tables it shows (GET), the
    table it sends to (POST) and the visitor calls it may run (only calls the plan has). The writer, the safety scan
    and integration check I9 read these; a part may touch nothing else."""
    specs = {s.spec_id: s for s in plan.custom_specs}
    calls = {c.call_id for c in plan.visitor_calls}
    tables = {e.name for e in plan.data_entities}
    for c in plan.components:
        spec = specs.get(c.custom_spec_id or "") if c.custom else None
        if not spec or spec.spec_id.startswith("custom-call-"):
            continue
        mine = [r for r in plan.api_routes if c.section_id in r.used_by and r.entity in tables]
        spec.reads = sorted({r.entity for r in mine if r.method == "GET"})
        spec.sends_to = next((r.entity for r in mine if r.method == "POST"), None)
        spec.calls = [x for x in spec.calls if x in calls]


def _sample(p) -> object:
    text = (p.sample_text or "").strip()
    if p.type == "number":
        return float(text) if re.fullmatch(r"-?\d+(\.\d+)?", text) else 0
    if p.type == "boolean":
        return text.lower() in ("true", "yes", "1")
    return [x.strip() for x in text.split(",") if x.strip()] if p.type == "string[]" else text


def _customise(c) -> Customise | None:
    """The planner's customise choice as the plan's own form; an empty change is no customisation (D-285)."""
    change = (c.change or "").strip()
    return Customise(change=change, extra_props=[ExtraProp(name=p.name.strip(), type=p.type, sample=_sample(p))
                                                 for p in c.extra_props]) if change else None


def _components(site: SiteDesign, brief: ClarifiedBrief, cat: Catalogue,
                specs: dict[str, CustomComponentSpec]) -> list[PlannedComponent]:
    out = [PlannedComponent(section_id=sid, page="all", role="layout", component_id=cid, feature_id=fid)
           for sid, cid, fid in fixed.site_wide(brief, cat)]
    limitations = {f.id: f.limitation for f in brief.features}
    calls = {c.call_id: c for c in brief.visitor_calls} if planner_owns_visitor_pages() else {}
    no_hero = bool(site.no_hero_reason.strip())        # D-402: the brief asked for no banner; Home gets a plain title
    for page in site.pages:
        first = (fixed.HERO if page.page_id == "home" and not no_hero
                 else (section_id(page.page_id, "header"), *fixed.PAGE_HEADER))
        out.append(PlannedComponent(section_id=first[0], page=page.page_id, role="layout",
                                    component_id=first[1], feature_id=first[2]))
        out.append(PlannedComponent(section_id=section_id(page.page_id, fixed.SEO[0]), page=page.page_id,
                                    role="layout", component_id=fixed.SEO[1], feature_id=fixed.SEO[2]))
        for order, s in enumerate((s for s in site.sections if s.page_id == page.page_id), start=1):
            if s.visitor_call:                     # the planner placed a visitor call: code draws it from its recipe
                call = calls.get(s.visitor_call)   # (an unknown call, or the flag off: dropped; code places the page)
                if call and f"{call.call_id}.call" not in {c.section_id for c in out}:   # a second place: dropped
                    out.append(_call_section(call, page.page_id, order, specs,
                                             s.rationale or "The planner placed it; code draws it from its recipe"))
                continue
            custom = bool(s.custom_spec_id) and not s.component_id
            if custom and s.custom_spec_id in specs:
                specs[s.custom_spec_id].limitation = limitations.get(s.feature_id)
            out.append(PlannedComponent(
                section_id=section_id(page.page_id, s.feature_id), page=page.page_id, order=order,
                role="custom" if custom else "feature", feature_id=s.feature_id,
                component_id=None if custom else s.component_id, custom=custom,
                custom_spec_id=s.custom_spec_id if custom else None,
                settings={x.name: x.value for x in s.settings}, rationale=s.rationale,
                showcase=(s.showcase or "").strip() or None if not custom and not s.customise else None,
                customise=_customise(s.customise) if not custom and s.component_id and s.customise else None))
    used = {c.custom_spec_id for c in out}
    for sid in [sid for sid in specs if sid not in used and any(s.custom_spec_id == sid and s.visitor_call in calls
                                                                    for s in site.sections)]:
        del specs[sid]                             # the planner's own spec for a call section is not needed
    return out


def _together_pages(site: SiteDesign, pages: list[PlannedPage], comps: list[PlannedComponent]) -> None:
    """Blog posts: the post page goes with the blog list (D-203 note), outside the menu."""
    for fid, (_, extra, route) in fixed.TOGETHER.items():
        if any(c.feature_id == fid for c in comps) and not any(p.route == route for p in pages):
            pid = extra
            pages.append(PlannedPage(page_id=pid, route=route, title="Post", in_menu=False,
                                     purpose="One page per item, opened from the list"))
            comps.append(PlannedComponent(section_id=f"{pid}.{fid}", page=pid, role="feature", feature_id=fid,
                                          component_id=extra))
            comps.append(PlannedComponent(section_id=section_id(pid, fixed.SEO[0]), page=pid, role="layout",
                                          component_id=fixed.SEO[1], feature_id=fixed.SEO[2]))


CALL_PREFIX = "custom-call-"


def planner_owns_visitor_pages() -> bool:
    """The Planning Agent decides where each visitor call goes: its own page or a section on a page it already
    planned, in the menu or not (D-334). PLANNER_OWNS_VISITOR_PAGES=off brings back the page code always added."""
    return os.getenv("PLANNER_OWNS_VISITOR_PAGES", "on").strip().lower() not in ("off", "0", "false")


def _call_section(call, page_id: str, order: int, specs: dict[str, CustomComponentSpec], rationale: str) -> PlannedComponent:
    """The one section that shows a visitor call. Code draws it from the call's recipe; no model writes it."""
    spec_id = CALL_PREFIX + call.call_id.replace("_", "-")
    file, export = custom_file(spec_id)
    specs[spec_id] = CustomComponentSpec(spec_id=spec_id, feature_id=call.call_id, name=call.title, page=page_id,
                                         purpose=call.plain, file=file, export_name=export)
    return PlannedComponent(section_id=f"{call.call_id}.call", page=page_id, order=order, role="custom",
                            feature_id=call.call_id, custom=True, custom_spec_id=spec_id, rationale=rationale)


def _visitor_pages(brief: ClarifiedBrief, pages: list[PlannedPage], comps: list[PlannedComponent],
                   specs: dict[str, CustomComponentSpec]) -> None:
    """What visitors can do with their own record (D-326): a call the planner did not place (or every call, with the
    flag off) gets a page of its own, with the usual header and search head, and one section that code draws from
    the call's recipe."""
    placed = {c.section_id for c in comps}
    for call in brief.visitor_calls:
        pid = call.call_id
        if f"{pid}.call" in placed:
            continue
        if any(p.page_id == pid for p in pages):   # the planner made a page by the call's name but no section for it
            last = max((c.order for c in comps if c.page == pid), default=0)
            comps.append(_call_section(call, pid, last + 1, specs, "The page is for this call; code draws it"))
            continue
        route, n = "/" + pid.replace("_", "-"), 1
        while any(p.route == route for p in pages):
            n += 1
            route = f"/{pid.replace('_', '-')}-{n}"
        pages.append(PlannedPage(page_id=pid, route=route, title=call.title, in_menu=False, purpose=call.plain))
        header = section_id(pid, "header")
        comps.append(PlannedComponent(section_id=header, page=pid, role="layout", component_id=fixed.PAGE_HEADER[0],
                                      feature_id=fixed.PAGE_HEADER[1]))
        comps.append(PlannedComponent(section_id=section_id(pid, fixed.SEO[0]), page=pid, role="layout",
                                      component_id=fixed.SEO[1], feature_id=fixed.SEO[2]))
        comps.append(_call_section(call, pid, 1, specs, "The owner asked for it; code draws it from its recipe"))


def settle_visitor_calls(plan: BuildPlan, brief: ClarifiedBrief) -> None:
    """Once the data is known: keep the calls whose recipe the site's own tables can run, and take the rest off the site
    (page, sections, texts) with a plain note, so the owner is told instead of a page that cannot work."""
    from agents.database_generator import recipes
    from agents.database_generator.compile import UnsafeName, compile_schema
    if not brief.visitor_calls:
        return
    try:
        tables = compile_schema(plan.data_entities, "check_calls").schema_json["tables"]
    except UnsafeName:
        tables = []
    plan.visitor_calls = []
    for call in brief.visitor_calls:
        why = recipes.problems(call.recipe, tables) if tables else ["the site keeps no data for it"]
        if not why:
            plan.visitor_calls.append(call.model_copy(deep=True, update={"plain": recipes.describe(call.recipe, tables)}))
            continue
        _take_off(plan, call.call_id)
        plan.not_built.append(NotBuilt(asked=call.title, reason="This site's records cannot do that: " + "; ".join(why),
                                       alternative="You can see and change every record in your dashboard."))
    plan.footer_links = list(plan.footer_links)
    pages = {p.page_id: p for p in plan.pages}
    for call in plan.visitor_calls:                # visitors must be able to find the page that holds each call
        page = next((c.page for c in plan.components if c.section_id == f"{call.call_id}.call"), None)
        if page in pages and not pages[page].in_menu and page not in plan.footer_links:
            plan.footer_links.append(page)


def _take_off(plan: BuildPlan, call_id: str) -> None:
    """Take a call that cannot run off the site: its section and spec, and its page when nothing of the page's own
    is left on it (a page made only for the call)."""
    section = next((c for c in plan.components if c.section_id == f"{call_id}.call"), None)
    if not section:
        return
    gone = {section.section_id}
    left = [c for c in plan.components if c.page == section.page and c.role != "layout" and c.section_id not in gone]
    if not left:
        gone |= {c.section_id for c in plan.components if c.page == section.page}
        plan.pages = [p for p in plan.pages if p.page_id != section.page]
        plan.footer_links = [x for x in plan.footer_links if x != section.page]
    plan.components = [c for c in plan.components if c.section_id not in gone]
    plan.custom_specs = [s for s in plan.custom_specs if s.spec_id != section.custom_spec_id]
    plan.texts = [x for x in plan.texts if not any(x.slot_id.startswith(g + ".") for g in gone)]
    for p in plan.pages:
        p.section_ids = [x for x in p.section_ids if x not in gone]


def drop_twin_forms(plan: BuildPlan) -> None:
    """D-481: two forms on one page that save to the same table are one form. A custom form there goes, and the other
    form takes its place (a ready form first, else the first one); its tests point there too (`merged_forms`)."""
    custom = {c.section_id: c for c in plan.components if c.custom}
    by_key: dict[tuple, list[str]] = {}
    for rule in plan.form_rules:
        page = next((c.page for c in plan.components if c.section_id == rule.section_id), None)
        if page and page != "all":
            by_key.setdefault((page, rule.route_id), []).append(rule.section_id)
    gone: set[str] = set()
    for (page, route), sids in by_key.items():
        if len(sids) < 2:
            continue
        keep = next((s for s in sids if s not in custom), sids[0])
        for sid in sids:
            if sid != keep and sid in custom:
                gone.add(sid)
                plan.merged_forms[custom[sid].feature_id] = keep
                plan.assumptions.append(Assumption(
                    text=f"One form on the {page} page: '{custom[sid].feature_id}' is part of '{keep}'",
                    reason="Both saved to the same place, so a second form would only repeat the first"))
    if not gone:
        return
    specs = {custom[s].custom_spec_id for s in gone}
    plan.components = [c for c in plan.components if c.section_id not in gone]
    plan.custom_specs = [s for s in plan.custom_specs if s.spec_id not in specs]
    plan.texts = [x for x in plan.texts if not any(x.slot_id.startswith(g + ".") for g in gone)]
    plan.form_rules = [r for r in plan.form_rules if r.section_id not in gone]
    for p in plan.pages:
        p.section_ids = [x for x in p.section_ids if x not in gone]
    for r in plan.api_routes:
        r.used_by = [x for x in r.used_by if x not in gone]
    plan.api_routes = [r for r in plan.api_routes if r.used_by]


def _text_slots(comps: list[PlannedComponent], specs: dict[str, CustomComponentSpec],
                old: list[TextSlot]) -> list[TextSlot]:
    kept = {t.slot_id: t for t in old}
    slots = []
    for c in comps:
        for n in needs_of(c, specs):
            if n["kind"] == "copy" and (c.component_id != fixed.SEO[1] or n["name"] in fixed.SEO_TEXT):
                sid = f"{c.section_id}.{n['name']}"
                limit = fixed.SEO_TEXT[n["name"]] if c.component_id == fixed.SEO[1] else n.get("max_length") or 200
                slot = TextSlot(slot_id=sid, section_id=c.section_id, prop=n["name"], max_length=limit)
                if sid in kept:
                    slot.text, slot.alternatives = kept[sid].text, kept[sid].alternatives
                    slot.action_word, slot.flagged = kept[sid].action_word, kept[sid].flagged
                slots.append(slot)
    return slots


def _work_plan(plan: BuildPlan) -> list[WorkTask]:
    no_db, no_api = not plan.data_entities, not plan.api_routes
    why = "the site stores nothing"
    return [
        WorkTask(task_id="database", owns=["database/"], skip=no_db, skip_reason=why if no_db else ""),
        WorkTask(task_id="backend", depends_on=["database"], owns=["backend/"], skip=no_api,
                 skip_reason=why if no_api else ""),
        WorkTask(task_id="frontend", owns=["frontend/"]),
        WorkTask(task_id="content_form", owns=["content/"]),
        WorkTask(task_id="integration", depends_on=["frontend", "backend", "database"], owns=["integration/"]),
    ]


def _test_map(brief: ClarifiedBrief, plan: BuildPlan) -> list[PlanTestLink]:
    links = []
    for t in brief.test_cases:
        sections = [c.section_id for c in plan.components if c.feature_id == t.requirement_ref]
        sections = sections or ([plan.merged_forms[t.requirement_ref]] if t.requirement_ref in plan.merged_forms else [])
        routes = [r.route_id for r in plan.api_routes if set(r.used_by) & set(sections)]
        links.append(PlanTestLink(test_id=t.test_id, targets=sections + routes))
    return links


def _link_name(link: str, names: set[str]) -> str:
    """'service_id -> services (optional)' or 'service_id' -> 'services' (KI-22): the entity a link points to."""
    target = re.sub(r"\(.*?\)", "", link.split("->")[-1]).strip().split(" ")[0] if link.strip() else link
    if target not in names and target.endswith("_id"):
        base = target[:-3]
        target = next((n for n in (base, f"{base}s", f"{base}es") if n in names), target)
    return target


def route_fields(plan: BuildPlan, added: set[str] = frozenset()) -> None:
    """D-242: the fields of routes on recipe record types come from code. POST: the model's valid fields plus every
    required one and any field the owner added (`added`); GET: never a visitor's details. Form rules follow."""
    entities = {e.name: e for e in plan.data_entities}
    for r in plan.api_routes:
        e = entities.get(r.entity or "")
        if not e or not e.pattern:
            continue
        worked_out = e.not_from_visitor()
        names = [f.name for f in e.fields if f.name not in worked_out]          # code fills these, not the visitor
        if r.method == "POST":
            sent = [f for f in r.request_fields if f in names]
            r.request_fields = sent + [f.name for f in e.fields if f.name in names and f.name not in sent
                                       and ((f.required and f.default is None) or f.name == "area" or f"{e.name}.{f.name}" in added)]
        elif r.method == "GET":
            r.request_fields = []               # code owns the query (a list, or a day's free times); live: 'date'
            r.response_fields = [f.name for f in e.fields if not f.personal]
    renamed = _real_paths(plan, entities)
    routes = {r.route_id: r for r in plan.api_routes}
    for rule in plan.form_rules:
        rule.route_id = renamed.get(rule.route_id, rule.route_id)
        route = routes.get(rule.route_id)
        e = entities.get(route.entity or "") if route else None
        if e and e.pattern:
            required = {f.name for f in e.fields if f.required}
            rule.required_fields = [f for f in route.request_fields if f in required]


def _real_paths(plan: BuildPlan, entities: dict) -> dict[str, str]:
    """D-247: routes of recipe record types get the paths every site really has: POST and GET /api/data/{table}, and
    GET /api/data/{table}/availability for reading a booking table (its rows are never public). Routes that end up
    the same are merged. Returns old route id -> new."""
    renamed, kept = {}, {}
    for r in plan.api_routes:
        e = entities.get(r.entity or "")
        if e and e.pattern:
            booking = (any(x.kind in ("within_hours", "no_overlap") and x.enabled for x in e.rules)
                       or bool(slot_pick_entities(plan.data_entities, e.name)))
            if r.method == "GET" and e.role == "submission" and not booking:
                continue          # visitors' messages are private and have no free times (integration check I3, D2)
            tail = "/availability" if r.method == "GET" and e.role == "submission" else ""
            old, r.path = r.route_id, f"/api/data/{e.name}{tail}"
            r.route_id = renamed[old] = f"{r.method} {r.path}"
        if r.route_id in kept:
            same = kept[r.route_id]
            same.used_by = list(dict.fromkeys(same.used_by + r.used_by))
            same.satisfies = list(dict.fromkeys(same.satisfies + r.satisfies))
            same.request_fields = list(dict.fromkeys(same.request_fields + r.request_fields))
        else:
            kept[r.route_id] = r
    plan.api_routes = list(kept.values())
    return renamed


REVIEW_FORM = "custom-review-form"


def ensure_review_form(plan: BuildPlan) -> None:
    """Visitor reviews need a form that sends them. When the plan has the reviews record type and no section posts
    to it, code adds the form's section next to the section that shows reviews (Testimonials today; or on the home page); the form itself is the code-built
    DataForm, so no model writes it (agent-plumbing Day 4). A form the planner already placed is left alone."""
    e = next((x for x in plan.data_entities if x.role == "submission" and x.public_status), None)
    if not e or any(s.spec_id == REVIEW_FORM for s in plan.custom_specs):
        return
    if any(r.method == "POST" and r.entity == e.name and r.used_by for r in plan.api_routes):
        return
    from agents.backend_generator.site_lists import shows_reviews
    near = next((c for c in plan.components if shows_reviews(c.component_id)), None)   # the section that shows reviews
    page_id = near.page if near and near.page != "all" else "home"
    page = next((p for p in plan.pages if p.page_id == page_id), None)
    if page is None:
        return
    file, export = custom_file(REVIEW_FORM)
    plan.custom_specs.append(CustomComponentSpec(
        spec_id=REVIEW_FORM, feature_id=REVIEW_FORM, name="Review form", page=page_id,
        purpose="Visitors send their name, a rating from 1 to 5 and a comment; the owner approves each one before it shows.",
        sends=[f.name for f in e.fields if f.name != "status"], file=file, export_name=export))
    section = f"{page_id}.review-form"
    top = max((c.order for c in plan.components if c.page == page_id), default=0)
    plan.components.append(PlannedComponent(section_id=section, page=page_id, order=top + 1, role="custom",
                                            feature_id=REVIEW_FORM, custom=True, custom_spec_id=REVIEW_FORM,
                                            rationale="Visitors send reviews; code draws the form"))
    after = page.section_ids.index(near.section_id) + 1 if near and near.section_id in page.section_ids else len(page.section_ids)
    page.section_ids.insert(after, section)
    e.feature_ids = list(dict.fromkeys([*e.feature_ids, REVIEW_FORM]))


def complete_data(plan: BuildPlan) -> None:
    """Code fixes for the data contract. Live runs left POST routes with no `used_by`, named sections by feature
    id, left out form rules and dashboard views, and added routes nothing calls; all of this follows from the
    sections, so code completes it instead of spending a fix round."""
    by_key: dict[str, list[str]] = {}
    for c in plan.components:
        for key in (c.section_id, c.feature_id, c.component_id):
            if key:
                by_key.setdefault(key, []).append(c.section_id)

    def resolve(keys: list[str]) -> list[str]:
        return list(dict.fromkeys(s for k in keys for s in by_key.get(k, [])))

    entities = {e.name: e for e in plan.data_entities}
    for e in plan.data_entities:
        e.links = list(dict.fromkeys(_link_name(link, set(entities)) for link in e.links))
    feature_of = {c.section_id: c.feature_id for c in plan.components}

    for r in plan.api_routes:
        r.route_id, r.used_by = f"{r.method} {r.path}", resolve(r.used_by)
    plan.api_routes = [r for r in plan.api_routes if r.entity in entities]   # a route must use a stored type
    route_fields(plan)
    routes = {r.route_id: r for r in plan.api_routes}
    by_path = {(r.method, r.path): r.route_id for r in plan.api_routes}
    rules = []
    for rule in plan.form_rules:
        sections = resolve([rule.section_id])
        method, _, path = rule.route_id.partition(" ")
        rule.route_id = by_path.get((method, path), rule.route_id)
        if sections and rule.route_id in routes:
            rule.section_id = sections[0]
            rules.append(rule)
    plan.form_rules = rules

    def entity_serves(r, sid):
        return feature_of.get(sid) in entities[r.entity].feature_ids

    for sid in form_sections(plan):
        if any(r.section_id == sid for r in plan.form_rules):
            continue
        posts = [r for r in plan.api_routes if r.method == "POST"]
        unclaimed = [r for r in posts if not r.used_by]
        route = (next((r for r in posts if sid in r.used_by), None)
                 or next((r for r in posts if entity_serves(r, sid)), None)
                 or (unclaimed[0] if len(unclaimed) == 1 else None))
        if route is None:                                # D-247: a recipe table serving this form gets its route
            e = next((x for x in plan.data_entities if x.pattern and x.role == "submission"
                      and feature_of.get(sid) in x.feature_ids and any(f.name == "status" for f in x.fields)), None)
            if e is None:
                continue
            route = ApiRoute(route_id=f"POST /api/data/{e.name}", method="POST", path=f"/api/data/{e.name}",
                             entity=e.name, used_by=[])
            plan.api_routes.append(route)
        if sid not in route.used_by:
            route.used_by.append(sid)
        required = {f.name for f in entities[route.entity].fields if f.required}
        plan.form_rules.append(FormRule(section_id=sid, route_id=route.route_id,
                                        required_fields=[f for f in route.request_fields if f in required]))
    for sid in live_sections(plan):
        if not any(sid in r.used_by for r in plan.api_routes):
            route = next((r for r in plan.api_routes if r.method == "GET" and entity_serves(r, sid)), None)
            if route:
                route.used_by.append(sid)

    plan.api_routes = [r for r in plan.api_routes if r.used_by]
    used = {r.entity for r in plan.api_routes}
    while True:                                           # booking -> class -> trainer keeps all three (KI-11)
        patterns = {e.pattern for e in plan.data_entities if e.name in used and e.pattern not in ("", "custom")}
        extra = ({link for e in plan.data_entities if e.name in used for link in e.links}
                 | {e.name for e in plan.data_entities if e.pattern in patterns}) - used  # a recipe stays whole
        if not extra:
            break
        used |= extra
    plan.data_entities = [e for e in plan.data_entities if e.name in used]
    plan.form_rules = [r for r in plan.form_rules if r.route_id in {x.route_id for x in plan.api_routes}]
    kept = {e.name for e in plan.data_entities}
    plan.dashboard_views = [v for v in plan.dashboard_views if v.entity in kept]
    viewed = {v.entity for v in plan.dashboard_views}
    plan.dashboard_views += [
        DashboardView(entity=e.name, title=e.label or e.name.replace("_", " ").capitalize(),
                      columns=[f.label or f.name.replace("_", " ").capitalize() for f in e.fields],
                      statuses=_status(e).options if _status(e) else ["New", "Done"],
                      default_status=(_status(e).default if _status(e) else None) or "New")
        for e in plan.data_entities if e.name not in viewed and any(f.personal for f in e.fields)]
    route_fields(plan)                                   # routes made above get their fields and real paths too


def _status(e):
    return next((f for f in e.fields if f.name == "status" and f.type == "choice" and f.options), None)


def _follow_reference(plan: BuildPlan, reference: dict | None) -> None:
    """D-237: what was measured on the user's reference site wins over the model's taste, like a hex code the user
    typed (D-158). Only measured facts; the rest of the direction stays the model's choice for this business."""
    corners = (reference or {}).get("corners")
    if corners in ("sharp", "soft", "round"):
        plan.direction.corners = corners
        if corners == "sharp":
            plan.direction.images = "square"


def _vary_neighbours(plan: BuildPlan) -> None:
    """Code fix (D-224): when two neighbouring sections on a page share a layout family, the second one switches to a
    variant of another family, so pages do not repeat themselves. No model call is spent on it."""
    by_id = {c.section_id: c for c in plan.components}
    for page in plan.pages:
        sections = [by_id[s] for s in page.section_ids if s in by_id]
        for before, c in zip(sections, sections[1:]):
            family = fixed.layout_family(c.component_id, c.settings)
            if family is None or family != fixed.layout_family(before.component_id, before.settings):
                continue
            nxt = next((c for c in sections[sections.index(c) + 1:2 + sections.index(c)]), None)
            avoid = {family, fixed.layout_family(nxt.component_id, nxt.settings) if nxt else None}
            other = next((v for v, f in fixed.VARIANT_FAMILY[c.component_id].items() if f not in avoid), None)
            if other:
                c.settings["variant"] = other


LEFT_OUT_OK = {"phone", "whatsapp", "email", "address", "opening_hours", "map_url", "social_handles"}


def _left_out(site: SiteDesign) -> set[str]:
    """Contact details the business does not have (D-403): not asked on the details form and never filled with a
    sample; the sections that show them leave them out. Only plain contact details may be left out."""
    return {k.strip() for k in site.left_out_details if k.strip() in LEFT_OUT_OK}


def build_plan(brief: ClarifiedBrief, retrieval: RetrievalResult, site: SiteDesign, data: DataDesign | None,
               cat: Catalogue, old_texts: list[TextSlot] | None = None, start: dict | None = None) -> BuildPlan:
    pages = [p.model_copy(deep=True) for p in site.pages]
    specs = {s.spec_id: _spec(s, {p.page_id for p in pages}) for s in site.custom_specs}
    comps = _components(site, brief, cat, specs)
    _together_pages(site, pages, comps)
    _visitor_pages(brief, pages, comps, specs)
    for p in pages:
        p.section_ids = [c.section_id for c in sorted(comps, key=lambda c: c.order)
                         if c.page == p.page_id and c.component_id != fixed.SEO[1]]
    data = data or DataDesign()
    plan = BuildPlan(
        brief_version=brief.version, pages=pages, footer_links=site.footer_links, components=comps,
        custom_specs=list(specs.values()), theme=dict(brief.theme or {}), profile=[f.model_copy() for f in brief.profile],
        content_schema=[f for f in derive_content_schema(comps, specs) if f.key not in _left_out(site)], texts=_text_slots(comps, specs, old_texts or []),
        api_routes=data.routes, dashboard_views=data.dashboard_views,
        form_rules=[r.model_copy(deep=True) for r in data.form_rules],
        not_built=[NotBuilt(asked=u.asked, reason=u.reason, alternative=u.alternative_text) for u in brief.unsupported],
        direction=site.direction or DesignDirection(),
        assumptions=list(brief.assumptions)            # what was decided for the user before planning (D-219)
        + [Assumption(text=u, reason="Chosen while planning the site") for u in site.unsure]
        + ([Assumption(text="Home starts with a plain title instead of a big banner", reason=site.no_hero_reason.strip())]
           if site.no_hero_reason.strip() else [])
        + unplanned_changes(brief, comps),
        accessibility=list(fixed.ACCESSIBILITY_RULES),
        left_out_details=sorted(_left_out(site)),
        locale=brief.locale.model_copy(),
    )
    plan.data_entities, plan.data_recipes, plan.data_problems = data_patterns.build(data, brief.data_choices, brief.status_steps, brief.owner_rules)
    if start:                                            # code dealt the direction; the model only repaired fit (D-239)
        model = (site.direction or DesignDirection()).model_dump()
        chosen, plan.direction_changes = direction.settle(
            model, start, {c.field: c.reason for c in site.direction_changes}, len(plan.pages))
        plan.direction, plan.direction_preset = DesignDirection(**chosen, chosen=True), start["preset"]
    else:
        _follow_reference(plan, brief.style_reference)
    _vary_neighbours(plan)
    plan.sample_content = sample_content(plan.content_schema, brief.business_type,
                                         list_sizes(plan.components, brief.profile,
                                                    {f.feature_id: k for f in cat.features.values() for k, _ in f.implied_by}))     # "2 branches" -> 2 cards (D-342)
    use_stated_name(plan)
    for c in plan.components:                            # code-placed parts take their layout from the direction
        if c.component_id == fixed.HERO[1]:
            c.settings["variant"] = plan.direction.hero_variant
        elif c.component_id == "footer":
            c.settings["variant"] = plan.direction.footer_variant
    ensure_review_form(plan)
    complete_data(plan)
    drop_twin_forms(plan)
    settle_visitor_calls(plan, brief)
    if held := data_patterns.hold_details(plan, brief.visitor_details):      # check 30 by code (D-251)
        route_fields(plan, held)
    if held := data_patterns.hold_form_fields(plan, [f.value for f in brief.profile if f.key == "form_field" and f.sure]):
        route_fields(plan, held)                                                # the owner's own form fields (D-300)
    if held := data_patterns.hold_areas(plan, brief.service_areas):          # only the owner's areas (D-269)
        route_fields(plan, held)
    data_patterns.hold_radius(plan, next((f.value for f in brief.profile if f.key == "delivery_radius_km" and f.sure), None))   # Day 2
    entities = {e.name: e for e in plan.data_entities}
    routes = {r.route_id: r for r in plan.api_routes}
    slot_ids = {t.slot_id for t in plan.texts}
    for rule in plan.form_rules:                        # fixed privacy rule (plan v2 §4, decision 16)
        entity = entities.get(routes[rule.route_id].entity or "") if rule.route_id in routes else None
        rule.consent_required = bool(entity and any(f.personal for f in entity.fields))
        success = f"{rule.section_id}.successMessage"
        rule.success_slot = success if success in slot_ids else None
    custom_data(plan)
    plan.execution_order = _work_plan(plan)
    plan.test_map = _test_map(brief, plan)
    return plan


def needs_data(plan: BuildPlan, wants_reviews: bool = False) -> bool:
    """Call 2 runs only for sites that send or show stored data (or where the owner asked for visitor reviews)."""
    return bool(form_sections(plan) or live_sections(plan) or wants_reviews)


def component_inputs(component_ids: list[str]) -> dict[str, list[dict]]:
    """Each found component's inputs for the site design call: names, kinds and allowed setting values."""
    needs = load_needs()
    return {cid: [{"name": n["name"], "kind": n["kind"], **({"type": n["type"]} if n["kind"] == "setting" else {})}
                  for n in needs.get(cid, {}).get("needs", []) if n["kind"] != "code"]
            for cid in component_ids}
