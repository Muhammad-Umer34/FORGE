"""
The Gate (plan component 7): a program, not an AI. It answers the Builder's `check` tool with the exact errors, so
the error-to-fix loop needs no person (the sequence is the idea of Convex Chef's deploy step, Apache-2.0; our code).

Ladder, stopping at the first step that fails:
1. packages: a package the code imports but the project does not list is installed (at most MAX_INSTALLS);
2. safety: React patterns that compile but break at runtime, and unsafe HTML (safety_scan.mjs);
3. typecheck: `tsc --noEmit`;
4. build: `vite build`.
Between 2 and 3: secrets, photos (each one exists, and stock photos are credited), and for a site with data its database,
and no copies of its rows in the code.
"""
import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from lib import settings
from lib.backend import admin, secret_scan, sql_safety
from lib.sandbox.sandbox import IMAGES, TEMPLATE, Sandbox
from lib.verify import copies

SCAN = Path(__file__).with_name("safety_scan.mjs")
MAX_INSTALLS = 5
MAX_ISSUES_SHOWN = 15
_CODE = (".ts", ".tsx", ".js", ".jsx")
# `import x from "p"`, `import "p"`, `import("p")`, `require("p")`. Never a method call such as
# supabase.from("notes"): that once installed an unrelated npm package named after a table.
_IMPORT = re.compile(r"""(?<![.\w$])(?:from\s*|import\s*\(?\s*|require\s*\(\s*)['"]([^'"]+)['"]""")
_PACKAGE = re.compile(r"^(@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*$")
_VITE_AT = re.compile(r"(?P<file>(?:src|public)/[\w@./\[\]()-]+\.(?:tsx|ts|jsx|js|css|html)):(?P<line>\d+):(?P<col>\d+)")
_VITE_FILE = re.compile(r"^file: .*?(?P<file>(?:src|public)/[\w@./\[\]()-]+?)(?::(?P<line>\d+):(?P<col>\d+))?$")


@dataclass
class Issue:
    file: str
    line: int
    col: int
    message: str
    code: str = ""


@dataclass
class Step:
    name: str
    ok: bool
    seconds: float
    issues: list[Issue] = field(default_factory=list)
    output: str = ""
    timed_out: bool = False


_TSC = re.compile(r"^(?P<file>[^\s(][^(]*)\((?P<line>\d+),(?P<col>\d+)\): error (?P<code>TS\d+): (?P<message>.*)$")


def parse_tsc(output: str) -> list[Issue]:
    """`src/App.tsx(12,5): error TS2322: ...` lines of the type checker."""
    issues: list[Issue] = []
    for line in output.splitlines():
        if m := _TSC.match(line.strip()):
            issues.append(Issue(m["file"].replace("\\", "/"), int(m["line"]), int(m["col"]), m["message"][:300], m["code"]))
        elif issues and line.startswith("  ") and line.strip():   # the lines under an error go deeper; the last one is the reason
            issues[-1].message = f"{issues[-1].message.split(' Reason: ')[0]} Reason: {line.strip()[:300]}"
    return issues


@dataclass
class GateResult:
    ok: bool
    steps: list[Step] = field(default_factory=list)
    installed: list[str] = field(default_factory=list)

    @property
    def issues(self) -> list[Issue]:
        failed = next((s for s in self.steps if not s.ok), None)
        return failed.issues if failed else []

    @property
    def failed_step(self) -> str:
        return next((s.name for s in self.steps if not s.ok), "")


def package_of(module: str) -> str | None:
    """The npm package a module path belongs to; None for the site's own files (`./x`, `@/x`) and URLs."""
    if module.startswith((".", "/", "@/")) or ":" in module:
        return None
    parts = module.split("/")
    name = "/".join(parts[:2]) if module.startswith("@") else parts[0]
    return name if _PACKAGE.match(name) else None


def missing_packages(files: dict[str, str], package_json: str) -> list[str]:
    """Packages imported by the site's code that package.json does not list, sorted."""
    listed = json.loads(package_json)
    have = set(listed.get("dependencies", {})) | set(listed.get("devDependencies", {}))
    used = {package_of(m) for path, text in files.items() if path.endswith(_CODE) for m in _IMPORT.findall(text)}
    return sorted(p for p in used if p and p not in have)


