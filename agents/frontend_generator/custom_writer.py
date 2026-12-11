# D:\FYP\FORGE-1\agents\frontend_generator\custom_writer.py
"""
The custom-part writer (D-228): the only code in a generated site that a model writes.

A custom part is a feature our 49-part library cannot build (a loyalty stamp card, a price calculator); a showcase
section is one the planner marked to be written fresh for this business (D-224). Everything a writer could get wrong
by guessing is fixed by code first:
- the file path and export name come from the plan (`CustomComponentSpec.file`, `.export_name`);
- the props interface is written by code from the part's needs, and the page passes exactly those props, so the page
  type-checks against the part before the part exists (a showcase section keeps its library part's props type);
- every prompt is rendered from the plan (spec, props, sample values, design direction, a library section as a style
  reference), never from the chat.
One call per part, at most 3 at once (`gateway.call_files_parallel`); the spending cap counts calls still running.
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from agents.build_worker import CATALOGUE, TEMPLATE
from agents.file_store import active_store
from agents.frontend_generator import patcher
from agents.frontend_generator.compiler import LEFT_OUT, Site, _name
from agents.frontend_generator.postprocess import postprocess
from agents.gateway import CallUsage, call_files_parallel
from agents.planning.assemble import custom_file
from agents.planning.content_schema import load_needs, needs_of
from agents.state import BuildPlan, PlannedComponent

TASK = "frontend_custom"
MAX_PART_FILES = 3                           # the main file and up to 2 helpers, all in the part's folder (D-402)
REFERENCE_LIMIT = 6000                       # characters of library source shown as a style reference
_TS_TYPE = {"number": "number", "boolean": "boolean"}   # every other field type is a string (text, money, url, image…)


@dataclass
class Part:
    """One model-written part and the contract code fixed for it."""
    section_id: str
    kind: str                                # "custom" | "showcase" | "variant"
    name: str                                # what the owner calls it
    file: str                                # components/custom/<id>/<id>.tsx
    export_name: str
    props_code: str                          # the interface to copy, or the import of the library props type
    sample_props: dict = field(default_factory=dict)
    brief: str = ""                          # the user prompt
    max_rounds: int = 4                      # model fix rounds before the gate drops the part (2 for a variant, D-284)
    allowed_imports: frozenset = frozenset() # a variant may keep the imports its library file already had
    base: str = ""                            # a variant: the prepared library copy that patches are measured against
    cache_key: str = ""                       # the part cache (D-402): same spec, props, direction and prompt = same part
    data: dict = field(default_factory=dict)  # D-403: {"list": [tables], "send": [table], "call": [names]} it may use

    @property
    def folder(self) -> str:
        return self.file.rsplit("/", 1)[0] + "/"

    @property
    def module(self) -> str:
        return "@/" + self.file.removesuffix(".tsx")


# ---------------------------------------------------------------- props fixed by code
def _ident(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z_$][\w$]*", name) else json.dumps(name)


def _field_type(need: dict) -> str:
    if need.get("item_fields"):
        inner = "; ".join(f"{_ident(f['name'])}?: {_field_type(f)}" for f in need["item_fields"]
                          if "=>" not in str(f.get("type", "")))
        return f"{{ {inner} }}[]"
    return _TS_TYPE.get(str(need.get("type")), "string")


def props_interface(name: str, needs: list[dict]) -> str:
    """The props of a custom part, from its needs, in the form the compiler fills them (`Site.props`). Every prop is
    optional: the part gives defaults, so a missing sample never breaks the build. Live data is no prop: the part
    loads it from its tables (D-482)."""
    lines = [f"  {_ident(n['name'])}?: {_field_type(n)}" for n in needs
             if n.get("kind") not in ("code", "live") and n["name"] not in LEFT_OUT]
    return f"export interface {name}Props {{\n" + "\n".join(lines) + "\n}"


# ---------------------------------------------------------------- what to write
def _ui_exports() -> str:
    out = []
    for f in sorted((TEMPLATE / "components" / "ui").glob("*.tsx")):
        names = re.findall(r"^export (?:function|const) (\w+)", f.read_text(encoding="utf-8"), re.M)
        names += [n.strip() for block in re.findall(r"^export \{([^}]*)\}", f.read_text(encoding="utf-8"), re.M)
                  for n in block.split(",") if n.strip()]
        out.append(f"@/components/ui/{f.stem}: {', '.join(n for n in names if not n.endswith('Variants'))}")
    return "\n".join(out)


def _reference(plan: BuildPlan, section: PlannedComponent) -> str:
    """A library section from the same page as a style reference: the part should look like it belongs."""
    near = [c.component_id for c in plan.components
            if c.page == section.page and c.component_id and not c.custom and c.component_id != "hero-banner"]
    for cid in near + ["features-grid"]:
        entry = load_needs().get(cid)
        if entry and (CATALOGUE / entry["file"]).exists():
            return (CATALOGUE / entry["file"]).read_text(encoding="utf-8")[:REFERENCE_LIMIT]
    return ""


def cache_key(*pieces: str) -> str:
    """The part cache key (D-402): spec purpose and behaviour, the props contract, the design direction and the
    writer's prompt (so a prompt change never serves an old part)."""
    import hashlib
    return hashlib.sha256("\x1f".join(pieces).encode("utf-8")).hexdigest()


