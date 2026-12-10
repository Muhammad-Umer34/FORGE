"""
The hard safety scan of model-written code (D-401, Plan A Phase 1). Every custom part, showcase section and customised
library part goes through `scan_model_code` / `scan_files` before it may enter a site or the live preview, and again
after every model fix. A violation is not advice: the part gets one fix round, and if the violation is still there the
part is dropped and its fallback section shows instead (agents/frontend_generator/gate.py).

The scan walks TypeScript's own syntax tree (scan_code.mjs, run with the template's `typescript` package), so text in
comments, strings and JSX never matches, and `process["env"]` is caught as well as `process.env`. Blocking rules:
- imports only from the allow-list (react, next/link, next/image, lucide-react, @/lib/utils, @/components/ui/*,
  the part's own folder), plus what a customised library file already imported; no require(), no dynamic import();
- never named: process, globalThis, eval, Function, fetch, XMLHttpRequest, WebSocket, EventSource, Worker;
  never reached as a member: .cookie, .constructor, .__proto__, .sendBeacon, window["fetch"] and the like;
- window, document, self, navigator only as `window.<name>` or `typeof window` (no aliasing, no computed names);
- no `location = ...`, `location.href = ...`, `location.assign/replace(...)`; no setTimeout("code");
- JSX: no dangerouslySetInnerHTML, no <script>, <object>, <embed>, <base>, <meta>, <link>, no form action, no
  javascript: links, and an <iframe> only with a fixed embed URL from EMBED_PREFIXES or `safeEmbed(url)`.
Model code also never runs in Node: the compiler loads every model part in the visitor's browser only (D-401).
"""
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from agents.build_worker import TEMPLATE

SCRIPT = Path(__file__).with_name("scan_code.mjs")
UI_PARTS = sorted(p.stem for p in (TEMPLATE / "components" / "ui").glob("*.tsx"))
ALLOWED_IMPORTS = frozenset({"react", "next/link", "next/image", "lucide-react", "@/lib/utils",
                             *(f"@/components/ui/{p}" for p in UI_PARTS)})
# Embeds a part may show in an <iframe> (also in site_template/lib/utils.ts `safeEmbed`); EMBED_PREFIXES in .env
# (comma-separated) replaces the list.
DEFAULT_EMBEDS = ("https://www.youtube.com/embed/", "https://www.youtube-nocookie.com/embed/",
                  "https://player.vimeo.com/video/", "https://www.google.com/maps/embed")


def embed_prefixes() -> tuple[str, ...]:
    raw = os.getenv("EMBED_PREFIXES", "")
    return tuple(p.strip() for p in raw.split(",") if p.strip()) or DEFAULT_EMBEDS


@dataclass(frozen=True)
class Violation:
    rule: str          # plain words, also sent to the fix round
    line: int
    text: str          # the code that broke it, cut to 80 characters

    def __str__(self) -> str:
        return f"line {self.line}: {self.rule} ({self.text})"


class ScanUnavailable(RuntimeError):
    """Node or the template's typescript package is missing: model code cannot be checked, so it is not used."""


def scan_files(files: dict[str, str], folder: str = "", extra_imports: frozenset = frozenset(),
               data: dict | None = None) -> dict[str, list[Violation]]:
    """Violations per file (only files that have some). `folder` is the part's own folder (components/custom/x/):
    imports from it by its `@/` path are allowed. `extra_imports`: modules a customised library file already used."""
    code = {p: c for p, c in files.items() if p.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs"))}
    if not code:
        return {}
    node = shutil.which("node")
    modules = TEMPLATE / "node_modules"
    if not node or not (modules / "typescript").exists():
        raise ScanUnavailable("the code scan needs Node and site_template/node_modules (run npm install there)")
    payload = {"files": code, "allowed": sorted(ALLOWED_IMPORTS | set(extra_imports)),
               "allowedPrefixes": ["@/" + folder] if folder else [], "embeds": list(embed_prefixes()),
               "data": {k: list((data or {}).get(k, [])) for k in ("list", "send", "call")}}   # D-403
    done = subprocess.run([node, str(SCRIPT), str(modules)], input=json.dumps(payload), capture_output=True,
                          text=True, encoding="utf-8", timeout=60)
    if done.returncode != 0:
        raise ScanUnavailable(f"the code scan failed: {done.stderr.strip()[-300:]}")
    found = json.loads(done.stdout)
    return {p: [Violation(v["rule"], v["line"], v["text"]) for v in vs] for p, vs in found.items() if vs}


def scan_model_code(source: str, path: str = "part.tsx", folder: str = "",
                    extra_imports: frozenset = frozenset(), data: dict | None = None) -> list[Violation]:
    """The violations in one file of model-written code (empty = allowed)."""
    return scan_files({path: source}, folder, extra_imports, data).get(path, [])


def describe(found: dict[str, list[Violation]]) -> str:
    """One line for the owner's outcome and the log."""
    first = next(iter(found.values()))[0]
    total = sum(len(v) for v in found.values())
    return f"unsafe code ({first.rule}" + (f", and {total - 1} more" if total > 1 else "") + ")"


def ensure_use_client(files: dict[str, str]) -> dict[str, str]:
    """Every model-written file runs only in the visitor's browser (D-401): it starts with "use client"."""
    out = {}
    for path, text in files.items():
        if path.endswith((".tsx", ".ts")) and not text.lstrip().startswith(('"use client"', "'use client'")):
            text = '"use client"\n\n' + text
        out[path] = text
    return out
