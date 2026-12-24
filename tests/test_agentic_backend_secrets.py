"""Secret scanning. Every fake secret is built from pieces at runtime so no secret-shaped text sits in this file."""
import base64
import json

import pytest

from agents.agentic.backend.secret_scan import scan_files, scan_text, scrub


def _b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")


def _jwt(role: str) -> str:
    return ".".join([_b64({"alg": "HS256", "typ": "JWT"}), _b64({"iss": "supabase", "role": role}), "s" * 43])


def _pg(password: str, scheme: str = "postgresql") -> str:
    return f"{scheme}://" + "app_user:" + password + "@" + "db.example.test:5432/postgres"


SECRETS = {
    "supabase_service_role": _jwt("service_role"),
    "supabase_secret_key": "sb_" + "secret_" + "A1b2" * 8,
    "openai_key": "sk-" + "a" * 40,
    "anthropic_key": "sk-" + "ant-" + "api03-" + "b" * 40,
    "openrouter_key": "sk-" + "or-" + "v1-" + "c" * 40,
    "stripe_secret": "sk_" + "live_" + "d" * 24,
    "stripe_test_secret": "sk_" + "test_" + "e" * 24,
    "aws_access_key": "AKIA" + "ABCDEFGHIJ234567",
    "google_api_key": "AIza" + "f" * 35,
    "github_token": "ghp_" + "g" * 36,
    "private_key": "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIabc\n-----END RSA " + "PRIVATE KEY-----",
}


@pytest.mark.parametrize("kind", list(SECRETS))
def test_each_kind_is_found_and_the_preview_hides_it(kind):
    secret = SECRETS[kind]
    hits = scan_text(f"line one\nKEY = \"{secret}\"\n", path="src/config.ts")
    assert [(hit.kind, hit.path, hit.line) for hit in hits] == [(kind, "src/config.ts", 2)]
    assert hits[0].preview == secret[:6] + "..."
    assert secret not in hits[0].preview


@pytest.mark.parametrize("secret, kind", [
    ("sk-" + "proj-" + "h" * 40, "openai_key"),
    ("rk_" + "live_" + "i" * 24, "stripe_secret"),
    ("gho_" + "j" * 36, "github_token"),
    ("ghs_" + "k" * 36, "github_token"),
    ("github_" + "pat_" + "l" * 40, "github_token"),
    ("-----BEGIN " + "PRIVATE KEY-----", "private_key"),
])
def test_other_spellings(secret, kind):
    assert [hit.kind for hit in scan_text(secret)] == [kind]


@pytest.mark.parametrize("public", [
    _jwt("anon"),
    "sb_" + "publishable_" + "A1b2" * 8,
    "pk_" + "live_" + "m" * 24,
    "pk_" + "test_" + "n" * 24,
    "sk-short",
    "task-" + "o" * 40,
    _pg("password"), _pg("<password>"), _pg("[YOUR-PASSWORD]"), _pg("postgres"), _pg("${DB_PASSWORD}"),
    "postgresql://localhost:5432/app",
    ".".join(["eyJ" + "a" * 10, "eyJ" + "b" * 10, "c" * 20]),  # shaped like a token, but not one
])
def test_public_values_and_placeholders_are_not_reported(public):
    assert scan_text(f"value = {public}") == []


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+asyncpg"])
def test_database_url_with_a_real_password(scheme):
    password = "Tr0ub4dor" + "-horse-staple"
    hits = scan_text("DATABASE_URL=" + _pg(password, scheme))
    assert [hit.kind for hit in hits] == ["postgres_url_with_password"]
    assert hits[0].preview == password[:6] + "..."


def test_a_short_database_password_is_never_shown_whole():
    hits = scan_text(_pg("hunter2"))
    assert hits[0].preview == "hu..."


def test_scan_files_skips_installed_packages_and_lock_files():
    key = SECRETS["openai_key"]
    hits = scan_files({
        "src/a.ts": f"const k = '{key}'",
        "node_modules/pkg/index.js": key,
        "web\\node_modules\\pkg\\x.js": key,
        "package-lock.json": key,
        "pnpm-lock.yaml": key,
        "src/clean.ts": "export const x = 1",
    })
    assert [(hit.kind, hit.path) for hit in hits] == [("openai_key", "src/a.ts")]


def test_scrub_removes_every_secret_and_names_the_kinds():
    password = "s3cr3t" + "-pass-word"
    text = f"my key is {SECRETS['anthropic_key']} and db is {_pg(password)} and anon is {_jwt('anon')}"
    cleaned, kinds = scrub(text)
    assert kinds == ["anthropic_key", "postgres_url_with_password"]
    assert SECRETS["anthropic_key"] not in cleaned and password not in cleaned
    assert "my key is [removed anthropic_key] and" in cleaned
    assert "app_user:[removed postgres_url_with_password]@db.example.test" in cleaned
    assert _jwt("anon") in cleaned
    assert scan_text(cleaned) == []


def test_scrub_takes_the_whole_private_key_block():
    cleaned, kinds = scrub("before\n" + SECRETS["private_key"] + "\nafter")
    assert (cleaned, kinds) == ("before\n[removed private_key]\nafter", ["private_key"])


def test_scrub_leaves_clean_text_alone():
    assert scrub("hello, please build me a bakery site") == ("hello, please build me a bakery site", [])
