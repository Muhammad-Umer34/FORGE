"""
Sign-in for the studio (plan: "builder login, per-user quotas and rate limits"). Email and password; the password is
kept only as an argon2 hash, the session token only as a SHA-256 hash. The first account, and any address in
BUILDER_TEAM_EMAILS, is a team account: only team accounts may publish a site.
"""
import hashlib
import re
import secrets
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from lib import db, settings

COOKIE = "builder_session"
_hasher = PasswordHasher()
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_recent: dict[str, deque] = defaultdict(deque)


class AuthError(Exception):
    """Something the person can fix; the message is shown to them as it is."""


def too_many(key: str, limit: int, seconds: int = 60) -> bool:
    """True when `key` already did `limit` things in the last `seconds`. Counts this try when it is allowed.
    shortcut: kept in memory, so it resets on a restart and is per server process; fine for one small server."""
    times, now = _recent[key], time.monotonic()
    while times and now - times[0] > seconds:
        times.popleft()
    if len(times) >= limit:
        return True
    times.append(now)
    return False


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def public(user: dict) -> dict:
    return {"id": user["id"], "email": user["email"], "name": user["name"], "is_team": bool(user["is_team"])}


def register(email: str, name: str, password: str, invite: str = "") -> dict:
    email, name = email.strip().lower(), name.strip()
    if not _EMAIL.match(email):
        raise AuthError("Enter a valid email address.")
    if not name:
        raise AuthError("Enter your name.")
    if len(password) < 8:
        raise AuthError("The password needs at least 8 characters.")
    if settings.INVITE_CODE and not secrets.compare_digest(invite.strip(), settings.INVITE_CODE):
        raise AuthError("That invite code is not right. Ask the team for the current one.")
    if db.one("SELECT 1 FROM users WHERE email = ?", email):
        raise AuthError("An account with this email already exists. Sign in instead.")
    first = db.one("SELECT 1 FROM users") is None
    user = {"id": uuid.uuid4().hex[:12], "email": email, "name": name[:80],
            "is_team": int(first or email in settings.TEAM_EMAILS)}
    db.run("INSERT INTO users VALUES (?,?,?,?,?,?)", user["id"], email, user["name"], _hasher.hash(password),
           user["is_team"], db.now())
    return user


def login(email: str, password: str) -> dict:
    user = db.one("SELECT * FROM users WHERE email = ?", email.strip().lower())
    try:
        if not user:
            raise VerifyMismatchError
        _hasher.verify(user["password_hash"], password)
    except VerifyMismatchError:
        raise AuthError("The email or the password is not right.") from None
    return user


def start_session(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=settings.SESSION_DAYS)
    db.run("INSERT INTO sessions VALUES (?,?,?)", _hash(token), user_id, expires.isoformat(timespec="seconds"))
    return token


def end_session(token: str) -> None:
    db.run("DELETE FROM sessions WHERE token_hash = ?", _hash(token))


def user_of(token: str | None) -> dict | None:
    if not token:
        return None
    return db.one("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
                  _hash(token), db.now())


def builds_left(user: dict) -> int | None:
    """How many builds the user may still start today (UTC); None for a team account, which has no limit."""
    if user["is_team"]:
        return None
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    used = db.one("SELECT COUNT(*) AS n FROM runs WHERE user_id = ? AND created_at >= ?", user["id"], today)["n"]
    return max(0, settings.BUILDS_PER_DAY - used)
