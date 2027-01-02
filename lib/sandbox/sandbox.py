"""
The sandbox layer (plan component 15): where a generated site lives and where its untrusted code runs. One sandbox
per project, never shared (the interface idea is Open Lovable's provider layer, made per session).

The project folder on the host is the source of truth and a git repository (component 17): one commit per agent
turn, undo is a checkout, and a stopped container is rebuilt from it. Two adapters:

* LocalSandbox: commands run on this machine in the project folder, with the template's installed packages linked
  in. For development and tests only: nothing isolates the site's code.
* DockerSandbox: commands and the dev server run in a container started from the golden template's image, with
  memory, CPU and process limits, no capabilities, no secrets, and (when set) an internal network behind the egress
  proxy and the gVisor runtime. Files are written on the host and mirrored into the container.

Neither adapter passes the builder's environment to the site: `processes.build_env` keeps only what Node needs.
"""
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from lib import settings
from lib.sandbox.processes import build_env, kill_tree, link

TEMPLATE = settings.TEMPLATE
PROJECTS = settings.PROJECTS
IMAGE = "builder-site"
PREVIEW_PORT = 5173
_NOT_COPIED = {"node_modules", "dist", ".git", "Dockerfile", ".dockerignore", "README.md"}
# What the Builder may never write: the template's wiring and anything outside the site.
PROTECTED = {"package.json", "package-lock.json", "vite.config.ts", "tsconfig.json", "src/main.tsx",
             "src/lib/utils.ts", "src/vite-env.d.ts", "src/admin/Admin.tsx", "src/admin/tables.json"}
_GIT = ["git", "-c", "user.name=Builder", "-c", "user.email=builder@localhost", "-c", "core.autocrlf=false",
        "-c", "commit.gpgsign=false"]
# The test copy of a site (start_preview) never gets the owner's live database (plans/tests-plan.md). Vite takes these empty values
# before the ones in .env.local, so that file stays as it is and the normal build keeps the connection.
NO_DATABASE = {"VITE_SUPABASE_URL": "", "VITE_SUPABASE_PUBLISHABLE_KEY": ""}
IMAGES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".ico")         # files that are not text
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$")


class SandboxError(Exception):
    """The sandbox could not do what was asked (bad path, template missing, Docker not running). Not a site error."""


@dataclass
class ExecResult:
    code: int
    output: str
    seconds: float
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.timed_out


def safe_rel(rel: str, writing: bool = False) -> str:
    """A site path with forward slashes, or SandboxError: never outside the project, never packages or git data."""
    rel = rel.replace("\\", "/").strip().lstrip("/")
    parts = rel.split("/")
    if not rel or ".." in parts or ":" in rel or parts[0] in ("node_modules", ".git", "dist"):
        raise SandboxError(f"not a site file: {rel or '(empty path)'}")
    if writing and rel in PROTECTED:
        raise SandboxError(f"{rel} is part of the template and may not be changed")
    return rel


def _run(command: list[str], cwd: Path | None, timeout: float, stdin: bytes | None = None, extra: dict[str, str] | None = None) -> ExecResult:
    started = time.perf_counter()
    try:
        proc = subprocess.Popen(command, cwd=cwd, env={**build_env(), **(extra or {})}, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL)
    except OSError as error:
        return ExecResult(127, f"{command[0]}: {error}", 0.0)
    try:
        output, _ = proc.communicate(stdin, timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        output, _ = proc.communicate()
        timed_out = True
    text = (output or b"").decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    return ExecResult(proc.returncode or 0, text, round(time.perf_counter() - started, 1), timed_out)


def _wait_for_port(port: int, seconds: float = 60) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with socket.socket() as s:
            s.settimeout(1)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.5)
    return False


