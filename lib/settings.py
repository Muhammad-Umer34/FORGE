"""
Every setting of the builder, read once from the environment. `.env` in the project folder is loaded first.
"""
import os
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]


def _load(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and name and not name.startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


_load(HOME / ".env")


def _int(name: str, default: int) -> int:
    return int(os.getenv(name) or default)


DATA = Path(os.getenv("BUILDER_DATA") or HOME / "data")           # the database, every project and every run log
PROJECTS = DATA / "projects"
RUNS = DATA / "runs"
DB_PATH = DATA / "builder.db"
SPEND_PATH = Path(os.getenv("BUILDER_SPEND_PATH") or HOME / "data" / "spend.db")     # one for all data folders: the cap is on the account
TEMPLATE = HOME / "templates" / "react"

API_HOST = os.getenv("BUILDER_API_HOST", "127.0.0.1")           # this machine only, unless a server sets it
API_PORT = _int("BUILDER_API_PORT", 8000)
API_URL = os.getenv("BUILDER_API_URL", f"http://localhost:{API_PORT}").rstrip("/")   # as the browser reaches this server
WEB_ORIGIN = os.getenv("BUILDER_WEB_ORIGIN", "http://localhost:3000")
PREVIEW_PORT = _int("BUILDER_PREVIEW_PORT", 8100)
# Previews are served from p-<project>.<this>, a different site from the studio, so a generated page never
# receives the studio's sign-in cookie. Every browser resolves *.localhost to this machine.
PREVIEW_DOMAIN = os.getenv("BUILDER_PREVIEW_DOMAIN", f"localhost:{PREVIEW_PORT}")
PREVIEW_SCHEME = os.getenv("BUILDER_PREVIEW_SCHEME", "http")

INVITE_CODE = os.getenv("BUILDER_INVITE_CODE", "")               # empty: anyone who reaches the studio may register
TEAM_EMAILS = {e.strip().lower() for e in os.getenv("BUILDER_TEAM_EMAILS", "").split(",") if e.strip()}
BUILDS_PER_DAY = _int("BUILDER_BUILDS_PER_DAY", 20)              # per user
QUESTIONS_PER_DAY = _int("BUILDER_QUESTIONS_PER_DAY", 100)      # per user; after these a question counts as a build
RUNS_PER_MINUTE = _int("BUILDER_RUNS_PER_MINUTE", 6)             # per user, on the run endpoint
QUICK_BUILD = False                                              # True: offer "Quick build" on the home page again
PHOTOS = True                                                    # False: sites are built without photos, as before
LINKS = True                                                     # False: a link in the message is only text, as before
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "")               # empty: the same as PHOTOS = False
SESSION_DAYS = _int("BUILDER_SESSION_DAYS", 14)
# Email for "Forgot password?" and for confirming new accounts. Empty SMTP_HOST: no email, and neither of the two.
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = _int("SMTP_PORT", 587)
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
MAIL_FROM = os.getenv("MAIL_FROM", "")                           # empty: SMTP_USERNAME
SANDBOX = os.getenv("BUILDER_SANDBOX", "local")                  # local | docker
PREVIEW_IDLE_MINUTES = _int("BUILDER_PREVIEW_IDLE_MINUTES", 15)
CHECK_DB_URL = os.getenv("BUILDER_CHECK_DB_URL", "")             # Phase 2: a Postgres the checks may create databases in
# The program that answers a generated site like Supabase does, in front of a test database (plans/testdb-plan.md)
POSTGREST = os.getenv("BUILDER_POSTGREST") or str(DATA / "bin" / ("postgrest.exe" if os.name == "nt" else "postgrest"))
# Phase 2, the live demo: the team's own Supabase project. The connection string is a secret (full access); the URL
# and the publishable key are public and are what a site's browser code uses.
TEAM_DB_URL = os.getenv("BUILDER_TEAM_DB_URL", "")
TEAM_SUPABASE_URL = os.getenv("BUILDER_TEAM_SUPABASE_URL", "")
TEAM_SUPABASE_KEY = os.getenv("BUILDER_TEAM_SUPABASE_KEY", "")

# "Connect Supabase": FORGE's own OAuth app at Supabase. A site's database then lives in its owner's account.
SUPABASE_CLIENT_ID = os.getenv("SUPABASE_CLIENT_ID", "")
SUPABASE_CLIENT_SECRET = os.getenv("SUPABASE_CLIENT_SECRET", "")
SUPABASE_REGION = os.getenv("BUILDER_SUPABASE_REGION", "apac")   # apac | emea | americas: where new projects are made


def preview_url(project_id: str) -> str:
    return f"{PREVIEW_SCHEME}://p-{project_id}.{PREVIEW_DOMAIN}"