DATA_MODULE = "@/lib/site-data"
_TYPES = {"number": "number", "money": "number", "duration": "number", "boolean": "boolean"}


def data_brief(plan: BuildPlan, site: Site, section_id: str, spec) -> str:
    """What the writer is told about the part's data (D-403): the exact functions and the fields of each table."""
    entities = {e.name: e for e in plan.data_entities}

    def fields(table: str, visitor_only: bool) -> str:
        e = entities[table]
        hidden = e.not_from_visitor() if visitor_only else set()
        shown = [f for f in e.fields if f.name not in hidden and (visitor_only or not f.personal)]
        return "; ".join(f"{f.name}: {_TYPES.get(f.type, 'string')}"
                         + (" (optional)" if visitor_only and not f.required else "")
                         + (f" one of {', '.join(f.options)}" if f.options else "") for f in shown)
    out = [f'\nIts data: import only what it uses from "{DATA_MODULE}", and name tables with these exact strings:']
    for t in spec.reads:
        out.append(f'- listRows("{t}"): Promise<Row[]>, rows of {entities[t].label or t} with: id: string; {fields(t, False)}. '
                   f"Load them in useEffect, show a loading state, and an empty state when there are none.")
    if spec.sends_to:
        out.append(f'- submitRow("{spec.sends_to}", values): Promise<{{ ok, message, code?, field? }}>; values has: '
                   f"{fields(spec.sends_to, True)}"
                   + ("; consent: true (a required checkbox the visitor ticks, labelled with how their details are used)"
                      if site.forms.get(section_id, {}).get("consent") else "")
                   + ". Show `message` after sending; on ok, a thank-you. Send nothing else.")
    for name in spec.calls:
        call = next(c for c in plan.visitor_calls if c.call_id == name)
        args = ", ".join(i.get("name", "") for i in call.recipe.get("inputs", []))
        out.append(f'- callRecipe("{name}", {{ {args} }}): {call.title}; returns {{ ok, ... }}.')
    out.append("Never build a URL or call fetch yourself; these functions are the only way to the business's data.")
    return "\n".join(out) + "\n"


def cached(part: Part) -> dict[str, str] | None:
    """The part's files from the part cache (D-402), moved into this part's folder, or None. A cached part whose main
    file has another name, or a store that fails, is a miss."""
    if not part.cache_key:
        return None
    try:
        found = active_store().cache_get(part.cache_key)
    except Exception:
        return None
    if not found or part.file[len(part.folder):] not in found:
        return None
    return {part.folder + name: text for name, text in found.items()}


def keep_in_cache(part: Part, files: dict[str, str]) -> None:
    """Keep a part the gate passed (D-402): its files by name inside its folder. Never fails a build."""
    mine = {p[len(part.folder):]: t for p, t in files.items() if p.startswith(part.folder)}
    if part.cache_key and mine:
        try:
            active_store().cache_put(part.cache_key, mine)
        except Exception:
            pass


