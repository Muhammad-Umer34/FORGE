"""
The patch applier for customised components (customisation plan, section 3.3): code, no model.

A customised section is a per-site copy of a library component. An agent (Day 2) answers with blocks, never a whole file:

    <<<<<<< SEARCH            find this exact text, replace it with the text below the line
    old text
    =======
    new text
    >>>>>>> REPLACE

    <<<<<<< INSERT_AFTER      keep this line, put the new lines after it
    anchor line
    =======
    new lines
    >>>>>>> END

Code applies them all or none, then guards the result: exact match exactly once, no trivial anchors, no overlapping
blocks, a size limit, a scan of the added lines only, and the library's props and export kept. A wrong answer is a
refusal with a reason, never a half-applied file.
"""
import difflib
import re
from dataclasses import dataclass, field

MAX_CHANGED_SHARE = 0.4        # lines added + removed, over the base's lines
MAX_ADDED_LINES = 150

_BLOCK = re.compile(r"<<<<<<< (SEARCH|INSERT_AFTER)\n(.*?)\n=======\n(.*?)\n?>>>>>>> (?:REPLACE|END)[ \t]*(?:\n|$)", re.S)
_TRIVIAL = re.compile(r"^(?:</\w+>|/>|[})\]]+[;,]?|[{(\[]+)$")      # a lone closer or opener is not an anchor
# What may not appear in lines a model adds. Library files hold https:// links, so only added lines are scanned.
_FORBIDDEN = [(re.compile(p), why) for p, why in [
    (r"dangerouslySetInnerHTML", "raw HTML injection"), (r"\beval\s*\(", "eval"), (r"new\s+Function\b", "new Function"),
    (r"(?<![\w$.])import\s*\(", "dynamic import"), (r"\brequire\s*\(", "require"), (r"<script\b", "a script tag"),
    (r"<iframe\b", "an iframe"), (r"""(?:src|href)\s*=\s*\{?\s*["'`]\s*https?://(?!wa\.me/)""", "an external URL in src or href"),
    (r"window\.location\s*=", "a redirect"), (r"document\.cookie", "cookies"),
    (r"\b(?:localStorage|sessionStorage)\b", "browser storage"), (r"\bpostMessage\b", "postMessage")]]
_IMPORT_FROM = re.compile(r'^import\s[\s\S]*?\sfrom\s+["\']([^"\']+)["\']', re.M)


@dataclass
class Result:
    text: str | None = None
    why: str = ""                                   # set when text is None
    added: list[str] = field(default_factory=list)


def lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse(reply: str) -> list[tuple[str, str, str]]:
    """[(kind, search, replace)] from a reply; empty when it holds no block (a whole file is not a patch)."""
    return [(k, lf(s), lf(r)) for k, s, r in _BLOCK.findall(lf(reply))]


def _anchor_problem(search: str) -> str:
    lines = [ln for ln in search.split("\n") if ln.strip()]
    if not lines:
        return "an empty SEARCH"
    if len(lines) == 1 and _TRIVIAL.match(lines[0].strip()):
        return f"the anchor '{lines[0].strip()}' is not a real anchor; add a neighbouring line"
    return ""


def apply_blocks(base: str, reply: str) -> Result:
    """All blocks in order on the LF text, or nothing."""
    text, blocks, fresh = lf(base), parse(reply), []           # fresh: (start, end) of text an earlier block wrote
    if not blocks:
        return Result(why="no SEARCH/REPLACE blocks in the reply (a whole file is not accepted)")
    for n, (kind, search, new) in enumerate(blocks, 1):
        if bad := _anchor_problem(search):
            return Result(why=f"block {n}: {bad}")
        hits = [m.start() for m in re.finditer(re.escape(search), text)]
        if len(hits) != 1:
            return Result(why=f"block {n}: the SEARCH text {'was not found' if not hits else 'appears more than once'}"
                              " (copy it exactly, and add a neighbouring line if it is not unique)")
        start = hits[0]
        end = start + len(search)
        if any(start < b and a < end for a, b in fresh):
            return Result(why=f"block {n}: overlaps a block above it")
        replacement = search + "\n" + new if kind == "INSERT_AFTER" else new
        text = text[:start] + replacement + text[end:]
        shift = len(replacement) - len(search)
        fresh = [(a + shift, b + shift) if a >= end else (a, b) for a, b in fresh] + [(start, start + len(replacement))]
    return Result(text=text)


def changed_lines(base: str, new: str) -> tuple[list[str], int]:
    """(lines added, lines removed) between two texts."""
    added, removed = [], 0
    for line in difflib.ndiff(base.split("\n"), new.split("\n")):
        if line.startswith("+ "):
            added.append(line[2:])
        elif line.startswith("- "):
            removed += 1
    return added, removed


def _props_lines(base: str) -> list[str]:
    m = re.search(r"export interface \w+Props \{\n(.*?)\n\}", base, re.S)
    return [ln.strip() for ln in (m.group(1).split("\n") if m else []) if ln.strip()]


def imports_of(text: str) -> frozenset[str]:
    return frozenset(_IMPORT_FROM.findall(text))


def patch(base: str, reply: str, export: str) -> Result:
    """The patched text, or the reason it was refused. `base` is the prepared copy (see prepare)."""
    done = apply_blocks(base, reply)
    return done if done.text is None else check(base, done.text, export)


def check(base: str, new: str, export: str) -> Result:
    """The guards on a patched text, against the prepared base (also used for a fix round, which patches the
    current copy but must stay close to the base)."""
    base = lf(base)
    added, removed = changed_lines(base, new)
    size = len(base.split("\n")) or 1
    if (len(added) + removed) / size > MAX_CHANGED_SHARE or len(added) > MAX_ADDED_LINES:
        return Result(why=f"too_big: {len(added)} lines added and {removed} removed in a {size}-line file; "
                          "this is not a slight change, use a custom part")
    for line in added:
        for rx, why in _FORBIDDEN:
            if rx.search(line):
                return Result(why=f"the added code uses {why}: '{line.strip()[:80]}'")
    if len(re.findall(rf"export function {re.escape(export)}\b", new)) != 1:
        return Result(why=f"the export '{export}' must stay, exactly once")
    kept = set(ln.strip() for ln in new.split("\n"))
    if lost := [ln for ln in _props_lines(base) if ln not in kept]:
        return Result(why=f"the library's props must stay; missing: {lost[0]}")
    return Result(text=new, added=added)


def prepare(base: str, library_export: str, new_export: str, extra_props: list[tuple[str, str]]) -> str:
    """The copy the model sees: LF text, the export renamed, the extra props (all optional) inside the props interface.
    Code does this before the model starts, so the model's anchors match what is in the file."""
    text = lf(base)
    text, n = re.subn(rf"export function {re.escape(library_export)}\b", f"export function {new_export}", text)
    if n != 1:
        raise ValueError(f"expected one 'export function {library_export}', found {n}")
    if extra_props:
        text, n = re.subn(rf"(export interface {re.escape(library_export)}Props \{{\n)",
                          lambda m: m.group(1) + "".join(f"  {name}?: {ts}\n" for name, ts in extra_props), text, count=1)
        if n != 1:
            raise ValueError(f"no 'export interface {library_export}Props' to add the extra props to")
    return text
