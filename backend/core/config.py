# D:\FYP\FORGE-1\backend\core\config.py
import os
from pathlib import Path
from typing import List
from dotenv import load_dotenv

# Single .env at the FORGE-1 root, loaded by path so the working directory does not matter
ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")


class Settings:
    PROJECT_NAME: str = "FORGE-1 AI Website Builder Backend"
    VERSION: str = "1.0.0"

    # Model provider (D-184, D-258, D-272): LLM_PROVIDER=openrouter | claude | vertex | studio; without it, Vertex AI when VERTEX_API_KEY
    # is set, else AI Studio. The choice itself lives in agents/gateway.py; read here only to check the setup.
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "").strip().lower()
    STUDIO_API_KEY: str = os.getenv("STUDIO_API_KEY", "")   # not GEMINI_API_KEY: see agents/gateway.py
    VERTEX_API_KEY: str = os.getenv("VERTEX_API_KEY", "")
    VERTEX_PROJECT: str = os.getenv("VERTEX_PROJECT", "")     # Vertex AI with your Google login (ADC) instead of a key
    VERTEX_LOCATION: str = os.getenv("VERTEX_LOCATION", "global")
    CLAUDE_API_KEY: str = os.getenv("CLAUDE_API_KEY", "")   # LLM_PROVIDER=claude (D-258)
    # LLM_PROVIDER=openrouter (D-272); either spelling of the name works
    OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY") or os.getenv("OPEN_ROUTER_API_KEY", "")
    CLARIFICATION_MODEL: str = os.getenv("CLARIFICATION_MODEL", "gemini-3.8-flash")
    FALLBACK_MODEL: str = os.getenv("FALLBACK_MODEL", "gemini-3.1-flash-lite")
    # Frontend agent (D-240): the live preview and the build gate after a plan is approved. On unless set "off"
    # (D-400); tests/conftest.py switches both off so tests never start dev servers or real builds.
    FORGE_PREVIEW: bool = os.getenv("FORGE_PREVIEW", "on").lower() == "on"
    FORGE_BUILD_GATE: bool = os.getenv("FORGE_BUILD_GATE", "on").lower() == "on"
    # Database Agent (D-243): create each site's own schema in FORGE's database. On unless set "off" (D-400).
    FORGE_DATABASE: bool = os.getenv("FORGE_DATABASE", "on").lower() == "on"
    # Clarification as a chat with tools (forge-chatbot, D-315, D-316). On unless set "off" (D-400): "off" runs
    # the old fixed questions.
    FORGE_CHAT_AGENT: bool = os.getenv("FORGE_CHAT_AGENT", "on").lower() == "on"
    # Long steps in the background (contract 6.5, D-404): starting a request, confirming the summary and asking for a
    # plan change answer within about 1 s with status "processing" or "planning"; the studio follows .../events and
    # then reads the request again. Off until the studio follows those steps: "off" keeps them waiting for the work.
    FORGE_ASYNC_STEPS: bool = os.getenv("FORGE_ASYNC_STEPS", "off").lower() == "on"


    # PostgreSQL (Supabase). App database and a separate one for the integration tests (D-172).
    # Both may be pooler URLs; the engine disables prepared-statement caching for that (backend/db/session.py).
    SUPABASE_DB_URL: str = os.getenv("SUPABASE_DB_URL", "")
    TEST_DATABASE_URL: str = os.getenv("TEST_DATABASE_URL", "")
    # Where generated sites keep their data (D-243, D-247): defaults to the app database; set it to a local
    # PostgreSQL to build and demo without touching Supabase (KI-35).
    SITE_DB_URL: str = os.getenv("SITE_DB_URL", "")
    # Supabase Storage for pictures and files (D-270); the service key stays in this backend only
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
    SUPABASE_SERVICE_ROLE_KEY: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    # How a preview's server reaches FORGE's site data API (it runs on the same machine)
    FORGE_API_URL: str = os.getenv("FORGE_API_URL", "http://127.0.0.1:8000")
    # Site data API limits per site key (D-247)
    LIMIT_SITE_WRITES_PER_10MIN: int = int(os.getenv("LIMIT_SITE_WRITES_PER_10MIN", "60"))
    LIMIT_SITE_REVIEWS_PER_10MIN: int = int(os.getenv("LIMIT_SITE_REVIEWS_PER_10MIN", "10"))   # public reviews, per site
    LIMIT_SITE_UPLOADS_PER_10MIN: int = int(os.getenv("LIMIT_SITE_UPLOADS_PER_10MIN", "20"))   # visitor photos (D-270)
    LIMIT_SITE_RECIPES_PER_10MIN: int = int(os.getenv("LIMIT_SITE_RECIPES_PER_10MIN", "40"))   # recipe calls: track, cancel (D-324)
    LIMIT_SITE_READS_PER_10MIN: int = int(os.getenv("LIMIT_SITE_READS_PER_10MIN", "600"))
    # How long project creation waits for the per-user lock before answering 503 (D-174)
    DB_LOCK_TIMEOUT_MS: int = int(os.getenv("DB_LOCK_TIMEOUT_MS", "3000"))

    # Limits against cost and abuse (D-189 - D-194). Every value can be changed in .env.
    LIMIT_REQUESTS_PER_USER_DAY: int = int(os.getenv("LIMIT_REQUESTS_PER_USER_DAY", "20"))
    LIMIT_REQUESTS_PER_DAY: int = int(os.getenv("LIMIT_REQUESTS_PER_DAY", "300"))
    LIMIT_SIGNUPS_PER_IP_HOUR: int = int(os.getenv("LIMIT_SIGNUPS_PER_IP_HOUR", "5"))
    LIMIT_SIGNUPS_PER_IP_DAY: int = int(os.getenv("LIMIT_SIGNUPS_PER_IP_DAY", "20"))
    LIMIT_SIGNUPS_PER_DAY: int = int(os.getenv("LIMIT_SIGNUPS_PER_DAY", "200"))
    LIMIT_FORGOT_PER_IP_HOUR: int = int(os.getenv("LIMIT_FORGOT_PER_IP_HOUR", "10"))
    LIMIT_EMAILS_PER_DAY: int = int(os.getenv("LIMIT_EMAILS_PER_DAY", "400"))
    LIMIT_LOGIN_FAILS_PER_IP_ACCOUNT: int = int(os.getenv("LIMIT_LOGIN_FAILS_PER_IP_ACCOUNT", "5"))      # per 15 min
    LIMIT_LOGIN_FAILS_PER_ACCOUNT_HOUR: int = int(os.getenv("LIMIT_LOGIN_FAILS_PER_ACCOUNT_HOUR", "30"))
    LIMIT_LOGIN_FAILS_PER_IP: int = int(os.getenv("LIMIT_LOGIN_FAILS_PER_IP", "30"))                      # per 10 min
    LIMIT_WEBSITE_READS_PER_USER_DAY: int = int(os.getenv("LIMIT_WEBSITE_READS_PER_USER_DAY", "10"))
    LIMIT_RESUMES_PER_REQUEST_HOUR: int = int(os.getenv("LIMIT_RESUMES_PER_REQUEST_HOUR", "5"))
    LIMIT_IMAGE_READS_PER_USER_HOUR: int = int(os.getenv("LIMIT_IMAGE_READS_PER_USER_HOUR", "30"))
    MAX_IMAGE_UPLOAD_BYTES: int = int(os.getenv("MAX_IMAGE_UPLOAD_BYTES", str(2_621_440)))   # 2.5 MB incl. form overhead
    MAX_JSON_BODY_BYTES: int = int(os.getenv("MAX_JSON_BODY_BYTES", "65536"))
    # Sharing with testers (D-274): sign-up needs this code when set; no new build starts once all recorded model calls
    # together cost this many dollars (0 = no cap).
    INVITE_CODE: str = os.getenv("INVITE_CODE", "").strip()
    # Comma-separated user ids (the owner) that skip the per-user daily build limit; the app-wide limit and cap still apply.
    LIMIT_EXEMPT_USER_IDS: set[str] = {u.strip() for u in os.getenv("LIMIT_EXEMPT_USER_IDS", "").split(",") if u.strip()}
    FORGE_SPEND_CAP_USD: float = float(os.getenv("FORGE_SPEND_CAP_USD", "0"))

    # Sign-in (D-176 - D-178). Secrets live only in .env; tokens are refused if a secret is missing or short.
    JWT_ACCESS_SECRET: str = os.getenv("JWT_ACCESS_SECRET", "")
    JWT_REFRESH_SECRET: str = os.getenv("JWT_REFRESH_SECRET", "")
    JWT_ISSUER: str = "forge-api"
    JWT_AUDIENCE: str = "forge-app"
    ACCESS_TOKEN_MINUTES: int = int(os.getenv("ACCESS_TOKEN_MINUTES", "15"))
    REFRESH_TOKEN_DAYS: int = int(os.getenv("REFRESH_TOKEN_DAYS", "14"))
    # The refresh cookie is sent over HTTPS only outside development
    COOKIE_SECURE: bool = os.getenv("ENVIRONMENT", "development").lower() != "development"

    # Email for verification and password reset (D-187). Without SMTP_HOST, emails are only logged.
    SMTP_HOST: str = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME: str = os.getenv("SMTP_USERNAME", "").strip()
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "").replace(" ", "")
    MAIL_FROM: str = os.getenv("MAIL_FROM", "").strip()
    # The site the links in emails open (the Next.js frontend)
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "http://localhost:3000").rstrip("/")

    # Server config
    PORT: int = int(os.getenv("BACKEND_PORT", "8000"))
    HOST: str = os.getenv("HOST", "127.0.0.1")   # this machine only; Next.js forwards /api to it

    # CORS settings: comma-separated list in CORS_ORIGIN
    ALLOWED_ORIGINS: List[str] = [
        origin.strip()
        for origin in os.getenv("CORS_ORIGIN", "http://localhost:3000").split(",")
        if origin.strip()
    ]


settings = Settings()

if settings.LLM_PROVIDER == "claude" and not settings.CLAUDE_API_KEY:
    raise ValueError("LLM_PROVIDER=claude needs CLAUDE_API_KEY in FORGE-1/.env.")
if settings.LLM_PROVIDER == "openrouter" and not settings.OPENROUTER_API_KEY:
    raise ValueError("LLM_PROVIDER=openrouter needs OPENROUTER_API_KEY in FORGE-1/.env.")
if not (settings.VERTEX_API_KEY or settings.VERTEX_PROJECT or settings.STUDIO_API_KEY or settings.CLAUDE_API_KEY or settings.OPENROUTER_API_KEY):
    raise ValueError("No model key: set OPENROUTER_API_KEY (OpenRouter), VERTEX_API_KEY or VERTEX_PROJECT (Vertex AI), STUDIO_API_KEY "
                     "(AI Studio) or CLAUDE_API_KEY (Claude) in FORGE-1/.env.")