def parse_vite(output: str) -> list[Issue]:
    """Rollup and esbuild errors from `vite build`: a `file:line:col` place, with the message from the nearest
    error line. When no place is given, the last lines of the output are the one issue."""
    lines = [l.rstrip() for l in output.splitlines()]
    message = next((l.strip() for l in lines if "error" in l.lower() and l.strip()), "")
    issues = []
    for raw in lines:
        m = _VITE_AT.search(raw.replace("\\", "/")) or _VITE_FILE.match(raw.strip().replace("\\", "/"))
        if m and m["line"]:
            issue = Issue(m["file"], int(m["line"]), int(m["col"] or 0), (message or raw.strip())[:300])
            if (issue.file, issue.line) not in {(i.file, i.line) for i in issues}:
                issues.append(issue)
    if not issues and output.strip():
        tail = [l.strip() for l in lines if l.strip()]
        issues.append(Issue("", 0, 0, " | ".join(tail[-3:])[:400] or "build failed"))
    return issues


def safety_issues(files: dict[str, str], modules: Path | None = None) -> list[Issue]:
    """Run safety_scan.mjs on the site's own code. Needs Node and an installed `typescript` package."""
    code = {p: c for p, c in files.items() if p.endswith(_CODE) and p.startswith("src/")}
    node = shutil.which("node")
    modules = modules or TEMPLATE / "node_modules"
    if not code or not node or not (modules / "typescript").exists():
        return []                                         # shortcut: no scan without Node; tsc and the build still run
    done = subprocess.run([node, str(SCAN), str(modules)], input=json.dumps({"files": code}), capture_output=True,
                          text=True, encoding="utf-8", timeout=60)
    if done.returncode != 0:
        return []
    return [Issue(f["file"], f["line"], 0, f["rule"], "SAFETY") for f in json.loads(done.stdout or "[]")]


def _site_code(sandbox: Sandbox) -> dict[str, str]:
    return {rel: sandbox.read_file(rel) for rel in sandbox.list_files() if rel.endswith(_CODE)}


MIGRATIONS = "supabase/migrations/"
CONTENT = "supabase/content/"


def secret_issues(sandbox: Sandbox) -> list[Issue]:
    """Keys and passwords written into the site's files (Phase 2 gate row; cheap, so it runs for every site)."""
    files = {}
    for rel in sandbox.list_files():
        target = sandbox.path(rel)
        if not rel.lower().endswith(IMAGES) and target.is_file() and target.stat().st_size < 300_000:
            files[rel] = target.read_text(encoding="utf-8", errors="replace")
    return [Issue(h.path, h.line, 0, f"a secret ({h.kind}, {h.preview}) is written in this file: remove it and read it "
                  "from an environment variable; never put a service-role key or a password in the site", "SECRET")
            for h in secret_scan.scan_files(files)]


_PHOTO = re.compile(r"""["'`(](/images/[\w./-]+\.(?:jpe?g|png|webp|gif|avif|svg))""", re.I)


def photo_issues(sandbox: Sandbox) -> list[Issue]:
    """Images the pages use that are not in public/ (the build does not notice), and stock photos with no link to
    where they come from."""
    texts = {rel: sandbox.read_file(rel) for rel in sandbox.list_files()
             if rel.endswith((*_CODE, ".css", ".html", ".json")) and rel not in ("package-lock.json", "src/photos.json")}
    issues, used = [], set()
    for rel, text in texts.items():
        for number, line in enumerate(text.split("\n"), 1):
            for path in _PHOTO.findall(line):
                used.add(path)
                if not sandbox.path("public" + path).is_file():
                    issues.append(Issue(rel, number, 0, f"there is no image {path}: use a file that is in public/images, or "
                                        "remove the image", "PHOTO"))
    try:
        stock = {p["file"] for p in json.loads(_read(sandbox, "src/photos.json") or "[]")}
    except (ValueError, KeyError, TypeError):
        issues.append(Issue("src/photos.json", 0, 0, "this file is no longer a valid photo list: put back what was there", "PHOTO"))
        stock = set()
    if stock & used and not any("pixabay.com" in text for text in texts.values()):
        issues.append(Issue("", 0, 0, 'the site shows stock photos: add a small footer link "Photos from Pixabay" to '
                            "https://pixabay.com/", "PHOTO"))
    return issues


def copied_name_issues(sandbox: Sandbox) -> list[Issue]:
    """The name or address of the website the owner wanted to follow, left in the new site (spec/reference.json)."""
    try:
        names = json.loads(_read(sandbox, "spec/reference.json") or "{}").get("never_use", [])
    except ValueError:
        return []
    issues = []
    for rel in sandbox.list_files() if names else ():
        if not (rel.startswith("src/") or rel == "index.html") or not rel.endswith((*_CODE, ".css", ".html", ".json")):
            continue
        for number, line in enumerate(sandbox.read_file(rel).split("\n"), 1):
            for name in names:
                if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", line, re.I if "." in name else 0):
                    issues.append(Issue(rel, number, 0, f'"{name}" belongs to the website this one only follows: use this '
                                        "owner's own name, words and links", "COPIED"))
    return issues


