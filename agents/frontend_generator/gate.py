# D:\FYP\FORGE-1\agents\frontend_generator\gate.py
"""
The build gate with fix rounds (D-230). Every site is type-checked and production-built before it is called ready.
When the model-written parts break the build:
1. code first: a TypeScript "Did you mean 'x'?" error is fixed by code at its line, no model call;
2. then up to MAX_ROUNDS model fix rounds per part: only that part's errors from the first failing layer go back,
   with its file and props; a fix that does not reduce its error count is thrown away (the D-214 rule);
3. then a fallback: a part that still fails is dropped and the page shows its fallback section, so the rest of the
   site still builds.
A failure in a code-made file that no part caused is a FORGE bug: the gate stops with a clear message.
Before all of this, the safety scan (code_scan.py, D-401) is a hard gate: a part with unsafe code gets one fix round,
and if the fix is still unsafe the part is dropped to its fallback. Every later fix is scanned too; an unsafe fix is
thrown away. Code-check issues (colours, keyboard) stay quality hints: they get fix rounds but never drop a part.
"""
import inspect
import re
from dataclasses import dataclass, field
from typing import Callable

from agents import build_worker
from agents.frontend_generator import code_scan, patcher, variant_writer
from agents.frontend_generator.custom_writer import Part, accept, system_prompt
from agents.frontend_generator.postprocess import postprocess
from agents.gateway import BudgetExceededError, CallUsage, call_files, call_text, usage_of

TASK = "frontend_fix"
MAX_ROUNDS = 4                                    # D-230 (raised from 2 by the team, 2026-11-14)
MAX_CHECK_ROUNDS = 2                              # code-check issues (colours, keyboard): they never stop a build (D-241)
_DID_YOU_MEAN = re.compile(r"'([\w$]+)'.*Did you mean '([\w$]+)'\?")


@dataclass
class GateResult:
    ok: bool
    files: dict[str, str]                          # the whole site as it last built (or failed)
    written: dict[str, Part]                       # parts still in the site, by section id
    fallbacks: list[tuple[str, str]] = field(default_factory=list)   # (part name, why)
    rounds: int = 0                                # model fix rounds used (build errors and code checks)
    check_rounds: int = 0                          # of which for code-check issues
    safety_rounds: int = 0                         # of which for the safety scan (D-401)
    tiers: dict[str, str] = field(default_factory=dict)   # part name -> "cheap" (passed as first written) or "strong"
    # (needed a fix round, which runs on the strong model, D-402)
    code_fixes: int = 0
    builds: int = 0
    usage: list[CallUsage] = field(default_factory=list)
    message: str = ""


def _first_failure(result: build_worker.BuildResult) -> build_worker.Step | None:
    return next((s for s in result.steps if not s.ok), None)


def _owner(issue: build_worker.Issue, parts: dict[str, Part], files: dict[str, str]) -> str | None:
    """The section id of the part an error belongs to: in its folder, or on a page line that uses it."""
    for sid, part in parts.items():
        if issue.file.startswith(part.folder):
            return sid
    line = (files.get(issue.file, "").splitlines() or [""])[max(issue.line - 1, 0):issue.line + 3]
    for sid, part in parts.items():
        if part.export_name in issue.message or any(f"<{part.export_name}" in ln for ln in line):
            return sid
    return None


def _code_fix(files: dict[str, str], issues: list[build_worker.Issue]) -> int:
    """Apply every "Did you mean" the compiler offers, in place; returns how many."""
    done = 0
    for issue in issues:
        m = _DID_YOU_MEAN.search(issue.message)
        if not m or issue.file not in files:
            continue
        lines = files[issue.file].splitlines(keepends=True)
        if 0 < issue.line <= len(lines):
            new = re.sub(rf"(?<![\w$]){re.escape(m.group(1))}(?![\w$])", m.group(2), lines[issue.line - 1], count=1)
            if new != lines[issue.line - 1]:
                lines[issue.line - 1] = new
                files[issue.file] = "".join(lines)
                done += 1
    return done


FIX_FORMAT = """

FIX ROUNDS: when you are asked to fix errors, answer with PATCH BLOCKS ONLY, never whole files, no other text and no
Markdown fences. Start the blocks of each file with a line `FILE: <path>` (a path you were shown). Two kinds of block:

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

SEARCH and the anchor are copied character for character and must appear exactly once in that file; never use a
lone `}`, `)` or `</div>` as the anchor. Blocks must not overlap. Change only what the errors need."""
_FILE_LINE = re.compile(r"^FILE:\s*(\S+)\s*$", re.M)


