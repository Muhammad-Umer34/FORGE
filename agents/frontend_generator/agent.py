# D:\FYP\FORGE-1\agents\frontend_generator\agent.py
"""The frontend agent's run (D-240, D-228 - D-230): what happens after the owner approves the plan. Each step sends a
progress event to the studio (message, and `input`, `url` or `file` where it has one):
1. the input it received (a summary of the plan);
2. compile the site from the plan by code (library parts, layout, theme, pages);
3. live preview (if on): start `next dev` with the theme and layout, then write the pages one by one;
4. custom parts and showcase sections: written by the model, at most 3 at once, cleaned by the post-processors;
5. gate: type check and production build, with code fixes, model fix rounds and fallbacks for the model's parts;
6. save every file (code-made and model-written marked apart).
Model-written code only enters a site through the gate: with the gate off (tests, quick runs) custom parts keep their
fallback section and no model is called. It reaches the live preview only after the safety scan passed (D-401), and it
always runs in the visitor's browser only (the compiler's client wrapper), never in Node on FORGE's machine."""
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from agents import preview
from agents.file_store import active_store
from agents.frontend_generator import code_scan
from agents.frontend_generator.compiler import Site, _name, compile_site, input_summary
from agents.frontend_generator.custom_writer import Part, cached, keep_in_cache, parts_to_write, write_parts
from agents.frontend_generator.gate import GateResult, run_gate
from agents.frontend_generator.variant_writer import write_variant
from agents.frontend_generator.postprocess import own_links, postprocess
from agents.gateway import CallUsage
from agents.state import AgentArtifacts, BuildPlan, PartOutcome, RunConfig, UsageSummary

BUILDING_PAGE = ('export default function Page() {\n  return (\n    <section className="mx-auto max-w-2xl px-6 py-24 '
                 'text-center">\n      <p className="text-sm text-muted-foreground">FORGE is writing your site…</p>\n'
                 '    </section>\n  )\n}\n')


def _total(usages: list[CallUsage]) -> UsageSummary:
    return UsageSummary(calls=sum(u.calls for u in usages), prompt_tokens=sum(u.prompt_tokens for u in usages),
                        completion_tokens=sum(u.completion_tokens for u in usages),
                        unknown_token_calls=sum(u.unknown_token_calls for u in usages),
                        total_latency_ms=sum(u.latency_ms for u in usages),
                        estimated_cost_usd=round(sum(u.cost_usd for u in usages), 6))


