# D:\FYP\FORGE-1\agents\build_worker.py
"""
The build worker (Phase 3 Group 1, D-231): builds a generated site on FORGE's own server and reports exactly what
broke. Each build gets its own folder under builds/: the site template (site_template/, without its packages), the
49 catalogue components, the site's own files, and a link to the template's node_modules, which is installed once
and shared (no install per build, P9). Then the gate ladder runs: `tsc --noEmit`, and only if that passes,
`next build` with Turbopack (P7). Tool output is turned into file, line and message, so a fix step can act on it.

Safety (P8, P14): a time limit per step, after which the whole process tree is killed; the build's environment
holds only the system variables Node needs, never FORGE's secrets; files may be written only inside the build folder
and never over the template's or the catalogue's files; at most MAX_PARALLEL builds at once (one run per user is
already the run lock's job).
Model-written code is never run here: it passes the safety scan first and the site loads it with `ssr: false`, so
`tsc` and `next build` only read and bundle it (D-401). shortcut: no network blocking for the build itself (only
allowed packages, already installed, so nothing is downloaded); Docker adds it before real users.
"""
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "site_template"
CATALOGUE = ROOT / "components"
BUILDS = ROOT / "builds"

STEP_TIMEOUT_SECONDS = 300         # PLACEHOLDER: a real build of a 6-section page took 40 s (spike, 2026-11-14)
MAX_PARALLEL = 2                   # PLACEHOLDER: builds at the same time on one server
_SLOTS = threading.BoundedSemaphore(MAX_PARALLEL)   # every build waits for a slot (the old async queue was never used)
_NOT_COPIED = {"node_modules", ".next", "next-env.d.ts", "tsconfig.tsbuildinfo", "package-lock.json"}
# Windows needs SYSTEMROOT and friends or Node cannot even start (found in the spike); nothing else is passed on.
_KEPT_ENV = {"PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP", "HOME", "USERPROFILE", "APPDATA",
             "LOCALAPPDATA", "PATHEXT", "COMSPEC", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PROGRAMDATA",
             "HOMEDRIVE", "HOMEPATH", "LANG"}


class BuildError(Exception):
    """The build could not be set up (bad file path, template not installed). Not a site error."""


@dataclass
class Issue:
    file: str                      # relative to the site root, with forward slashes
    line: int
    column: int
    message: str
    code: str = ""                 # e.g. "TS2304"


@dataclass
class Step:
    name: str                      # "typecheck" or "build"
    ok: bool
    seconds: float
    issues: list[Issue] = field(default_factory=list)
    output: str = ""               # the last part of the tool's output, for the log
    timed_out: bool = False


@dataclass
class BuildResult:
    ok: bool
    steps: list[Step]
    seconds: float

    @property
    def issues(self) -> list[Issue]:
        """The first failing step's problems: what a fix round is given (P7)."""
        failed = next((s for s in self.steps if not s.ok), None)
        return failed.issues if failed else []


# ---------------------------------------------------------------- reading tool output
_TSC = re.compile(r"^(?P<file>[^\s(][^(]*)\((?P<line>\d+),(?P<col>\d+)\): error (?P<code>TS\d+): (?P<msg>.+)$")
_LOCATION = re.compile(r"^\.?/?(?P<file>[\w@./\[\]()-]+\.(?:tsx|ts|jsx|js|css|mjs)):(?P<line>\d+):(?P<col>\d+)")


def _rel(path: str) -> str:
    return path.strip().replace("\\", "/").removeprefix("./")


def parse_tsc(output: str) -> list[Issue]:
    """`file(line,col): error TSxxxx: message` lines from `tsc --pretty false`."""
    issues = []
    for raw in output.splitlines():
        m = _TSC.match(raw.strip())
        if m:
            issues.append(Issue(_rel(m["file"]), int(m["line"]), int(m["col"]), m["msg"].strip(), m["code"]))
    return issues