def parts_to_write(plan: BuildPlan, site: Site) -> list[Part]:
    """Every custom part and showcase section of the plan, with its contract and prompt."""
    d, out = plan.direction, []
    style = (f"density {d.density}, corners {d.corners}, type {d.type_scale}, surfaces {d.surfaces}, "
             f"sections {d.rhythm}, images {d.images}, headings {d.headings}")
    for c in plan.components:
        if c.section_id in site.calls:
            continue                     # a visitor call is drawn by code from its recipe (D-326)
        if c.custom and c.custom_spec_id in site.specs and c.section_id in site.forms \
                and not site.specs[c.custom_spec_id].own_form:
            continue                     # a form on a recipe table is drawn by code (D-248): nothing for a model to write
        if c.custom and c.custom_spec_id in site.specs:
            spec = site.specs[c.custom_spec_id]
            props = props_interface(spec.export_name, needs_of(c, site.specs))
            part = Part(c.section_id, "custom", spec.name, spec.file, spec.export_name, props, site.props(c))
            task = (f"Part: {spec.name}\nWhat it is for: {spec.purpose}\nWhat it must do:\n"
                    + "".join(f"- {b}\n" for b in spec.behaviour)
                    + (f"Layout notes: {spec.ui_notes}\n" if spec.ui_notes else "")
                    + (f"It is a form that sends: {', '.join(spec.sends)}\n" if spec.sends and not spec.sends_to else ""))
            if spec.reads or spec.sends_to or spec.calls:              # its data (D-403)
                part.data = {"list": list(spec.reads), "send": [spec.sends_to] if spec.sends_to else [],
                             "call": list(spec.calls)}
                part.allowed_imports = frozenset({DATA_MODULE})
                task += data_brief(plan, site, c.section_id, spec)
        elif c.showcase and c.component_id in load_needs():
            entry = load_needs()[c.component_id]
            file, export = custom_file(f"showcase-{c.section_id.replace('.', '-')}")
            props = f'import type {{ {entry["props"]} }} from "@/components/{entry["file"].removesuffix(".tsx")}"'
            part = Part(c.section_id, "showcase", f"{_name(c.component_id)} (showcase)", file, export, props,
                        site.props(c))
            task = (f"Write a fresh, more distinctive version of the library section {_name(c.component_id)} for "
                    f"this business. Why: {c.showcase}\nTake the same props: {entry['props']}.\n")
        else:
            continue
        part.cache_key = cache_key(part.kind, task, part.export_name, part.props_code, style, system_prompt())
        part.brief = (f"{task}\nFile to write: {part.file}\nExport: export function {part.export_name}\n"
                      f"Props (use exactly this):\n```ts\n{part.props_code}\n```\n"
                      f"Props the page will pass:\n```json\n{json.dumps(part.sample_props, indent=2)[:3000]}\n```\n"
                      f"Design direction of this site: {style}\n"
                      f"A library section of this site, for style only (do not import it):\n```tsx\n"
                      f"{_reference(plan, c)}\n```")
        out.append(part)
    return out


SYSTEM = """You write one React component for a small-business website: Next.js 16 (App Router), React 19, TypeScript,
Tailwind CSS 4. Rules:
- Write the main file at the path given, with a named export `export function <Export>(props)` (no default export).
  You may add up to 2 helper files (.ts or .tsx) in the same folder, imported with "./name"; only the main file
  exports the component the page uses.
- Use the props given exactly: copy the interface into the file unchanged, or keep the import type line as given.
  Every prop may be missing: give sensible defaults so the part renders with no props.
- Put "use client" on the first line: the part runs only in the visitor's browser.
- Style with Tailwind and the site's theme tokens only: bg-background text-foreground bg-card text-card-foreground
  bg-primary text-primary-foreground bg-secondary text-secondary-foreground bg-muted text-muted-foreground bg-accent
  text-accent-foreground border-border ring-ring; rounded-md, rounded-lg or rounded-xl (the site sets the radius).
  Never raw colours: no gray-500, no blue-600, no hex values.
- Imports allowed: react; next/link; lucide-react icons; @/lib/utils (cn, and safeEmbed(url) as the src of an
  <iframe> that shows a YouTube, Vimeo or Google Maps embed); these interface parts:
{ui}
  Nothing else: no other custom part, no next/image (use <img>), no network calls (no fetch, no /api/ paths,
  no process.env), no external URLs. Never use eval, document.cookie, dangerouslySetInnerHTML, <script>, or
  code that changes window.location (use a link); use window and document only as window.x or document.x.
  Code that breaks these rules is removed from the site.
- A part with no data section below sends and loads nothing. A part that has one uses only the functions it lists,
  from "@/lib/site-data", with the table names written exactly as given.
- Accessible: semantic HTML, a label for every input, alt text on images, buttons with visible text. Anything
  clickable is a <button type="button"> or a checkbox <input> with a <label>, never a <div onClick>: a keyboard
  cannot reach a div.
- Lay it out like the site's other sections: <section className="py-16"><div className="mx-auto max-w-6xl px-6">;
  one h2 heading, never an h1.
- Keep it under about 400 lines in all files together."""