class Sandbox:
    """What both adapters share: the project folder, its files and its git history."""

    def __init__(self, project_id: str, root: Path | None = None):
        if not _ID.match(project_id):
            raise SandboxError(f"not a project id: {project_id!r}")
        self.project_id = project_id
        self.root = (root or PROJECTS / project_id).resolve()
        self.preview_url: str | None = None
        self.database: dict[str, str] = {}        # the connection a build gets in the place of .env.local's (lib/backend/previews.py)

    # ------------------------------------------------------------ files (the host folder is the truth)
    def create(self) -> "Sandbox":
        """Make the project from the golden template, or reopen it. Safe to call again."""
        if not (self.root / "package.json").is_file():
            if not (TEMPLATE / "package.json").is_file():
                raise SandboxError("the golden template is missing: templates/react")
            self.root.mkdir(parents=True, exist_ok=True)
            for item in TEMPLATE.iterdir():
                if item.name not in _NOT_COPIED:
                    (shutil.copytree if item.is_dir() else shutil.copy2)(item, self.root / item.name)
        if not (self.root / ".git").exists():
            self.git("init", "-q")
            self.commit("Golden template")
        self._open()
        return self

    def overlay(self, source: Path) -> list[str]:
        """Copy an overlay template's files into the project, never over a file that is already there."""
        added = []
        for item in sorted(source.rglob("*")):
            rel = item.relative_to(source).as_posix()
            if item.is_file() and item.name != "README.md" and not self.path(rel).exists():
                self.path(rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, self.path(rel))
                added.append(rel)
        return added

    def _open(self) -> None:
        """Adapter hook: make the place commands run in ready."""

    def path(self, rel: str, writing: bool = False) -> Path:
        return self.root / safe_rel(rel, writing)

    def read_file(self, rel: str) -> str:
        target = self.path(rel)
        if not target.is_file():
            raise SandboxError(f"no such file: {safe_rel(rel)}")
        return target.read_text(encoding="utf-8", errors="replace")

    def write_file(self, rel: str, content: str | bytes, protected_ok: bool = False) -> None:
        target = self.path(rel, writing=not protected_ok)
        target.parent.mkdir(parents=True, exist_ok=True)
        data = content.encode("utf-8") if isinstance(content, str) else content
        target.write_bytes(data)
        self._mirror(safe_rel(rel), data)

    def _mirror(self, rel: str, content: bytes) -> None:
        """Adapter hook: copy a written file to where commands run."""

    def list_files(self) -> list[str]:
        """Every site file git would track (so no packages, no build output), sorted."""
        out = self.git("ls-files", "--cached", "--others", "--exclude-standard").output
        return sorted(line.strip() for line in out.splitlines() if line.strip())

    # ------------------------------------------------------------ git: one commit per turn (component 17)
    def git(self, *args: str) -> ExecResult:
        return _run([*_GIT, *args], self.root, 60)

    def commit(self, message: str) -> str:
        """Commit everything; returns the commit id (the current one when nothing changed)."""
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message[:200])
        return self.head()

    def head(self) -> str:
        return self.git("rev-parse", "HEAD").output.strip()

    def diff(self, base: str) -> str:
        return self.git("diff", "--no-color", f"{base}..HEAD", "--", ".", ":(exclude)package-lock.json").output

    def changed_since(self, base: str) -> list[str]:
        out = self.git("diff", "--name-only", f"{base}..HEAD").output
        return [line.strip() for line in out.splitlines() if line.strip()]

    def restore(self, sha: str, message: str, keep: tuple[str, ...] = ()) -> str:
        """Bring back an earlier version as a new commit (history is never rewritten). `keep`: files and folders that stay as they are now."""
        self.git("checkout", sha, "--", ".", *(f":(exclude){rel}" for rel in keep))
        for rel in self.changed_since(sha):                  # files added after `sha` are not in it: remove them
            if not f"{rel}/".startswith(tuple(f"{k}/" for k in keep)) and self.git("cat-file", "-e", f"{sha}:{rel}").code != 0:
                (self.root / rel).unlink(missing_ok=True)
        sha = self.commit(message)
        self._resync()
        return sha

    def _resync(self) -> None:
        """Adapter hook: the host folder changed as a whole (a restore)."""

    # ------------------------------------------------------------ adapters fill these in
    def exec(self, command: list[str], timeout: float = 300) -> ExecResult:
        raise NotImplementedError

    def install(self, packages: list[str]) -> ExecResult:
        raise NotImplementedError

    def start_preview(self, database: dict[str, str] = NO_DATABASE) -> str:
        """The running site's address. `database`: the connection values it gets, a test database's or none."""
        raise NotImplementedError

    def stop(self) -> None:
        """Stop the preview and free what the sandbox holds. The project folder stays."""