def parse_next(output: str) -> list[Issue]:
    """`./app/page.tsx:3:1` followed by the message on the next non-empty line (Turbopack and webpack)."""
    lines, issues = output.splitlines(), []
    for i, raw in enumerate(lines):
        m = _LOCATION.match(raw.strip())
        if not m:
            continue
        message = next((l.strip() for l in lines[i + 1:i + 4] if l.strip() and not l.strip()[0].isdigit()
                        and not l.strip().startswith(("|", ">"))), "build error")
        issues.append(Issue(_rel(m["file"]), int(m["line"]), int(m["col"]), message))
    if not issues and output.strip():
        tail = [l.strip() for l in output.splitlines() if l.strip()]
        issues.append(Issue("", 0, 0, tail[-1][:300] if tail else "build failed"))
    return issues


# ---------------------------------------------------------------- the build folder
def _safe_path(folder: Path, rel: str) -> Path:
    """Where a site file goes. Only inside the build folder, and never over the template or the catalogue (P6)."""
    rel = rel.replace("\\", "/").lstrip("/")
    target = (folder / rel).resolve()
    if folder.resolve() not in target.parents:
        raise BuildError(f"file outside the site: {rel}")
    protected = {f"components/{p.name}" for p in CATALOGUE.glob("*.tsx")}
    protected |= {p.relative_to(TEMPLATE).as_posix() for p in (TEMPLATE / "components" / "ui").glob("*")}
    protected |= {"package.json", "lib/utils.ts", "next.config.ts", "postcss.config.mjs", "tsconfig.json"}
    if rel in protected or rel.startswith("node_modules/"):
        raise BuildError(f"file is part of the template or the catalogue and may not be replaced: {rel}")
    return target


def _link(target: Path, link: Path) -> None:
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))       # no admin rights needed, unlike a symlink
    else:
        link.symlink_to(target, target_is_directory=True)


DOWNLOAD_README = """Your website, made with FORGE.

Run it on your computer (Node.js 20 or newer):
    npm install
    npm run dev          then open http://localhost:3000

Put it online: any Next.js host works (for example Vercel). Forms and lists save through FORGE; set
FORGE_API_URL and FORGE_SITE_KEY as in .env.example to keep them working.
"""


def site_zip(files: dict[str, str | bytes]) -> bytes:
    """The whole site as a zip the owner can keep (D-270): the template, the catalogue parts and the site's own files,
    without installed packages or build output (they are made again by `npm install`)."""
    import io
    import zipfile
    out: dict[str, bytes] = {}
    for path in TEMPLATE.rglob("*"):
        rel = path.relative_to(TEMPLATE)
        if path.is_file() and not (set(rel.parts) & _NOT_COPIED):
            out[rel.as_posix()] = path.read_bytes()
    for tsx in CATALOGUE.glob("*.tsx"):
        out[f"components/{tsx.name}"] = tsx.read_bytes()
    for rel, content in files.items():
        try:
            _safe_path(Path("/site"), rel)                # the same path checks as a build folder
        except BuildError:
            continue                                      # never over the template or outside the site
        out[rel] = content.encode("utf-8") if isinstance(content, str) else content
    out["README.txt"] = DOWNLOAD_README.encode("utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel in sorted(out):
            archive.writestr(f"website/{rel}", out[rel])
    return buffer.getvalue()


def prepare(files: dict[str, str | bytes], build_id: str | None = None) -> Path:
    """A fresh build folder: template + catalogue + the site's files + a link to the shared packages."""
    if not (TEMPLATE / "node_modules" / "next").is_dir():
        raise BuildError("the site template's packages are not installed: run `npm install` in site_template/")
    folder = BUILDS / (build_id or uuid.uuid4().hex[:12])
    if folder.exists():
        cleanup(folder)
    if folder.exists():          # a stopped run's build still holds a file in it (Windows): build beside it instead
        folder = folder.with_name(f"{folder.name}-{uuid.uuid4().hex[:6]}")
    folder.mkdir(parents=True)
    for item in TEMPLATE.iterdir():
        if item.name not in _NOT_COPIED:
            (shutil.copytree if item.is_dir() else shutil.copy2)(item, folder / item.name)
    for tsx in CATALOGUE.glob("*.tsx"):
        shutil.copy2(tsx, folder / "components" / tsx.name)
    _link(TEMPLATE / "node_modules", folder / "node_modules")
    for rel, content in files.items():
        target = _safe_path(folder, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):                  # the owner's images (D-259)
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return folder


def cleanup(folder: Path) -> None:
    """Delete a build folder. The node_modules link is removed first, so the shared packages are never touched."""
    link = folder / "node_modules"
    if link.is_junction() if hasattr(link, "is_junction") else False:
        os.rmdir(link)
    elif link.is_symlink():
        link.unlink()
    shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------- running the tools
def build_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() in _KEPT_ENV}
    env["NEXT_TELEMETRY_DISABLED"] = "1"
    env["FORGE_TURBOPACK_ROOT"] = str(ROOT)     # the shared packages live outside the build folder (spike finding)
    return env


