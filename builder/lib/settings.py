"""
Every setting of the builder, read once from the environment. `builder/.env` is loaded first; the model keys alone
may also come from a `.env` one folder up, so a key that is already on the machine does not have to be copied.
"""
import os
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
_SHARED_KEYS = {"OPENROUTER_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY"}


def _load(path: Path, only: set[str] | None = None) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and name and not name.startswith("#") and (only is None or name in only):
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


_load(HOME / ".env")
_load(HOME.parent / ".env", _SHARED_KEYS)


def _int(name: str, default: int) -> int:
    return int(os.getenv(name) or default)


DATA = Path(os.getenv("BUILDER_DATA") or HOME / "data")           # the database, every project and every run log
PROJECTS = DATA / "projects"
RUNS = DATA / "runs"
DB_PATH = DATA / "builder.db"
TEMPLATE = HOME / "templates" / "react-vite-tailwind"

API_HOST = os.getenv("BUILDER_API_HOST", "127.0.0.1")           # this machine only, unless a server sets it
API_PORT = _int("BUILDER_API_PORT", 8000)
WEB_ORIGIN = os.getenv("BUILDER_WEB_ORIGIN", "http://localhost:3000")
PREVIEW_PORT = _int("BUILDER_PREVIEW_PORT", 8100)
# Previews are served from p-<project>.<this>, a different site from the studio, so a generated page never
# receives the studio's sign-in cookie. Every browser resolves *.localhost to this machine.
PREVIEW_DOMAIN = os.getenv("BUILDER_PREVIEW_DOMAIN", f"localhost:{PREVIEW_PORT}")
PREVIEW_SCHEME = os.getenv("BUILDER_PREVIEW_SCHEME", "http")

INVITE_CODE = os.getenv("BUILDER_INVITE_CODE", "")               # empty: anyone who reaches the studio may register
TEAM_EMAILS = {e.strip().lower() for e in os.getenv("BUILDER_TEAM_EMAILS", "").split(",") if e.strip()}
BUILDS_PER_DAY = _int("BUILDER_BUILDS_PER_DAY", 20)              # per user
RUNS_PER_MINUTE = _int("BUILDER_RUNS_PER_MINUTE", 6)             # per user, on the run endpoint
SESSION_DAYS = _int("BUILDER_SESSION_DAYS", 14)
SANDBOX = os.getenv("BUILDER_SANDBOX", "local")                  # local | docker
PREVIEW_IDLE_MINUTES = _int("BUILDER_PREVIEW_IDLE_MINUTES", 15)
CHECK_DB_URL = os.getenv("BUILDER_CHECK_DB_URL", "")             # Phase 2: a Postgres the checks may create databases in
# Phase 2, the live demo: the team's own Supabase project. The connection string is a secret (full access); the URL
# and the publishable key are public and are what a site's browser code uses.
TEAM_DB_URL = os.getenv("BUILDER_TEAM_DB_URL", "")
TEAM_SUPABASE_URL = os.getenv("BUILDER_TEAM_SUPABASE_URL", "")
TEAM_SUPABASE_KEY = os.getenv("BUILDER_TEAM_SUPABASE_KEY", "")


def preview_url(project_id: str) -> str:
    return f"{PREVIEW_SCHEME}://p-{project_id}.{PREVIEW_DOMAIN}"