def fix_system_prompt() -> str:
    return system_prompt() + FIX_FORMAT


def _fix_prompt(part: Part, files: dict[str, str], layer: str, issues: list[build_worker.Issue]) -> str:
    """Only this part's errors, and only the files they are in (D-402): the answer is patch blocks, not whole files."""
    errors = "\n".join(f"- {i.file}:{i.line} {i.code} {i.message}".rstrip() for i in issues[:20])
    named = [p for p in files if p.startswith(part.folder) and any(i.file == p for i in issues)] or [part.file]
    others = [p for p in files if p.startswith(part.folder) and p not in named]
    shown = "\n".join(f"FILE: {p}\n```tsx\n{files[p]}\n```" for p in named if p in files)
    return (f"The part '{part.name}' failed the {layer}. Errors:\n{errors}\n\nFix only these errors with patch blocks. "
            f"Keep `export function {part.export_name}` and its props.\n\n{shown}"
            + (f"\n\nIts other files (unchanged, not shown): {', '.join(others)}" if others else ""))


def apply_fix(part: Part, files: dict[str, str], reply: str) -> tuple[dict[str, str] | None, str]:
    """The part's files with the reply's patch blocks applied (all or nothing), or (None, why)."""
    if reply.strip().upper().startswith("CANNOT"):
        return None, reply.strip()[:200]
    marks = list(_FILE_LINE.finditer(reply))
    chunks = ([(m.group(1), reply[m.end():marks[n + 1].start() if n + 1 < len(marks) else len(reply)])
               for n, m in enumerate(marks)] if marks else [(part.file, reply)])
    out = dict(files)
    for path, blocks in chunks:
        if path not in out:
            return None, f"the fix names {path}, which is not a file of this part"
        done = patcher.apply_blocks(out[path], blocks)
        if done.text is None:
            return None, f"{path}: {done.why}"
        out[path] = done.text
    return out, ""