def _tool(folder: Path, name: str) -> str:
    return str(folder / "node_modules" / ".bin" / (f"{name}.cmd" if sys.platform == "win32" else name))


def _kill_tree(proc: subprocess.Popen) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()


def run_step(folder: Path, name: str, command: list[str], parser, timeout: float = STEP_TIMEOUT_SECONDS) -> Step:
    started = time.perf_counter()
    proc = subprocess.Popen(command, cwd=folder, env=build_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    try:
        output, _ = proc.communicate(timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        output, _ = proc.communicate()
        timed_out = True
    seconds = round(time.perf_counter() - started, 1)
    ok = proc.returncode == 0 and not timed_out
    issues = [] if ok else ([Issue("", 0, 0, f"{name} took longer than {timeout:.0f} s and was stopped")]
                            if timed_out else parser(output))
    return Step(name, ok, seconds, issues, output[-4000:], timed_out)


CACHES = BUILDS / "_cache"
_CACHED = ("tsconfig.tsbuildinfo", ".next/cache")       # what the tools reuse between builds of one site (D-404)


def _cache_dir(cache: str) -> Path:
    return CACHES / re.sub(r"[^A-Za-z0-9_-]", "_", cache)[:60]


def _restore(folder: Path, cache: str | None) -> None:
    """Put the site's last type-check info and Next's build cache into a new build folder (D-404)."""
    if not cache or not _cache_dir(cache).is_dir():
        return
    for rel in _CACHED:
        src = _cache_dir(cache) / rel
        if src.is_dir():
            shutil.copytree(src, folder / rel, dirs_exist_ok=True)
        elif src.is_file():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, folder / rel)


def _keep_cache(folder: Path, cache: str | None) -> None:
    if not cache:
        return
    target = _cache_dir(cache)
    for rel in _CACHED:
        src, dst = folder / rel, target / rel
        try:
            if src.is_dir():
                shutil.rmtree(dst, ignore_errors=True)
                shutil.copytree(src, dst)
            elif src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        except OSError:
            pass                                          # a cache is a speed-up, never a reason to fail a build


def build(files: dict[str, str], build_id: str | None = None, keep: bool = False,
          typecheck_only: bool = False, cache: str | None = None) -> BuildResult:
    """Build one site: type check, then `next build` (not with `typecheck_only`). The folder is deleted afterwards
    unless `keep`. `cache`: a name per site (its request or project); the type checker's and Next's caches are kept
    under builds/_cache/<name> and reused by the next build of the same site (D-404)."""
    with _SLOTS:                                     # at most MAX_PARALLEL builds at once on this server (D-404)
        return _build(files, build_id, keep, typecheck_only, cache)


def _build(files, build_id, keep, typecheck_only, cache) -> BuildResult:
    started = time.perf_counter()
    folder = prepare(files, build_id)
    try:
        _restore(folder, cache)
        steps = [run_step(folder, "typecheck", [_tool(folder, "tsc"), "--noEmit", "--pretty", "false"], parse_tsc)]
        if steps[0].ok and not typecheck_only:
            steps.append(run_step(folder, "build", [_tool(folder, "next"), "build"], parse_next))
        if all(s.ok for s in steps):
            _keep_cache(folder, cache)
    finally:
        if not keep:
            cleanup(folder)
    return BuildResult(all(s.ok for s in steps), steps, round(time.perf_counter() - started, 1))