def run(plan: BuildPlan, business_type: str | None, request_id: str, config: RunConfig,
        progress: Callable[[dict], None], budget_usd: float = 1.0,
        report: dict | None = None, details: dict | None = None) -> tuple[AgentArtifacts, UsageSummary]:
    """`report`, when given, is filled with the run's numbers (the builder evaluation reads them)."""
    say = lambda message, **extra: progress({"stage": "frontend", "message": message, **extra})
    summary = input_summary(plan, business_type)
    sections = sum(len(p["sections"]) for p in summary["pages"])
    fonts = (summary["theme"].get("fonts") or {}).get("heading") or "Inter"
    say(f"Frontend agent received the plan: {len(plan.pages)} pages, {sections} sections, "
        f"direction {plan.direction_preset or 'chosen'}, font {fonts}", input=summary)

    parts = parts_to_write(plan, Site(plan, business_type, request_id)) if config.build_gate else []
    files = compile_site(plan, business_type, request_id, details=details)
    say(f"Wrote {len(files)} files from the plan, no model call needed"
        + (f"; {len(parts)} custom part{'s' if len(parts) > 1 else ''} to write with AI" if parts else ""))
    live = _preview(plan, files, request_id, say) if config.preview else None

    routes = {p.route for p in plan.pages}
    usages: list[CallUsage] = []
    part_files: dict[str, dict[str, str]] = {}
    not_written: set[str] = set()                   # section ids of model parts that could not be written (D-309)
    to_write, cache_hits = [], 0
    for part in parts:                              # D-402: a part written and built before needs no model call
        hit = cached(part)
        if hit is None:
            to_write.append(part)
        else:
            part_files[part.section_id], _, _ = postprocess(hit, part.folder, part.allowed_imports)
            part_files[part.section_id] = own_links(part_files[part.section_id], routes)[0]
            cache_hits += 1
            say(f"Took {part.name} from the part cache, no model call")
    customised = [c for c in plan.components if c.customise] if config.build_gate else []
    failed_variants = 0
    # D-404: custom parts and customised library parts are written at the same time (one pool, at most 3 calls of
    # each kind at once); each job gets its share of the budget, so together they stay inside it
    jobs = len(to_write) + len(customised)
    share = budget_usd / jobs if jobs else budget_usd
    if to_write:
        say(f"Writing {len(to_write)} custom part{'s' if len(to_write) > 1 else ''} with AI, up to 3 at a time")
    if customised:
        say(f"Customising {len(customised)} library component{'s' if len(customised) > 1 else ''} with AI")
    site = Site(plan, business_type, request_id)
    with ThreadPoolExecutor(max_workers=4) as pool:
        written_parts = pool.submit(write_parts, to_write, share * len(to_write)) if to_write else None
        variants = [(c, pool.submit(write_variant, c, plan, site.props(c), share, say)) for c in customised]
        for part, accepted, why, usage in (written_parts.result() if written_parts else []):
            usages.append(usage)
            if accepted:
                part_files[part.section_id], fixes, issues = postprocess(accepted, part.folder, part.allowed_imports)
                part_files[part.section_id], moved = own_links(part_files[part.section_id], routes)
                fixes = fixes + [f"link to {t} sent to Home (no such page)" for t in moved]
                left = sum(len(v) for v in issues.values())    # D-401: kept and said; the gate's fix rounds take them
                say(f"Wrote {part.name} (AI)" + (f", {len(fixes)} small fixes by code" if fixes else "")
                    + (f", {left} code-check issue{'s' if left > 1 else ''} for the gate" if left else ""))
            else:
                not_written.add(part.section_id)
                say(f"Could not write {part.name} ({why}); a plain section takes its place")
        for c, job in variants:                     # library components patched for this site (D-285)
            part, files_of_part, why, used = job.result()
            usages += used
            if part:
                parts, part_files[c.section_id] = parts + [part], files_of_part
                say(f"Customised {part.name}: {c.customise.change[:80]}")
            else:
                failed_variants += 1
                not_written.add(c.section_id)
                say(f"Could not customise {c.section_id} ({why[:120]}); the standard part is used")
    written = {p.section_id: p for p in parts if p.section_id in part_files}
    stats = report if report is not None else {}
    stats.update(parts=len(parts), cache_hits=cache_hits, written=len(written), write_failures=len(parts) - len(written), variant_failures=failed_variants, rounds=0, check_rounds=0,
                 safety_rounds=0, code_fixes=0, fallbacks=[], builds=0, gate_message="")

    def compile_with(keep: dict[str, Part]) -> dict[str, str]:
        return compile_site(plan, business_type, request_id,
                            {sid: {"module": p.module, "export_name": p.export_name, "variant": p.kind == "variant"}
                             for sid, p in keep.items()}, details)

    if live and written:                            # D-401: only parts the safety scan passed reach the preview
        try:
            shown = {sid: p for sid, p in written.items()
                     if not code_scan.scan_files(part_files[sid], p.folder, p.allowed_imports, p.data)}
        except code_scan.ScanUnavailable:
            shown = {}
        if shown:
            files = compile_with(shown)
            live.write({**files, **{p: c for sid in shown for p, c in part_files[sid].items()}})
            say("Custom parts added to the live preview" + ("" if len(shown) == len(written)
                                                            else " (the others wait for the safety check)"))

    status, model_paths, outcomes = "done", set(), []
    if config.build_gate:
        say("Checking the site: type check, then a production build")
        spent = sum(u.cost_usd for u in usages)
        g = run_gate(compile_with, written, {sid: part_files[sid] for sid in written}, budget_usd - spent, say,
                     build_id=f"gate-{request_id[-12:]}", cache=request_id)
        usages += g.usage
        files = g.files
        stats.update(rounds=g.rounds, check_rounds=g.check_rounds, safety_rounds=g.safety_rounds, tiers=g.tiers, code_fixes=g.code_fixes, builds=g.builds, gate_message=g.message,
                     fallbacks=[f"{name}: {why}" for name, why in g.fallbacks])
        model_paths = {p for sid in g.written for p in files if p.startswith(g.written[sid].folder)}
        model_parts = {p.section_id for p in parts} | {c.section_id for c in customised}
        outcomes = part_outcomes(plan, model_parts, not_written, g)              # D-309: told to the owner
        if g.ok:
            for part in g.written.values():
                keep_in_cache(part, files)
            say(f"Type check and production build passed ({g.builds} build{'s' if g.builds > 1 else ''}"
                + (f", {g.rounds} fix round{'s' if g.rounds > 1 else ''}" if g.rounds else "")
                + (f", {g.code_fixes} fixed by code" if g.code_fixes else "") + ")")
        else:
            status = "failed"
            say(g.message)
            say("The site did not build. This is a FORGE bug, not yours: the team has the error above.")
        if live and (g.fallbacks or g.rounds or g.code_fixes):
            live.write(files)

    if model_paths:                                  # a fix round may have written a link again
        files.update(own_links({p: files[p] for p in model_paths}, routes)[0])
    store = active_store()
    refs = store.put(request_id, {"forge/plan.json": plan.model_dump_json(indent=2),
                                  "forge/build.json": json.dumps({"business_type": business_type}),   # D-259
                                  **{p: c for p, c in files.items() if p not in model_paths}}, "code")
    if model_paths:
        refs += store.put(request_id, {p: files[p] for p in sorted(model_paths)}, "model")
    stats.update(status=status, model_files=len(model_paths), code_files=len(files) - len(model_paths),
                 in_site=sum(1 for p in written.values() if any(m.startswith(p.folder) for m in model_paths)))
    say("Frontend: done" if status == "done" else "Frontend: stopped")   # "ready" comes after integration
    return AgentArtifacts(agent="frontend", status=status, files=refs, parts=outcomes), _total(usages)