def run_gate(compile_site: Callable[[dict[str, Part]], dict[str, str]], parts: dict[str, Part],
             part_files: dict[str, dict[str, str]], budget_usd: float, progress: Callable[[str], None],
             build: Callable = build_worker.build, build_id: str = "gate", cache: str | None = None) -> GateResult:
    """Build until the site passes, fixing or dropping model-written parts on the way.
    `compile_site(written)` = the code-made files for the parts still in; `part_files` = each part's files.
    D-404: a site with no model-written code left gets the type check only (the template and the library are known
    to build, and the compiler's output is checked by the type checker); `cache` lets builds of one site reuse the
    type checker's and Next's caches."""
    accepts = inspect.signature(build).parameters

    def check(files: dict[str, str], **extra):
        if cache and "cache" in accepts:
            extra["cache"] = cache
        if not written and "typecheck_only" in accepts:
            extra["typecheck_only"] = True
        return build(files, build_id=build_id, **extra)
    written, files_of = dict(parts), {sid: dict(f) for sid, f in part_files.items()}
    rounds_of = {sid: 0 for sid in parts}
    fixed_by_model: set[str] = set()               # parts whose kept files came from a fix round (the strong tier)
    res = GateResult(False, {}, written)

    def site() -> dict[str, str]:
        out = compile_site(written)
        for sid in written:
            out.update(files_of[sid])
        return out

    def drop(sid: str, why: str) -> None:
        res.fallbacks.append((written[sid].name, why))
        progress(f"Replaced {written[sid].name} with {'the standard part' if written[sid].kind != 'custom' else 'a plain section'} ({why})")
        written.pop(sid)

    def ask_fix(sid: str, layer: str, issues: list[build_worker.Issue]) -> dict[str, str] | None:
        """One model fix of one part: the cleaned files, or None (no usable reply; over budget drops the part)."""
        part = written[sid]
        if part.kind == "variant":
            return ask_patch_fix(sid, layer, issues)
        mine = [i for i in issues if not i.file or i.file.startswith(part.folder)] or issues   # only its own errors
        try:
            reply, usage = call_text(TASK, fix_system_prompt(), _fix_prompt(part, files_of[sid], layer, mine),
                                     budget_usd - sum(u.cost_usd for u in res.usage))
        except BudgetExceededError:
            drop(sid, "the spending limit was reached")
            return None
        except Exception as error:                     # a broken reply counts as a round that did not help
            res.usage.append(usage_of(error))          # still billed (D-273)
            progress(f"The fix for {part.name} could not be used ({type(error).__name__})")
            return None
        res.usage.append(usage)
        patched, why = apply_fix(part, files_of[sid], reply)
        if patched is None:
            progress(f"The fix for {part.name} could not be applied ({why[:100]}); kept the previous version")
            return None
        accepted, why = accept(part, patched)
        if not accepted:
            progress(f"The fix for {part.name} broke its contract ({why}); kept the previous version")
            return None
        return safe(sid, postprocess(accepted, part.folder, part.allowed_imports)[0])

    def ask_patch_fix(sid: str, layer: str, issues: list[build_worker.Issue]) -> dict[str, str] | None:
        """A fix round of a customised component (D-285): patch blocks against the current copy, not a whole file."""
        part, current = written[sid], files_of[sid][written[sid].file]
        try:
            reply, usage = call_text(variant_writer.TASK_FIX, variant_writer.system_prompt(),
                                     variant_writer.fix_prompt(part, current, layer, issues),
                                     budget_usd - sum(u.cost_usd for u in res.usage))
        except BudgetExceededError:
            drop(sid, "the spending limit was reached")
            return None
        except Exception as error:
            res.usage.append(usage_of(error))
            progress(f"The fix for {part.name} could not be used ({type(error).__name__})")
            return None
        res.usage.append(usage)
        done = patcher.apply_blocks(current, reply)
        checked = patcher.check(part.base, done.text, part.export_name) if done.text is not None else done
        if checked.text is None:
            progress(f"The fix for {part.name} was refused ({checked.why[:100]}); kept the previous version")
            return None
        return safe(sid, postprocess({part.file: checked.text}, part.folder, part.allowed_imports)[0])

    def unsafe(sid: str, files: dict[str, str]) -> dict[str, list[code_scan.Violation]]:
        return code_scan.scan_files(files, written[sid].folder, written[sid].allowed_imports, written[sid].data)

    def safe(sid: str, files: dict[str, str]) -> dict[str, str] | None:
        """A model fix is used only when the safety scan finds nothing in it (D-401)."""
        try:
            found = unsafe(sid, files)
        except code_scan.ScanUnavailable as error:
            progress(f"The fix for {written[sid].name} could not be checked ({error}); kept the previous version")
            return None
        if found:
            progress(f"The fix for {written[sid].name} has {code_scan.describe(found)}; kept the previous version")
            return None
        return files

    def _bisect(typecheck: bool) -> str | None:
        """The one part whose removal makes the failing layer pass, tried one at a time (the type checker alone when
        the type check failed); None when no single part explains it. Only for errors that name no file."""
        if len(written) < 2:
            return next(iter(written), None)
        quick = typecheck and "typecheck_only" in inspect.signature(build).parameters
        for sid in list(written):
            keep = {k: p for k, p in written.items() if k != sid}
            trial = compile_site(keep)
            for k in keep:
                trial.update(files_of[k])
            trial_result = build(trial, build_id=build_id, **({"typecheck_only": True} if quick else {}))
            res.builds += 1
            failing = _first_failure(trial_result)
            if failing is None or (typecheck and failing.name != "typecheck"):
                progress(f"The unnamed error comes from {written[sid].name}")
                return sid
        return None

    def check_issues(sid: str, files: dict[str, str]) -> list[build_worker.Issue]:
        found = postprocess(files, written[sid].folder, written[sid].allowed_imports)[2]
        return [build_worker.Issue(path, int((re.match(r"line (\d+)", m) or [0, 1])[1]), 1, m, "CHECK")
                for path, messages in found.items() for m in messages]

    for sid in list(written):                          # S. the safety scan: one fix round, then the fallback (D-401)
        try:
            found = unsafe(sid, files_of[sid])
        except code_scan.ScanUnavailable as error:
            progress(str(error))
            drop(sid, "its code could not be checked for safety")
            continue
        if not found:
            continue
        issues = [build_worker.Issue(path, v.line, 1, v.rule, "SAFETY") for path, vs in found.items() for v in vs]
        res.rounds += 1
        res.safety_rounds += 1
        progress(f"Safety fix round for {written[sid].name}: {code_scan.describe(found)}")
        fixed = ask_fix(sid, "safety scan", issues)    # scanned inside: None when still unsafe or unusable
        if sid not in written:                         # dropped for the budget
            continue
        if fixed is None:
            drop(sid, f"{code_scan.describe(found)} that a fix did not remove")
        else:
            files_of[sid] = fixed
            fixed_by_model.add(sid)

    for _ in range(MAX_CHECK_ROUNDS):                  # 0. code checks the build cannot see (keyboard, colours)
        failing = {sid: check_issues(sid, files_of[sid]) for sid in list(written)}
        failing = {sid: issues for sid, issues in failing.items() if issues}
        if not failing:
            break
        for sid, issues in failing.items():
            res.rounds += 1
            res.check_rounds += 1
            progress(f"Fix round for {written[sid].name}: {len(issues)} code-check issue"
                     f"{'s' if len(issues) > 1 else ''} ({issues[0].message[:80]})")
            fixed = ask_fix(sid, "code checks", issues)
            if fixed is not None and len(check_issues(sid, fixed)) < len(issues):
                files_of[sid] = fixed
                fixed_by_model.add(sid)
            elif sid in written:
                progress(f"The fix for {written[sid].name} did not help; kept the previous version")

    tried_code_fix, code_passes, cached = False, 0, None
    while True:
        res.files = site()
        if cached and cached[0] == res.files:          # the last round's check already built exactly this site
            result = cached[1]
        else:
            result = check(res.files)
            res.builds += 1
        cached = None
        failed = _first_failure(result)
        if failed is None:
            res.ok = True
            res.tiers = {p.name: "cheap" if rounds_of.get(sid, 0) == 0 and sid not in fixed_by_model else "strong"
                         for sid, p in written.items() if p.kind != "variant"}
            return res
        layer = "type check" if failed.name == "typecheck" else "production build"
        by_part: dict[str, list[build_worker.Issue]] = {}
        orphans = []
        for issue in failed.issues:
            sid = _owner(issue, written, res.files)
            (by_part.setdefault(sid, []) if sid else orphans).append(issue)
        if not by_part:
            if written:                                # unattributed, with model code in: find the part (D-402)
                culprit = _bisect(failed.name == "typecheck")
                for sid in ([culprit] if culprit else list(written)):
                    drop(sid, f"the {layer} failed without naming a file"
                         + ("; it passes without this part" if culprit else ""))
                continue
            first = failed.issues[0] if failed.issues else None
            res.message = (f"The {layer} failed in FORGE's own code"
                           + (f": {first.file}:{first.line} {first.message}" if first else f": {failed.output[-300:]}"))
            return res
        if not tried_code_fix and code_passes < MAX_ROUNDS:   # 1. code first (bounded, so it can never cycle)
            tried_code_fix = True
            fixed = sum(_code_fix(files_of[sid], issues) for sid, issues in by_part.items())
            if fixed:
                code_passes += 1
                res.code_fixes += fixed
                progress(f"Fixed {fixed} error{'s' if fixed > 1 else ''} by code (no model call)")
                continue
        tried_code_fix = False
        candidates: dict[str, dict[str, str]] = {}
        for sid, issues in by_part.items():            # 2. one model fix round for every failing part
            part = written[sid]
            if rounds_of[sid] >= part.max_rounds:
                drop(sid, f"still failing after {part.max_rounds} fix rounds")
                continue
            rounds_of[sid] += 1
            res.rounds += 1
            progress(f"Fix round {rounds_of[sid]} for {part.name}: {len(issues)} error{'s' if len(issues) > 1 else ''}"
                     f" in the {layer}")
            fixed = ask_fix(sid, layer, issues)
            if fixed is not None:
                candidates[sid] = fixed
        if not candidates:
            continue
        trial_of = {**files_of, **candidates}          # all fixes checked by one build
        trial = compile_site(written)
        for sid in written:
            trial.update(trial_of[sid])
        check_result = check(trial)
        res.builds += 1
        after_fail = _first_failure(check_result)
        for sid in candidates:
            after = 0 if after_fail is None else sum(1 for i in after_fail.issues if _owner(i, written, trial) == sid)
            before = len(by_part[sid])
            if after_fail is None or after < before or (failed.name == "typecheck" and after_fail.name == "build"):
                files_of[sid] = candidates[sid]
                fixed_by_model.add(sid)
            else:
                progress(f"The fix for {written[sid].name} did not help; kept the previous version")
        cached = (site(), check_result)