def system_prompt() -> str:
    return SYSTEM.replace("{ui}", "\n".join(f"  {line}" for line in _ui_exports().splitlines()))


# ---------------------------------------------------------------- write and accept
def accept(part: Part, files: dict[str, str]) -> tuple[dict[str, str] | None, str]:
    """The part's files if they keep to the contract, else (None, why)."""
    outside = [p for p in files if not p.startswith(part.folder)]
    if outside:
        return None, f"wrote outside its folder: {', '.join(outside)}"
    if len(files) > MAX_PART_FILES:
        return None, f"wrote {len(files)} files; at most {MAX_PART_FILES} (the main file and 2 helpers)"
    main = files.get(part.file)
    if main is None:
        return None, f"did not write {part.file}"
    if not re.search(rf"export\s+(?:function|const)\s+{part.export_name}\b", main):
        return None, f"does not export {part.export_name}"
    return files, ""           # unsafe code is not refused here: the gate's safety scan gives it one fix round (D-401)


_TS = {"string": "string", "number": "number", "boolean": "boolean", "string[]": "string[]"}


def variant_job(section: PlannedComponent) -> tuple[str, str, str] | None:
    """(the prepared library copy, its file, its export) for a customised section, or None when the section has no
    library component to copy. The prepared copy is what the model sees and what its patches apply to."""
    entry = load_needs().get(section.component_id or "")
    if not (section.customise and entry and (CATALOGUE / entry["file"]).exists()):
        return None
    base = (CATALOGUE / entry["file"]).read_text(encoding="utf-8")
    file, export = custom_file("variant-" + section.section_id.replace(".", "-"))   # one per section, so names never clash
    extra = [(p.name, _TS[p.type]) for p in section.customise.extra_props]
    return patcher.prepare(base, entry["props"].removesuffix("Props"), export, extra), file, export


def variant_shell(section: PlannedComponent, job: tuple[str, str, str]) -> Part:
    """The Part of a customised section, without its files (a patch or the part cache gives those)."""
    prepared, file, export = job
    entry = load_needs()[section.component_id]
    return Part(section.section_id, "variant", f"{_name(section.component_id)} (customised)", file, export,
                "\n".join(patcher._props_lines(prepared)), brief=section.customise.change, max_rounds=2,
                allowed_imports=patcher.imports_of((CATALOGUE / entry["file"]).read_text(encoding="utf-8")), base=prepared)


def variant_part(section: PlannedComponent, reply: str) -> tuple[Part | None, dict[str, str] | None, str]:
    """A customised section (D-284): the library file copied for this site, the agent's patch `reply` applied and
    checked. (the Part, its files, "") or (None, None, why). No model call here: the reply comes from the caller."""
    job = variant_job(section)
    if job is None:
        return None, None, "a customised section needs a library component"
    prepared, file, export = job
    result = patcher.patch(prepared, reply, export)
    if result.text is None:
        return None, None, result.why
    part = variant_shell(section, job)
    files, _, issues = postprocess({file: result.text}, part.folder, part.allowed_imports)
    if issues:
        return None, None, "; ".join(m for ms in issues.values() for m in ms)[:300]
    return part, files, ""


def write_parts(parts: list[Part], budget_usd: float) -> list[tuple[Part, dict[str, str] | None, str, CallUsage]]:
    """All parts at once (at most 3 calls running). Each result: the accepted files, or None and the reason."""
    system = system_prompt()
    results = call_files_parallel([(TASK, system, p.brief) for p in parts], budget_usd)
    out = []
    for part, (files, usage) in zip(parts, results):
        if isinstance(files, Exception):
            out.append((part, None, f"{type(files).__name__}: {files}"[:300], usage))
            continue
        accepted, why = accept(part, files)
        out.append((part, accepted, why, usage))
    return out