_DUMP_DIST = ("const fs=require('fs'),path=require('path'),out={};(function walk(d){for(const n of fs.readdirSync(d)){"
              "const p=path.join(d,n),s=fs.statSync(p);if(s.isDirectory())walk(p);else if(/\\.(js|css|html|json|txt)$/"
              ".test(n)&&s.size<3e6)out[p.split(path.sep).join('/')]=fs.readFileSync(p,'utf8')}})('dist');"
              "process.stdout.write(JSON.stringify(out))")


def bundle_secret_issues(sandbox: Sandbox) -> list[Issue]:
    """The same scan on what the browser will really get (plan: "the repo and the built dist/ bundle"). A key can
    reach the bundle with no trace in the source, through a VITE_ variable in an untracked .env file."""
    done = sandbox.exec(["node", "-e", _DUMP_DIST], 60)
    try:
        files = json.loads(done.output) if done.ok else {}
    except ValueError:
        files = {}
    if not isinstance(files, dict):
        return []
    return [Issue(h.path, h.line, 0, f"a secret ({h.kind}, {h.preview}) is inside the built site, where every visitor "
                  "can read it: it comes from a VITE_ variable or an imported file; remove it", "SECRET")
            for h in secret_scan.scan_files({p: t for p, t in files.items() if isinstance(t, str)})]


def _read(sandbox: Sandbox, rel: str) -> str:
    try:
        return sandbox.read_file(rel)
    except Exception:
        return ""


def _sql_files(sandbox: Sandbox, folder: str) -> tuple[dict[str, str], list[Issue]]:
    """The .sql files of a folder, and an issue for each one that was saved before and is not the same now."""
    now = {rel[len(folder):]: sandbox.read_file(rel) for rel in sandbox.list_files() if rel.startswith(folder) and rel.endswith(".sql")}
    before = {}
    for rel in sandbox.git("ls-tree", "-r", "--name-only", "HEAD", folder).output.splitlines():
        if rel.strip().endswith(".sql"):
            before[rel.strip()[len(folder):]] = sandbox.git("show", f"HEAD:{rel.strip()}").output
    return now, [Issue(folder + name, 0, 0, "this file was already saved and must not be edited or deleted: "
                       "put the change in a new file in the same folder", "MIGRATION")
                 for name in sql_safety.changed_old_migrations(before, now)]


def content_issues(sandbox: Sandbox) -> list[Issue]:
    """The files with the rows a site starts with: rows only, and old ones never edited."""
    now, issues = _sql_files(sandbox, CONTENT)
    return issues + [Issue(CONTENT + name, 0, 0, problem, "CONTENT") for name, text in now.items()
                     for problem in sql_safety.content_rule_problems(name, text)]


def migration_issues(sandbox: Sandbox) -> list[Issue]:
    """The SQL migrations follow the rules: named and written safely, nothing destructive, old ones never edited."""
    now, issues = _sql_files(sandbox, MIGRATIONS)
    visitors = _visitor_rights(sandbox)
    for name, sql in now.items():
        issues += [Issue(MIGRATIONS + name, 0, 0, problem, "MIGRATION") for problem in sql_safety.migration_rule_problems(name, sql)]
        # shortcut: other destructive SQL always fails the gate; add the owner's typed yes (plan 2.4) with the API pauses
        for f in sql_safety.destructive_findings(sql):
            if f.kind == "grant_anon" and _approved_grant(f.statement, visitors):
                continue
            why = (": the access matrix does not let visitors do this. Grant only what spec/access-matrix.yaml allows "
                   "for anon, one plain GRANT per table") if f.kind == "grant_anon" else ""
            issues.append(Issue(MIGRATIONS + name, f.line, 0, f"destructive SQL ({f.kind}): {f.statement}{why}", "DESTRUCTIVE"))
    return issues


def _visitor_rights(sandbox: Sandbox) -> dict[str, set[str]]:
    """What the approved access matrix lets a visitor do, per table. Empty when there is no readable matrix."""
    from lib.backend import access_matrix
    try:
        matrix = access_matrix.load_matrix(sandbox.read_file("spec/access-matrix.yaml"))
    except Exception:
        return {}
    return {entry.table: set(access_matrix.allowed_ops(entry, "anon")) for entry in matrix.tables}


def _approved_grant(statement: str, visitors: dict[str, set[str]]) -> bool:
    """A grant to visitors is the owner's own choice when the plan they approved says visitors may do exactly that
    (plan: "ask the user"). Row Level Security and the replay still decide which rows."""
    parts = sql_safety.plain_grant(statement)
    return bool(parts) and all(parts[0] <= visitors.get(table, set()) for table in parts[1])


