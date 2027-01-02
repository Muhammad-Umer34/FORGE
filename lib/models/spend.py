"""
A spending cap for one provider's account, over every run, script and data folder that uses it (models.json, "cap_usd").

The most a call can cost is put aside before it is sent, and replaced by what it did cost afterwards. So calls that run at the same time cannot pass the
cap together, and a program that is stopped in the middle of a call counts it in full.
"""
import sqlite3
from contextlib import closing

from lib import settings


def _open() -> sqlite3.Connection:
    settings.SPEND_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.SPEND_PATH, timeout=30, isolation_level=None)
    conn.execute("CREATE TABLE IF NOT EXISTS spend (id INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, provider TEXT NOT NULL, "
                 "model TEXT NOT NULL, cost_usd REAL NOT NULL, settled INTEGER NOT NULL DEFAULT 0)")
    return conn


def _total(conn: sqlite3.Connection, provider: str) -> float:
    return conn.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM spend WHERE provider = ?", (provider,)).fetchone()[0]


def spent(provider: str) -> float:
    with closing(_open()) as conn:
        return _total(conn, provider)


def hold(provider: str, model: str, most: float, cap: float) -> int | None:
    """Put `most` dollars aside. None: that would pass the cap, so the call may not be sent."""
    with closing(_open()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if _total(conn, provider) + most > cap:
            conn.execute("ROLLBACK")
            return None
        row = conn.execute("INSERT INTO spend (provider, model, cost_usd) VALUES (?,?,?)", (provider, model, most)).lastrowid
        conn.execute("COMMIT")
        return row


def settle(row: int, cost: float) -> None:
    with closing(_open()) as conn:
        conn.execute("UPDATE spend SET cost_usd = ?, settled = 1 WHERE id = ?", (cost, row))
