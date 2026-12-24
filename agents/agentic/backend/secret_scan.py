"""
Find secrets (private keys, service-role tokens, database passwords) in text and files, and strip them out.

Used on generated site files before they are saved or published, and on what a user pastes into chat before any
model sees it. Public values (Supabase publishable and anon keys, Stripe publishable keys) are not reported.
"""
import base64
import json
import re
from dataclasses import dataclass

_EDGE = r"(?<![A-Za-z0-9_.-])"
_PLACEHOLDER_PASSWORDS = {"password", "postgres", "your-password", "your_password", "yourpassword", "changeme", "xxx"}
_LOCK_FILES = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lockb", "bun.lock", "poetry.lock", "uv.lock"}

# Order matters: where two patterns match the same text, the earlier one wins. A group named "s" is the secret.
_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("private_key", re.compile(
        r"-----BEGIN ([A-Z ]*)PRIVATE KEY-----(?:.*?-----END \1PRIVATE KEY-----)?", re.S)),
    ("supabase_service_role", re.compile(_EDGE + r"eyJ[A-Za-z0-9_-]{5,}\.(eyJ[A-Za-z0-9_-]{5,})\.[A-Za-z0-9_-]{5,}")),
    ("supabase_secret_key", re.compile(_EDGE + r"sb_secret_[A-Za-z0-9_-]{10,}")),
    ("anthropic_key", re.compile(_EDGE + r"sk-ant-[A-Za-z0-9_-]{20,}")),
    ("openrouter_key", re.compile(_EDGE + r"sk-or-[A-Za-z0-9_-]{20,}")),
    ("openai_key", re.compile(_EDGE + r"sk-[A-Za-z0-9_-]{20,}")),
    ("stripe_secret", re.compile(_EDGE + r"[sr]k_live_[A-Za-z0-9]{10,}")),
    ("stripe_test_secret", re.compile(_EDGE + r"[sr]k_test_[A-Za-z0-9]{10,}")),
    ("aws_access_key", re.compile(r"(?<![A-Z0-9])AKIA[A-Z0-9]{16}(?![A-Z0-9])")),
    ("google_api_key", re.compile(_EDGE + r"AIza[A-Za-z0-9_-]{35}")),
    ("github_token", re.compile(_EDGE + r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("postgres_url_with_password", re.compile(r"postgres(?:ql)?(?:\+\w+)?://[^:/\s@]+:(?P<s>[^\s@]+)@", re.I)),
]


@dataclass(frozen=True)
class Hit:
    kind: str
    path: str
    line: int
    preview: str


def _is_service_role(payload: str) -> bool:
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:  # bad base64, bad UTF-8 and bad JSON are all ValueErrors
        return False
    return isinstance(data, dict) and data.get("role") == "service_role"


def _is_placeholder(password: str) -> bool:
    word = password.strip().lower()
    wrapped = word[:1] + word[-1:] in ("<>", "[]", "{}") or word.startswith("${")
    return wrapped or word in _PLACEHOLDER_PASSWORDS


def _is_secret(kind: str, match: re.Match) -> bool:
    if kind == "supabase_service_role":
        return _is_service_role(match.group(1))
    if kind == "postgres_url_with_password":
        return not _is_placeholder(match.group("s"))
    return True


def _find(text: str) -> list[tuple[int, int, str]]:
    """(start, end, kind) of every secret, in text order, never overlapping."""
    found: list[tuple[int, int, str]] = []
    for kind, pattern in _PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span("s") if "s" in pattern.groupindex else match.span()
            if _is_secret(kind, match) and not any(start < e and s < end for s, e, _ in found):
                found.append((start, end, kind))
    return sorted(found)


def _preview(secret: str) -> str:
    # A key's first 6 characters are its public prefix; a short database password must not be shown in full.
    return secret[:min(6, len(secret) // 3)] + "..."


def scan_text(text: str, path: str = "") -> list[Hit]:
    return [
        Hit(kind=kind, path=path, line=text.count("\n", 0, start) + 1, preview=_preview(text[start:end]))
        for start, end, kind in _find(text)
    ]


def _skipped(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    return "node_modules" in parts[:-1] or parts[-1] in _LOCK_FILES


def scan_files(files: dict[str, str]) -> list[Hit]:
    """Scan many files ({path: content}). Installed packages and lock files are skipped."""
    return [hit for path, text in files.items() if not _skipped(path) for hit in scan_text(text, path)]


def scrub(text: str) -> tuple[str, list[str]]:
    """The text with every secret replaced by '[removed <kind>]', and the kinds that were removed."""
    found = _find(text)
    for start, end, kind in reversed(found):
        text = f"{text[:start]}[removed {kind}]{text[end:]}"
    return text, [kind for _, _, kind in found]