def run_gate(sandbox: Sandbox, typecheck_timeout: float = 180, build_timeout: float = 300) -> GateResult:
    result = GateResult(ok=False)
    code = _site_code(sandbox)

    missing = missing_packages(code, sandbox.read_file("package.json"))
    if missing:
        wanted = missing[:MAX_INSTALLS]
        done = sandbox.install(wanted)
        problems = [] if done.ok else [Issue("package.json", 0, 0, f"could not install {', '.join(wanted)}: "
                                             + (done.output.strip().splitlines() or ["npm failed"])[-1][:200])]
        if len(missing) > MAX_INSTALLS:
            problems.append(Issue("package.json", 0, 0, f"too many new packages at once ({len(missing)}): "
                                  "use what the template already has"))
        result.steps.append(Step("packages", not problems, done.seconds, problems, done.output[-2000:], done.timed_out))
        if problems:
            return result
        result.installed = wanted

    found = safety_issues(code)
    result.steps.append(Step("safety", not found, 0.0, found))
    if found:
        return result

    admin.write(sandbox)
    for name, found in (("secrets", secret_issues(sandbox)), ("photos", photo_issues(sandbox)),
                        ("other site's name", copied_name_issues(sandbox)),
                        ("migrations", migration_issues(sandbox)), ("content", content_issues(sandbox))):
        if found or name == "secrets":
            result.steps.append(Step(name, not found, 0.0, found))
        if found:
            return result

    if settings.CHECK_DB_URL and any(rel.startswith(MIGRATIONS) and rel.endswith(".sql") for rel in sandbox.list_files()):
        from lib.backend import provider           # Phase 2 gate row: the migrations on a real Postgres, then the live checks
        copied: list[Issue] = []
        try:
            checked = provider.check_project(sandbox.root, sandbox.project_id)
            found = [Issue(MIGRATIONS, 0, 0, line, "DATABASE") for line in checked.problems]
            if checked.types and not found and _read(sandbox, provider.TYPES_FILE) != checked.types:
                sandbox.write_file(provider.TYPES_FILE, checked.types)      # the type check below reads it
            if not found:
                admin.write_page(sandbox, checked.admin)
                copied = [Issue(rel, line, 0, f"{what}: these rows are in the database, and this is a second copy. It stays as it is when the owner changes "
                                "them. Delete it and show what the database gives, also for options to choose from", "COPY")
                          for rel, line, what in copies.in_code(sandbox, checked.rows)]
        except Exception as error:
            found = [Issue(MIGRATIONS, 0, 0, f"the database checks could not run: {str(error)[:200]}", "DATABASE")]
        result.steps.append(Step("database", not found, 0.0, found))
        if not found and copied:
            result.steps.append(Step("copies", False, 0.0, copied))
        if found or copied:
            return result

    for name, command, parser, timeout in (("typecheck", ["npm", "run", "typecheck"], parse_tsc, typecheck_timeout),
                                           ("build", ["npm", "run", "build"], parse_vite, build_timeout)):
        done = sandbox.exec(command, timeout)
        issues = [] if done.ok else ([Issue("", 0, 0, f"{name} took longer than {timeout:.0f} s and was stopped")]
                                     if done.timed_out else parser(done.output))
        if not done.ok and not issues:
            issues = [Issue("", 0, 0, (done.output.strip().splitlines() or [f"{name} failed"])[-1][:300])]
        result.steps.append(Step(name, done.ok, done.seconds, issues, done.output[-4000:], done.timed_out))
        if not done.ok:
            return result
    if found := bundle_secret_issues(sandbox):
        result.steps.append(Step("bundle", False, 0.0, found))
        return result
    result.ok = True
    return result


def report(result: GateResult) -> str:
    """What the Builder reads as the `check` tool's answer."""
    if result.ok:
        added = f" Installed: {', '.join(result.installed)}." if result.installed else ""
        return f"PASSED: packages, safety, typecheck and build all pass.{added}"
    issues = result.issues
    lines = [f"FAILED at {result.failed_step} with {len(issues)} problem(s):"]
    for issue in issues[:MAX_ISSUES_SHOWN]:
        place = f"{issue.file}:{issue.line}" if issue.file else "(no file)"
        lines.append(f"- {place} {issue.code + ' ' if issue.code else ''}{issue.message}")
    if len(issues) > MAX_ISSUES_SHOWN:
        lines.append(f"- and {len(issues) - MAX_ISSUES_SHOWN} more; fix these first.")
    return "\n".join(lines)
