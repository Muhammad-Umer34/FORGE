"""
The one-time links sent by email: confirm an address (24 hours) and reset a password (30 minutes). Only a link's
SHA-256 hash is stored, it works once, and asking for a new one cancels the older one of the same kind.
"""
import secrets
from datetime import datetime, timedelta, timezone

from lib import db
from lib.auth import accounts

LIFETIME = {"confirm": timedelta(hours=24), "reset": timedelta(minutes=30)}
PER_HOUR = 3                                      # emails of one kind to one account
_EXPIRED = "This link does not work any more. It may be used already or too old. Ask for a new one."


def create(user_id: str, purpose: str) -> str | None:
    """A fresh link's token, or None when this account was already sent too many this hour."""
    if accounts.too_many(f"mail:{purpose}:{user_id}", PER_HOUR, 3600):
        return None
    token, expires = secrets.token_urlsafe(32), datetime.now(timezone.utc) + LIFETIME[purpose]
    db.run("DELETE FROM email_links WHERE user_id = ? AND purpose = ?", user_id, purpose)
    db.run("INSERT INTO email_links VALUES (?,?,?,?)", accounts._hash(token), user_id, purpose,
           expires.isoformat(timespec="seconds"))
    return token


def _use(token: str, purpose: str) -> str:
    """Spend a link and say whose it was. The delete decides, so two clicks at once cannot both succeed."""
    found = db.one("SELECT user_id FROM email_links WHERE token_hash = ? AND purpose = ? AND expires_at > ?",
                   accounts._hash(token), purpose, db.now())
    if not found or not db.run("DELETE FROM email_links WHERE token_hash = ?", accounts._hash(token)):
        raise accounts.AuthError(_EXPIRED)
    return found["user_id"]


def confirm(token: str) -> None:
    db.run("UPDATE users SET confirmed = 1 WHERE id = ?", _use(token, "confirm"))


def reset(token: str, password: str) -> dict:
    """The new password. It also signs the account out everywhere, unlocks it and confirms its address (the link
    proved that the person reads that mailbox)."""
    password_hash = accounts.hash_password(password)             # refuses a short one before the link is spent
    user_id = _use(token, "reset")
    db.run("UPDATE users SET password_hash = ?, confirmed = 1 WHERE id = ?", password_hash, user_id)
    db.run("DELETE FROM sessions WHERE user_id = ?", user_id)
    db.run("DELETE FROM email_links WHERE user_id = ?", user_id)
    user = db.one("SELECT * FROM users WHERE id = ?", user_id)
    accounts.forget_tries(user["email"])
    return user
