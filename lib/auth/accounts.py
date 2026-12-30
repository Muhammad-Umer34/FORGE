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
from lib.auth import mailer

COOKIE = "builder_session"
_hasher = PasswordHasher()
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_recent: dict[str, deque] = defaultdict(deque)
WRONG_PASSWORDS, LOCKOUT = 5, 15 * 60             # tries from one address, and for how many seconds they count
WRONG_ANYWHERE = 50                               # the same from all addresses together, against guessing from many machines


class AuthError(Exception):
    """Something the person can fix; the message is shown to them as it is."""
    status = 400


class Unconfirmed(AuthError):
    """The password is right, but the address was never confirmed."""
    status = 403


class Locked(AuthError):
    status = 423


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


def forget_tries(email: str) -> None:
    for key in [k for k in list(_recent) if k.startswith(f"login:{email} ")]:
        _recent.pop(key, None)


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise AuthError("The password needs at least 8 characters.")
    return _hasher.hash(password)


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
    password_hash = hash_password(password)
    if settings.INVITE_CODE and not secrets.compare_digest(invite.strip(), settings.INVITE_CODE):
        raise AuthError("That invite code is not right. Ask the team for the current one.")
    if db.one("SELECT 1 FROM users WHERE email = ?", email):
        raise AuthError("An account with this email already exists. Sign in instead.")
    first = db.one("SELECT 1 FROM users") is None
    user = {"id": uuid.uuid4().hex[:12], "email": email, "name": name[:80],
            "is_team": int(first or email in settings.TEAM_EMAILS), "confirmed": int(not mailer.ready())}
    db.run("INSERT INTO users (id, email, name, password_hash, is_team, created_at, confirmed) VALUES (?,?,?,?,?,?,?)",
           user["id"], email, user["name"], password_hash, user["is_team"], db.now(), user["confirmed"])
    return user


def login(email: str, password: str, client: str = "") -> dict:
    """Every try counts before the password is looked at, so many guesses at once are counted too. An address without
    an account is locked in the same way: the answer never tells whether one exists."""
    email = email.strip().lower()
    if (too_many(f"login:{email} from {client}", WRONG_PASSWORDS, LOCKOUT)
            or too_many(f"login:{email} from anywhere", WRONG_ANYWHERE, LOCKOUT)):
        raise Locked("Too many wrong passwords. Try again in 15 minutes, or reset your password now.")
    user = db.one("SELECT * FROM users WHERE email = ?", email)
    try:
        if not user:
            raise VerifyMismatchError
        _hasher.verify(user["password_hash"], password)
    except VerifyMismatchError:
        raise AuthError("The email or the password is not right.") from None
    forget_tries(email)
    if mailer.ready() and not user["confirmed"]:
        raise Unconfirmed("Confirm your email address first. We sent you a link.")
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


def _today(user: dict, before: str = "") -> tuple[int, int]:
    """The user's requests today (UTC), and how many of them were questions. `before`: only the ones older than this request."""
    found = db.one("SELECT COUNT(*) AS n, COALESCE(SUM(json_extract(state, '$.kind') IS 'question'), 0) AS questions FROM runs WHERE user_id = ? "
                   "AND created_at >= ? AND (? = '' OR rowid < (SELECT rowid FROM runs WHERE id = ?))",
                   user["id"], datetime.now(timezone.utc).strftime("%Y-%m-%d"), before, before)
    return found["n"], found["questions"]


def builds_left(user: dict, before: str = "") -> int | None:
    """How many builds the user may still start today; None for a team account, which has no limit. A question is not
    a build, until the day's questions are used up."""
    if user["is_team"]:
        return None
    requests, questions = _today(user, before)
    return max(0, settings.BUILDS_PER_DAY - requests + min(questions, settings.QUESTIONS_PER_DAY))


def may_ask(user: dict) -> bool:
    """Whether a question is still free today."""
    return bool(user["is_team"]) or _today(user)[1] < settings.QUESTIONS_PER_DAY