_SPENT = "the spending limit was reached"           # the gate's own reason when it drops a part for the budget


def part_outcomes(plan: BuildPlan, model_parts: set[str], not_written: set[str], gate: GateResult) -> list[PartOutcome]:
    """Per custom part and per customised library part (D-309, conversational-fit plan 2.8): built, or could not be
    finished with a plain reason and what shows instead. model_parts: section ids a model wrote (a custom form drawn by
    code is not one); not_written: those whose writing failed; gate: what the build gate kept and dropped."""
    specs = {s.spec_id: s.name for s in plan.custom_specs}
    dropped = dict(gate.fallbacks)                   # part name -> why
    out = []
    for c in plan.components:
        if c.custom:
            name, kind, instead = specs.get(c.custom_spec_id or "", c.section_id), "custom", "A plain section shows instead."
        elif c.customise:
            name, kind, instead = _name(c.component_id), "adapted", "The usual version shows instead."
        else:
            continue
        if c.section_id not in model_parts:
            reason = ""                              # drawn by code (a custom form on a recipe table)
        elif c.section_id in not_written:
            reason = f"It could not be written. {instead}"
        elif c.section_id not in gate.written:
            why = dropped.get(name if kind == "custom" else f"{name} (customised)", "")   # the gate's name for it
            reason = ("The spending limit for this site was reached. " if why == _SPENT
                      else "Its code did not pass our checks. ") + instead
        elif not gate.ok:
            reason = "The site did not build."
        else:
            reason = ""
        out.append(PartOutcome(name=name, kind=kind, built=not reason, reason=reason))
    return out


def _preview(plan: BuildPlan, files: dict[str, str], request_id: str, say: Callable) -> "preview.Preview | None":
    """Start the dev server with the theme and layout, then write each page so the open preview fills in."""
    say("Starting the live preview")
    first = {p: c for p, c in files.items() if not p.startswith("app/") or p in ("app/globals.css", "app/layout.tsx")}
    try:
        live = preview.start(request_id, {**first, "app/page.tsx": BUILDING_PAGE})
    except preview.PreviewError as error:
        say(f"The live preview could not start ({error}). The site is still written.")
        return None
    say("Live preview is running", url=live.url)
    by_route = {("app/page.tsx" if not p.route.strip("/") else f"app/{p.route.strip('/')}/page.tsx"): p
                for p in plan.pages}
    for path, page in by_route.items():
        live.write({path: files[path]})
        count = len([s for s in page.section_ids if not s.endswith(".seo")])
        say(f"Writing {page.title} ({page.route}): {count} section{'' if count == 1 else 's'}", file=path)
    live.write({p: c for p, c in files.items() if p not in first and p not in by_route})
    return live
