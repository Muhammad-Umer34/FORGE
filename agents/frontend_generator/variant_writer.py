"""
The model step of a customised component (D-285): the agent gets the prepared library copy and the requested change and
answers with patch blocks only. Code applies them with `patcher` and checks them; a refused patch is told why and may
try again (at most MAX_TRIES calls); a section whose patch never works keeps the untouched library component.

Cost: one call per try on the `frontend_variant` task (Sonnet 5.5 for now); a section costs about $0.04 when the first
patch works. Gate fix rounds (build or type errors) use `fix_prompt` and the `frontend_fix` task.
"""
import json
from typing import Callable

from agents.build_worker import Issue
from agents.frontend_generator import patcher
from agents.frontend_generator.custom_writer import (Part, _ui_exports, cache_key, cached, variant_job, variant_part,
                                                     variant_shell)
from agents.gateway import BudgetExceededError, CallUsage, call_text, usage_of
from agents.state import BuildPlan, PlannedComponent

TASK = "frontend_variant"
TASK_FIX = "frontend_fix"        # gate fix rounds of a variant use the fix task
MAX_TRIES = 3                      # the first answer and two corrections after a refused patch (D-285)
CANNOT = "CANNOT:"

SYSTEM = """You change one existing React component for a small-business website (Next.js 16 App Router, React 19,
TypeScript, Tailwind CSS 4). You receive its source file, the change to make, and the props it must keep. You answer
with PATCH BLOCKS ONLY, never the whole file, no other text, no Markdown fences.

Two kinds of block:

<<<<<<< SEARCH
exact text copied from the file (one or more whole lines)
=======
the text that replaces it
>>>>>>> REPLACE

<<<<<<< INSERT_AFTER
exact text copied from the file (the anchor stays as it is)
=======
the new lines, put right after the anchor
>>>>>>> END

Rules for the blocks:
- SEARCH and the anchor are copied character for character, with the same spaces, and each must appear exactly once
  in the file. If a line is not unique, add the next line to it. Never use a lone `}`, `)` or `</div>` as the anchor.
- Blocks are applied in order and must not overlap. Keep the patch small: change only what the request needs.
- Do not remove imports or change anything unrelated to the request (no tidying, no icon swaps, no renames).
- Keep `export function <name>` and every prop of the props interface as they are. New props (already added to the
  interface, optional) are read with a default value, so the component works when they are missing.
- Add what you need to the imports with a block on the import line. Allowed imports: react; next/link; lucide-react
  icons; @/lib/utils (cn); these interface parts: {ui}  and any import the file already has. No network calls
  (no fetch, no /api/), no eval, no dangerouslySetInnerHTML, no script or iframe tags, no cookies or browser storage, no
  external URLs except https://wa.me/ links.
- Style with the site's theme tokens only (bg-background text-foreground bg-card bg-primary text-primary-foreground
  bg-muted text-muted-foreground border-border and so on). Never raw colours: no gray-500, no blue-600, no hex values.
- Accessible: anything clickable is a <button type="button"> or an <a> with text, every input has a label.
- If a hook (useState, useEffect) is needed and the file has no "use client" line at the top, add it with a block.
If the change cannot be made with a small patch to this file, answer with one line: CANNOT: and the reason."""


def system_prompt() -> str:
    return SYSTEM.replace("{ui}", "; ".join(_ui_exports().splitlines()))


def brief(section: PlannedComponent, prepared: str, export: str, style: str, sample: dict) -> str:
    c = section.customise
    extra = "".join(f"- {p.name} ({p.type}), sample value {json.dumps(p.sample)}\n" for p in c.extra_props)
    return (f"Change to make: {c.change}\n"
            + (f"New optional props (already in the props interface):\n{extra}" if extra else "")
            + f"Export to keep: {export}\nDesign direction of this site: {style}\n"
              f"Props the page will pass (sample):\n```json\n{json.dumps(sample, indent=2)[:2000]}\n```\n"
              f"The file:\n```tsx\n{prepared}\n```")


def fix_prompt(part: Part, current: str, layer: str, issues: list[Issue]) -> str:
    """A gate fix round for a variant: the errors and the current copy; the answer is patch blocks, not a file."""
    errors = "\n".join(f"- {i.file}:{i.line} {i.code} {i.message}".rstrip() for i in issues[:20])
    return (f"The customised component below failed the {layer}. Errors:\n{errors}\n\nFix only these errors with patch "
            f"blocks against the current file. Keep `export function {part.export_name}` and its props. The change it "
            f"must still make: {part.brief}\n\nCurrent file:\n```tsx\n{current}\n```")


def _style(plan: BuildPlan) -> str:
    d = plan.direction
    return (f"density {d.density}, corners {d.corners}, type {d.type_scale}, surfaces {d.surfaces}, "
            f"sections {d.rhythm}, images {d.images}, headings {d.headings}")


def write_variant(section: PlannedComponent, plan: BuildPlan, sample: dict, budget_usd: float,
                  say: Callable[[str], None] = lambda _: None, call=call_text
                  ) -> tuple[Part | None, dict[str, str] | None, str, list[CallUsage]]:
    """(Part, files, "", usages) for a patch that was applied and passed the code checks, or (None, None, why, usages)
    so the caller keeps the library component. `call` is the model call (a fake one in tests)."""
    job = variant_job(section)
    if job is None:
        return None, None, "a customised section needs a library component", []
    prepared, _, export = job
    key = cache_key("variant", section.customise.model_dump_json(), prepared, export, _style(plan),
                    json.dumps(sample, sort_keys=True), system_prompt())
    shell = variant_shell(section, job)
    shell.cache_key = key
    if (files := cached(shell)) is not None:            # D-402: the same change was made and built before
        say(f"Took {shell.name} from the part cache, no model call")
        return shell, files, "", []
    user, usages, why = brief(section, prepared, export, _style(plan), sample), [], ""
    for attempt in range(1, MAX_TRIES + 1):
        ask = user if not why else f"{user}\n\nYour last patch was refused: {why}\nThe file is unchanged. Send a corrected patch."
        try:
            reply, usage = call(TASK, system_prompt(), ask, budget_usd - sum(u.cost_usd for u in usages))
        except BudgetExceededError:
            return None, None, "the spending limit was reached", usages
        except Exception as error:                       # a failed call is still billed (D-273); the library part stays
            usages.append(usage_of(error))
            return None, None, f"the model call failed ({type(error).__name__})", usages
        usages.append(usage)
        if reply.strip().startswith(CANNOT):
            return None, None, reply.strip()[:200], usages
        part, files, why = variant_part(section, reply)
        if part:
            part.cache_key = key
            return part, files, "", usages
        say(f"The patch for {section.section_id} was refused (try {attempt} of {MAX_TRIES}): {why[:120]}")
    return None, None, why, usages