class LocalSandbox(Sandbox):
    """shortcut: no isolation at all, the site's build tools run as this user. Development and tests only; a server
    other people can reach must use DockerSandbox."""

    def __init__(self, project_id: str, root: Path | None = None):
        super().__init__(project_id, root)
        self._server: subprocess.Popen | None = None
        self._database: dict[str, str] = NO_DATABASE

    def _open(self) -> None:
        modules = self.root / "node_modules"
        if modules.exists():
            return
        if not (TEMPLATE / "node_modules" / "vite").is_dir():
            raise SandboxError("the golden template's packages are not installed: run "
                               "`npm install` in templates/react")
        link(TEMPLATE / "node_modules", modules)                   # shared, installed once

    @staticmethod
    def _command(command: list[str]) -> list[str]:
        if sys.platform == "win32" and command[0] in ("npm", "npx"):
            return [command[0] + ".cmd", *command[1:]]
        return command

    def exec(self, command: list[str], timeout: float = 300) -> ExecResult:
        return _run(self._command(command), self.root, timeout, extra=self.database)

    def install(self, packages: list[str]) -> ExecResult:
        """The linked packages belong to every project, so the first install gives this project its own copy."""
        modules = self.root / "node_modules"
        if modules.is_symlink() or (hasattr(modules, "is_junction") and modules.is_junction()):
            os.rmdir(modules) if sys.platform == "win32" else modules.unlink()
        return self.exec(["npm", "install", "--no-audit", "--no-fund", *packages], timeout=600)

    def start_preview(self, database: dict[str, str] = NO_DATABASE) -> str:
        if self._server and self._server.poll() is None and self.preview_url:
            if self._database == database:
                return self.preview_url
            self.stop()
        self._database = database
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self._server = subprocess.Popen(
            self._command(["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(port), "--strictPort"]),
            cwd=self.root, env={**build_env(), **database}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL)
        if not _wait_for_port(port):
            self.stop()
            raise SandboxError("the preview did not start")
        self.preview_url = f"http://127.0.0.1:{port}"
        return self.preview_url

    def stop(self) -> None:
        if self._server and self._server.poll() is None:
            kill_tree(self._server)
        self._server, self.preview_url = None, None


class DockerSandbox(Sandbox):
    """One container per project from the golden template's image (packages already installed inside it). The
    container gets no secrets and no host folders: files go in with `docker exec`, so a broken-out process finds
    nothing of the builder's. `network`: an internal Docker network whose only way out is the egress proxy (`proxy`);
    `runtime`: "runsc" for gVisor. Both come from the server's settings (infra/docker-compose.yml)."""

    def __init__(self, project_id: str, root: Path | None = None, image: str = IMAGE, memory: str = "1536m",
                 cpus: str = "1", network: str | None = None, runtime: str | None = None, proxy: str | None = None):
        super().__init__(project_id, root)
        self.name = f"builder-site-{project_id.lower()}"
        self.image, self.memory, self.cpus = image, memory, cpus
        self.network, self.runtime, self.proxy = network, runtime, proxy

    def _docker(self, *args: str, timeout: float = 120, stdin: bytes | None = None) -> ExecResult:
        return _run(["docker", *args], None, timeout, stdin)

    def _running(self) -> bool:
        return self._docker("inspect", "-f", "{{.State.Running}}", self.name).output.strip() == "true"

    def _open(self) -> None:
        if self._running():
            return
        self._docker("rm", "-f", self.name)
        command = ["run", "-d", "--name", self.name, "--memory", self.memory, "--cpus", self.cpus,
                   "--pids-limit", "512", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                   "-p", f"127.0.0.1::{PREVIEW_PORT}", "--label", f"builder.project={self.project_id}"]
        for name in NO_DATABASE:                     # the container's own command is the dev server
            command += ["-e", f"{name}="]
        if self.network:
            command += ["--network", self.network]
        if self.runtime:
            command += ["--runtime", self.runtime]
        if self.proxy:
            for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
                command += ["-e", f"{name}={self.proxy}"]
        started = self._docker(*command, self.image)
        if not started.ok:
            raise SandboxError(f"the site's container did not start: {started.output.strip()[-300:]}")
        self._resync()

    def _resync(self) -> None:
        for rel in self.list_files():
            self._mirror(rel, (self.root / rel).read_bytes())

    def _mirror(self, rel: str, content: bytes) -> None:
        done = self._docker("exec", "-i", "-w", "/app", self.name, "sh", "-c",
                            'mkdir -p "$(dirname "$1")" && cat > "$1"', "sh", rel, stdin=content)
        if not done.ok:
            raise SandboxError(f"could not write {rel} in the container: {done.output.strip()[-200:]}")

    def exec(self, command: list[str], timeout: float = 300) -> ExecResult:
        connected = ["env", *(part for name in NO_DATABASE for part in ("-u", name)),     # a build keeps .env.local's values
                     *(f"{name}={value}" for name, value in self.database.items())]
        return self._docker("exec", "-w", "/app", self.name, *connected, *command, timeout=timeout)

    def install(self, packages: list[str]) -> ExecResult:
        done = self.exec(["npm", "install", "--no-audit", "--no-fund", *packages], timeout=600)
        if done.ok:                                  # the host folder is the truth: bring the two changed files back
            for rel in ("package.json", "package-lock.json"):
                text = self.exec(["cat", rel]).output
                (self.root / rel).write_text(text, encoding="utf-8", newline="\n")
        return done

    def start_preview(self, database: dict[str, str] = NO_DATABASE) -> str:
        """The container's own command is the dev server; this only finds the port Docker gave it."""
        if database != NO_DATABASE:                  # shortcut: needs a second container; add it when FORGE runs sites in Docker
            raise SandboxError("sites that run in Docker cannot use a test database yet")
        self._open()
        out = self._docker("port", self.name, str(PREVIEW_PORT)).output.strip().splitlines()
        port = int(out[0].rsplit(":", 1)[1]) if out and ":" in out[0] else 0
        if not port or not _wait_for_port(port):
            raise SandboxError("the preview did not start")
        self.preview_url = f"http://127.0.0.1:{port}"
        return self.preview_url

    def stop(self) -> None:
        self._docker("rm", "-f", self.name)
        self.preview_url = None


def open_sandbox(kind: str, project_id: str, root: Path | None = None) -> Sandbox:
    """`kind`: "local" or "docker" (the run's config). Docker settings come from the server's environment."""
    if kind == "docker":
        return DockerSandbox(project_id, root, image=os.getenv("BUILDER_SITE_IMAGE", IMAGE),
                             memory=os.getenv("BUILDER_SITE_MEMORY", "1536m"), cpus=os.getenv("BUILDER_SITE_CPUS", "1"),
                             network=os.getenv("BUILDER_SITE_NETWORK") or None,
                             runtime=os.getenv("BUILDER_SITE_RUNTIME") or None,
                             proxy=os.getenv("BUILDER_SITE_PROXY") or None).create()
    if kind == "local":
        return LocalSandbox(project_id, root).create()
    raise SandboxError(f"unknown sandbox kind: {kind}")
