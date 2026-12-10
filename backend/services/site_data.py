# D:\FYP\FORGE-1\backend\services\site_data.py
"""
The site data service (D-247): what every generated site's server calls, through a few fixed routes. Each site's
contract (its db/schema.json, kept in site_storage) says which tables and fields exist; this module checks every
value against it, runs the query as the site's own database role, and turns the database's refusals into plain
messages. Values always go in as query parameters; names come only from the contract and are quoted.
Synchronous on purpose (psycopg pool); the routes call it in a worker thread.
"""
import itertools
import re
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Iterator
from zoneinfo import ZoneInfo

import psycopg
from psycopg_pool import ConnectionPool

from agents.database_generator.compile import FORMAT_CHECKS, ident
from agents.database_generator.routes import free_fields
from agents.planning.data_patterns import HIDES_ROW_NAMES

MAX_TEXT = 10_000
LIST_LIMIT = 200
APPROVED_LIMIT = 20          # visitor reviews shown at most; the newest approved ones
PENDING_LIMIT = 200          # visitor reviews waiting for the owner; more are refused so a flood cannot bury them


class SiteDataError(Exception):
    """A request the site may show to its visitor: HTTP status, a plain message and, if known, the field."""

    def __init__(self, status: int, message: str, field: str | None = None):
        super().__init__(message)
        self.status, self.message, self.field = status, message, field


@dataclass
class Storage:
    """One site's storage, as kept in site_storage."""
    project_id: str
    schema: str
    role: str
    contract: dict

    def table(self, name: str) -> dict | None:
        return next((t for t in self.contract.get("tables", []) if t["name"] == name), None)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.contract.get("time_zone") or "Asia/Karachi")


_pool: ConnectionPool | None = None


def pool(url: str | None = None) -> ConnectionPool:
    """One small pool for every site's data (2 connections, so FORGE stays under Supabase's limit of 15)."""
    global _pool
    if _pool is None:
        from agents.database_generator.provision import plain_url
        from backend.core.config import settings
        _pool = ConnectionPool(plain_url(url or settings.SITE_DB_URL or settings.SUPABASE_DB_URL), min_size=0,
                               max_size=2, open=True, kwargs={"prepare_threshold": None},
                               check=ConnectionPool.check_connection)
    return _pool


def use_pool(p: ConnectionPool | None) -> None:
    """For tests: point the service at another database."""
    global _pool
    _pool = p


# ---------------------------------------------------------------- checking values
def _label(col: dict) -> str:
    return col.get("label") or col["name"].replace("_", " ").capitalize()


def check_value(col: dict, raw: Any, tz: ZoneInfo) -> Any:
    """One value -> the Python value PostgreSQL gets, or SiteDataError naming the field."""
    t, label = col["type"], _label(col)

    def bad(why: str = "") -> SiteDataError:
        return SiteDataError(422, f"Please check '{label}'{': ' + why if why else '.'}", col["name"])

    if isinstance(raw, str):
        raw = raw.strip()
    if t in ("text", "long_text", "email", "phone", "url", "image"):
        if not isinstance(raw, str):
            raise bad()
        limit = col.get("max_length") or MAX_TEXT
        if len(raw) > limit:
            raise bad(f"at most {limit} characters")
        if t in FORMAT_CHECKS and not re.match(FORMAT_CHECKS[t], raw, re.I):
            raise bad({"email": "an email address like name@example.com", "phone": "a phone number",
                       "url": "a web link starting with https://", "image": "a web link"}.get(t, ""))
        return raw
    if t in ("number", "money", "duration"):
        try:
            value = Decimal(str(raw))
        except Exception:
            raise bad("a number") from None
        if not value.is_finite() or (t == "duration" and value != value.to_integral_value()):
            raise bad("a number")
        if col.get("min") is not None and value < Decimal(str(col["min"])):
            raise bad(f"at least {col['min']:g}")
        if col.get("max") is not None and value > Decimal(str(col["max"])):
            raise bad(f"at most {col['max']:g}")
        return int(value) if t == "duration" else value
    if t == "boolean":
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str) and raw.lower() in ("true", "false", "on", "yes", "no"):
            return raw.lower() in ("true", "on", "yes")
        raise bad()
    if t == "choice":
        options = col.get("options") or []
        if col.get("multiple"):
            if not isinstance(raw, list) or any(v not in options for v in raw):
                raise bad(f"choose from {', '.join(options)}")
            return raw
        if raw not in options:
            raise bad(f"choose one of {', '.join(options)}")
        return raw
    if t == "reference":
        try:
            return uuid.UUID(str(raw))
        except ValueError:
            raise SiteDataError(422, f"Please choose a valid {label.lower()}.", col["name"]) from None
    try:
        if t == "date":
            return date.fromisoformat(str(raw))
        if t == "time":
            return time.fromisoformat(str(raw))
        if t == "datetime":
            value = datetime.fromisoformat(str(raw))
            return value if value.tzinfo else value.replace(tzinfo=tz)      # a plain time is the site's local time
    except ValueError:
        raise bad({"date": "a date", "time": "a time", "datetime": "a date and time"}[t]) from None
    raise bad()


def check_submission(table: dict, payload: Any, tz: ZoneInfo, skip: frozenset[str] = frozenset()) -> dict[str, Any]:
    """A visitor's payload -> the columns to insert. Only visitor fields; unknown fields refused; required ones
    present. Status, ids and worked-out fields are never taken from a visitor. `skip`: a child row's link to its
    parent, which code sets."""
    if not isinstance(payload, dict):
        raise SiteDataError(422, "The form could not be read. Please try again.")
    cols = {c["name"]: c for c in table["columns"] if c.get("visitor", True) and c["name"] != "status"
            and c["name"] not in skip}
    unknown = [k for k in payload if k not in cols and k not in ("status", "id", "created_at", "is_sample", "items", "consent")
               and not _worked_out(table, k)]
    if unknown:
        raise SiteDataError(422, "The form sent something this site does not keep.", unknown[0])
    out = {}
    for name, col in cols.items():
        raw = payload.get(name)
        if raw is None or raw == "" or raw == []:
            if col["required"] and col.get("default") is None:
                raise SiteDataError(422, f"Please fill in '{_label(col)}'.", name)
            continue
        out[name] = check_value(col, raw, tz)
    return out


def _worked_out(table: dict, name: str) -> bool:
    col = next((c for c in table["columns"] if c["name"] == name), None)
    return bool(col and not col.get("visitor", True))


# ---------------------------------------------------------------- plain messages for the database's refusals
def _hours(h: float) -> str:
    return f"{int(h // 24)} day{'s' if h >= 48 else ''}" if h >= 24 and h % 24 == 0 else f"{h:g} hour{'s' if h != 1 else ''}"


def friendly(error: psycopg.Error, table: dict, contract: dict) -> SiteDataError:
    """Rule errors (FORGE_RULE:<rule_id> or a rule's own constraint) and column checks -> a sentence a visitor
    understands. Anything else is a FORGE problem: a general message, never the database's own words."""
    diag = error.diag
    message, constraint = (diag.message_primary or "").strip(), diag.constraint_name or ""
    rules = {r["rule_id"]: r for t in contract.get("tables", []) for r in t.get("rules", [])}
    rule = rules.get(message.removeprefix("FORGE_RULE:")) if message.startswith("FORGE_RULE:") else \
        next((r for r in rules.values() if r.get("object") == constraint), None)
    cols = {c["name"]: c for c in table["columns"]}
    if rule:
        p, k = rule.get("params", {}), rule["kind"]
        if k == "lead_time":                              # built only for its own kind: other rules reuse "hours"
            return SiteDataError(409, f"Please book at least {_hours(float(p['hours']))} ahead." if p.get("hours")
                                 else "That date has already passed. Please pick a later one.")
        if k == "max_advance":
            return SiteDataError(409, f"Bookings open {int(p.get('days', 0))} days ahead. Please pick an earlier date.")
        if k == "narrows" and p.get("field") in cols and p.get("by") in cols:
            return SiteDataError(422, f"That {_label(cols[p['field']]).lower()} doesn't go with the "
                                      f"{_label(cols[p['by']]).lower()} you chose. Please choose another.", p["field"])
        named = [cols[n] for n in p.get("fields", []) if n in cols]
        if k == "unique_together" and named and not any(c.get("personal") or c["type"] == "email" for c in named):
            words = " and ".join(_label(c).lower() for c in named)       # a slot and a car, not the visitor's own booking
            return SiteDataError(409, f"That {words} {'is' if len(named) == 1 else 'are'} already taken"
                                      f"{' together' if len(named) > 1 else ''}. Please choose another.")
        texts = {
            "no_overlap": "That time is already taken. Please pick another.",
            "within_hours": "We're closed at that time. Please pick a time within our opening hours.",
            "capacity": "Sorry, this one is full.",
            "unique_together": "You've already booked this one.",
            "status_flow": "That change of status is not allowed.",
        }
        if k in texts:
            return SiteDataError(409, texts[k])
        field = p.get("field") or p.get("end")
        if k == "required_if" and field in cols:
            return SiteDataError(422, f"Please fill in '{_label(cols[field])}'.", field)
        return SiteDataError(422, f"Please check '{_label(cols[field])}'." if field in cols
                             else "Please check the details you entered.", field)
    if isinstance(error, psycopg.errors.NotNullViolation) and diag.column_name in cols:
        return SiteDataError(422, f"Please fill in '{_label(cols[diag.column_name])}'.", diag.column_name)
    if isinstance(error, (psycopg.errors.ForeignKeyViolation, psycopg.errors.RestrictViolation)):
        col = next((c for c in table["columns"] if constraint.endswith(f"__{c['name']}")), None)
        if col:
            return SiteDataError(422, f"Please choose a valid {_label(col).lower()}.", col["name"])
        return SiteDataError(409, "This is still used elsewhere, so it cannot be removed.")
    if isinstance(error, psycopg.errors.UniqueViolation):
        col = next((c for c in table["columns"] if c["name"] in constraint), None)
        return SiteDataError(409, f"This {_label(col).lower()} is already registered." if col
                             else "This was already sent.", col["name"] if col else None)
    if isinstance(error, psycopg.errors.CheckViolation):
        col = next((c for c in table["columns"] if f"__{c['name']}_" in constraint), None)
        return SiteDataError(422, f"Please check '{_label(col)}'." if col else "Please check the details you entered.",
                             col["name"] if col else None)
    return SiteDataError(500, "Something went wrong on our side. Please try again.")


# ---------------------------------------------------------------- queries (always as the site's own role)
def _as_site(conn, storage: Storage) -> None:
    conn.execute(f"SET LOCAL ROLE {ident(storage.role)}")
    conn.execute(f"SET LOCAL search_path TO {ident(storage.schema)}")


def _json(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


@contextmanager
def _site_tx(storage: Storage, conn=None) -> Iterator:
    """A transaction as the site's role: on a pooled connection, or as a savepoint on `conn` (the backend gate runs
    everything inside one transaction it rolls back)."""
    if conn is None:
        with pool().connection() as c, c.transaction():
            _as_site(c, storage)
            yield c
    else:
        with conn.transaction():
            _as_site(conn, storage)
            yield conn


VISITOR_FILE = re.compile(r"^/visitor-files/([0-9a-f-]{36})/[0-9a-f]{32}$")


def _visitor_files(storage: Storage, table: dict, values: dict) -> None:
    """A photo a visitor sends is a file this site stored for them (D-270), never a link to anywhere else."""
    for col in table["columns"]:
        value = values.get(col["name"])
        if col["type"] == "image" and value is not None:
            found = VISITOR_FILE.match(value) if isinstance(value, str) else None
            if not found or found.group(1) != storage.project_id:
                raise SiteDataError(422, f"Please upload '{_label(col)}' again.", col["name"])


def submit(storage: Storage, table_name: str, payload: Any, conn=None) -> dict:
    """Save one visitor submission (and an order's items) in one transaction. Returns {id, status, message}."""
    table = storage.table(table_name)
    if not table or table["role"] != "submission" or _is_child(storage, table):
        raise SiteDataError(404, "This site does not take that form.")
    values = check_submission(table, payload, storage.tz)
    _visitor_files(storage, table, values)
    children = _children(storage, table)
    items = payload.get("items") if isinstance(payload, dict) else None
    if children and items is not None and not (isinstance(items, list) and 0 < len(items) <= 50):
        raise SiteDataError(422, "Please add between 1 and 50 items.")
    try:
        with _site_tx(storage, conn) as conn:
            if table.get("public_status") and conn.execute(
                    f"SELECT count(*) FROM {ident(storage.schema)}.{ident(table['name'])} WHERE status = 'New'"
            ).fetchone()[0] >= PENDING_LIMIT:
                raise SiteDataError(429, "Too many reviews are waiting right now. Please try again later.")
            row = _insert(conn, storage, table, values, ["id", "status"] if _has(table, "status") else ["id"])
            for child, link in children:
                for item in items or []:
                    item = {k: v for k, v in item.items() if k != link} if isinstance(item, dict) else item
                    clean = check_submission(child, item, storage.tz, frozenset({link}))
                    _insert(conn, storage, child, {**clean, link: row["id"]}, ["id"])
    except psycopg.Error as error:
        raise friendly(error, table, storage.contract) from error
    status = row.get("status")
    message = "You're on the waitlist; we'll let you know." if status == "Waitlist" else None
    return {"id": str(row["id"]), "code": order_code(row["id"]), "status": status, "message": message}


def _insert(conn, storage: Storage, table: dict, values: dict, returning: list[str]) -> dict:
    cols = list(values)
    sql = (f"INSERT INTO {ident(storage.schema)}.{ident(table['name'])} ({', '.join(ident(c) for c in cols)}) "
           f"VALUES ({', '.join(['%s'] * len(cols))}) RETURNING {', '.join(ident(c) for c in returning)}") if cols else \
        f"INSERT INTO {ident(storage.schema)}.{ident(table['name'])} DEFAULT VALUES RETURNING {', '.join(ident(c) for c in returning)}"
    return dict(zip(returning, conn.execute(sql, [values[c] for c in cols]).fetchone()))


def _has(table: dict, column: str) -> bool:
    return any(c["name"] == column for c in table["columns"])


def _links_to(child: dict, parent: str) -> str | None:
    return next((c["name"] for c in child["columns"] if c["type"] == "reference" and c.get("reference") == parent
                 and c["required"]), None)


def _children(storage: Storage, table: dict) -> list[tuple[dict, str]]:
    """Submission tables that belong to this one (order_items of orders): sent as the payload's `items`."""
    out = []
    for t in storage.contract.get("tables", []):
        link = _links_to(t, table["name"])
        if t["role"] == "submission" and link and not _has(t, "status"):
            out.append((t, link))
    return out


def _is_child(storage: Storage, table: dict) -> bool:
    return not _has(table, "status") and any(_links_to(table, t["name"]) for t in storage.contract.get("tables", [])
                                             if t["role"] == "submission" and t["name"] != table["name"])


def hiding_columns(table: dict) -> list[str]:
    """The yes/no columns whose "no" hides a row from the public list: the table carries the mark (D-304). A table
    stored before D-304 has no mark on any column, so its columns are read by name, as before."""
    booleans = [c for c in table["columns"] if c["type"] == "boolean"]
    if any("hides_row" in c for c in table["columns"]):
        return [c["name"] for c in booleans if c["hides_row"]]
    return [c["name"] for c in booleans if c["name"] in HIDES_ROW_NAMES]


def order_code(row_id) -> str:
    """The short code a visitor keeps to track their order or booking: the first 8 characters of its id."""
    return str(row_id).replace("-", "")[:8].upper()


_NOT_FOUND = "We could not find that. Please check what you typed and try again."


def _matches(table: dict, recipe: dict, payload: Any) -> tuple[list[str], list]:
    """SQL conditions and values for a recipe's inputs, from what the visitor typed. Every input must be there and
    every one must match; the values only ever travel as parameters."""
    if not isinstance(payload, dict):
        raise SiteDataError(422, "Please fill in everything asked for.")
    cols = {c["name"]: c for c in table["columns"]}
    where: list[str] = []
    values: list = []
    for item in recipe["inputs"]:
        raw = payload.get(item["name"])
        if not isinstance(raw, str) or not raw.strip() or len(raw) > 100:
            raise SiteDataError(422, "Please fill in everything asked for.", item["name"])
        if item["match"] == "id_prefix":
            code = re.sub(r"[^0-9a-f]", "", raw.lower())
            if not 6 <= len(code) <= 12:
                raise SiteDataError(422, "Please type the code exactly as it was given to you.", item["name"])
            where.append("replace(id::text, '-', '') LIKE %s")
            values.append(code + "%")
            continue
        col = cols[item["match"]]
        if col["type"] == "phone":
            digits = re.sub(r"\D", "", raw)
            if len(digits) < 7:
                raise SiteDataError(422, "Please type the phone number you used.", item["name"])
            where.append(f"right(regexp_replace({ident(col['name'])}, '\\D', '', 'g'), 9) = %s")
            values.append(digits[-9:])
        else:
            where.append(f"lower({ident(col['name'])}::text) = lower(%s)")
            values.append(raw.strip())
    return where, values


def _shape(table: dict, recipe: dict, row: dict) -> dict:
    out: dict = {}
    for name in recipe["returns"]:
        if name == "code":
            out["code"] = order_code(row["id"])
        elif name == "created_at":
            out["created_at"] = _json(row["created_at"])
        else:
            out[name] = _json(row[name])
    status = next((c for c in table["columns"] if c["name"] == "status"), None)
    if "status" in recipe["returns"] and status and recipe["op"] != "list":
        out["steps"] = [o for o in (status.get("options") or []) if o != "Cancelled"]
    return out


def run_recipe(storage: Storage, recipe: dict, payload: Any, conn=None) -> dict:
    """Run one site call that is described by a recipe (agents/database_generator/recipes.py). The recipe is checked
    against this site's own tables first; every miss gets the same plain answer, so it cannot be used to find out
    who ordered or booked."""
    from agents.database_generator.recipes import problems
    if problems(recipe, storage.contract.get("tables", [])):
        raise SiteDataError(404, "This site has no way to do that.")
    table = storage.table(recipe["table"])
    where, values = _matches(table, recipe, payload)
    names = ["id", "created_at", *[n for n in recipe["returns"] if n not in ("code", "created_at")]]
    select = f"SELECT {', '.join(dict.fromkeys(ident(n) for n in names))} FROM {ident(storage.schema)}.{ident(table['name'])}"
    cond = " AND ".join(where)
    keys = list(dict.fromkeys(names))
    limit = recipe.get("limit", 10) if recipe["op"] == "list" else 2
    try:
        with _site_tx(storage, conn) as conn:
            found = [dict(zip(keys, r)) for r in conn.execute(f"{select} WHERE {cond} ORDER BY created_at DESC LIMIT {int(limit)}",
                                                              values).fetchall()]
            if recipe["op"] == "list":
                return {"rows": [_shape(table, recipe, r) for r in found]}
            if len(found) != 1:
                raise SiteDataError(404, _NOT_FOUND)
            if recipe["op"] == "set":
                change = recipe["set"]
                conn.execute(f"UPDATE {ident(storage.schema)}.{ident(table['name'])} SET {ident(change['field'])} = %s "
                             f"WHERE id = %s", (change["to"], found[0]["id"]))
                found[0][change["field"]] = change["to"]
            return _shape(table, recipe, found[0])
    except psycopg.Error as error:
        raise friendly(error, table, storage.contract) from error


def list_public(storage: Storage, table_name: str, conn=None) -> list[dict]:
    """A public list for the site (services, stylists, class times): never visitor submissions, never personal
    fields, never rows the owner hid; at most 200 rows."""
    table = storage.table(table_name)
    if table and table.get("public_status") and table["role"] == "submission":
        return _list_approved(storage, table, conn)
    if not table or table["role"] not in ("catalogue", "setting"):
        raise SiteDataError(404, "This site has no such list.")
    cols = ["id"] + [c["name"] for c in table["columns"] if not c["personal"] and not
                     (c["type"] == "reference" and c.get("multiple"))]
    hidden = hiding_columns(table)
    where = " AND ".join(f"{ident(f)} IS NOT FALSE" for f in hidden) or "true"
    with _site_tx(storage, conn) as conn:
        rows = conn.execute(f"SELECT {', '.join(ident(c) for c in cols)} FROM {ident(storage.schema)}."
                            f"{ident(table['name'])} WHERE {where} ORDER BY created_at LIMIT {LIST_LIMIT}").fetchall()
    return [{c: _json(v) for c, v in zip(cols, r)} for r in rows]


def _list_approved(storage: Storage, table: dict, conn=None) -> list[dict]:
    """Visitor reviews the owner approved: only rows whose status is exactly the public one, never sample rows, only
    the columns on the table's allow-list (never email or phone), newest first."""
    allowed = {c["name"] for c in table["columns"]}
    cols = ["id"] + [c for c in table.get("public_columns", []) if c in allowed]
    with _site_tx(storage, conn) as conn:
        rows = conn.execute(f"SELECT {', '.join(ident(c) for c in cols)} FROM {ident(storage.schema)}."
                            f"{ident(table['name'])} WHERE status = %s AND NOT is_sample "
                            f"ORDER BY created_at DESC LIMIT {APPROVED_LIMIT}", [table["public_status"]]).fetchall()
    return [{c: _json(v) for c, v in zip(cols, r)} for r in rows]


# ---------------------------------------------------------------- free times for a booking form
STEP_MINUTES = 30            # shortcut: slots every 30 minutes; use each service's length when owners ask for it
DEFAULT_HOURS = (time(9, 0), time(18, 0))     # when the owner has not set working hours yet (the rule allows all)


def taken(storage: Storage, table_name: str, field: str, choices: dict[str, str], conn=None) -> list[str]:
    """The options of link `field` that a combination rule would refuse with the visitor's other picks: a car already
    booked in the chosen slot. A rule counts only once every other field it names is picked. The database refuses a
    clash anyway; this only keeps taken options off the form."""
    table = storage.table(table_name)
    if not table or table["role"] != "submission" or field not in free_fields(table):
        raise SiteDataError(404, "This form has nothing to check.")
    cols = {c["name"]: c for c in table["columns"]}
    out: set[str] = set()
    with _site_tx(storage, conn) as c:
        for r in table.get("rules", []):
            p = r.get("params", {})
            names = p.get("fields", [])
            if r["kind"] != "unique_together" or field not in names:
                continue
            others = [n for n in names if n != field]
            if any(not choices.get(n) for n in others):
                continue
            values = [check_value(cols[n], choices[n], storage.tz) for n in others]
            ignore = p.get("ignore_statuses") or []
            where = " AND ".join([f"{ident(n)} = %s" for n in others] + [f"{ident(field)} IS NOT NULL"]
                                 + ([f"status NOT IN ({', '.join(['%s'] * len(ignore))})"] if ignore else []))
            rows = c.execute(f"SELECT DISTINCT {ident(field)} FROM {ident(storage.schema)}.{ident(table_name)} "
                             f"WHERE {where} LIMIT {LIST_LIMIT}", values + list(ignore)).fetchall()
            out |= {str(x[0]) for x in rows}
    return sorted(out)


def booking_rules(table: dict) -> dict[str, dict]:
    """The time rules of a booking table, by kind (no_overlap, within_hours, end_from_duration, lead_time...)."""
    return {r["kind"]: r.get("params", {}) for r in table.get("rules", [])}


def availability(storage: Storage, table_name: str, day: str, choices: dict[str, str], conn=None) -> list[str]:
    """Free start times ("HH:MM", site time) on `day` for a booking table: inside working hours, not on a day off,
    not overlapping a booking that still counts, and inside the notice rules. `choices`: the visitor's picks that
    matter (e.g. staff_id, service_id). The database re-checks every booking, so this is only a helper."""
    table = storage.table(table_name)
    rules = booking_rules(table) if table else {}
    timing = rules.get("no_overlap") or rules.get("within_hours")
    if not table or table["role"] != "submission" or not timing:
        raise SiteDataError(404, "This form has no times to choose from.")
    try:
        when = date.fromisoformat(day)
    except ValueError:
        raise SiteDataError(422, "Please pick a date.") from None
    start, end = timing["start"], timing.get("end")
    resource = (rules.get("no_overlap") or {}).get("resource") or (rules.get("within_hours") or {}).get("resource")
    tz, now = storage.tz, datetime.now(storage.tz)
    lead = timedelta(hours=float((rules.get("lead_time") or {}).get("hours") or 0))
    advance = (rules.get("max_advance") or {}).get("days")
    if when < now.date() or (advance and when > now.date() + timedelta(days=int(advance))):
        return []
    rid = _uuid(choices.get(resource)) if resource else None
    midnight = datetime.combine(when + timedelta(days=1), time(0), tz)
    with _site_tx(storage, conn) as c:
        windows = [(datetime.combine(when, DEFAULT_HOURS[0], tz), datetime.combine(when, DEFAULT_HOURS[1], tz))]
        hours = rules.get("within_hours")
        if hours:
            hours_table = storage.table(hours["hours"])
            own = resource and hours_table and _has(hours_table, resource) and rid

            def hours_on(day: date):
                rows = c.execute(
                    f"SELECT opens, closes, {ident(resource) + ' IS NOT NULL' if own else 'false'} AS mine FROM "
                    f"{ident(storage.schema)}.{ident(hours['hours'])} WHERE day = %s"
                    + (f" AND ({ident(resource)} IS NULL OR {ident(resource)} = %s)" if own else ""),
                    [day.strftime("%A")] + ([rid] if own else [])).fetchall()
                return sorted(rows, key=lambda r: not r[2])[0][:2] if rows else None   # own hours first
            any_hours = c.execute(f"SELECT 1 FROM {ident(storage.schema)}.{ident(hours['hours'])} LIMIT 1").fetchone()
            if any_hours:
                # D-403 (KI-48): hours that close before they open run past midnight. The day shows its own hours
                # up to midnight, and the late hours of the night before after midnight.
                windows = []
                before = hours_on(when - timedelta(days=1))
                if before and before[1] <= before[0]:
                    windows.append((datetime.combine(when, time(0), tz), datetime.combine(when, before[1], tz)))
                today = hours_on(when)
                if today:
                    opens, closes = today
                    windows.append((datetime.combine(when, opens, tz),
                                    datetime.combine(when + timedelta(days=1), closes, tz) if closes <= opens
                                    else datetime.combine(when, closes, tz)))
                if not windows:
                    return []                             # closed that day
            off = hours.get("days_off") and storage.table(hours["days_off"])
            if off:
                mine = resource and _has(off, resource) and rid
                if c.execute(f"SELECT 1 FROM {ident(storage.schema)}.{ident(off['name'])} WHERE date = %s"
                             + (f" AND ({ident(resource)} IS NULL OR {ident(resource)} = %s)" if mine else ""),
                             [when] + ([rid] if mine else [])).fetchone():
                    return []
        length = timedelta(minutes=STEP_MINUTES)
        duration = rules.get("end_from_duration")
        via_id = _uuid(choices.get(duration["via"])) if duration else None
        if duration and via_id:
            parent = next((t["name"] for t in storage.contract["tables"] for col in table["columns"]
                           if col["name"] == duration["via"] and col.get("reference") == t["name"]), None)
            got = parent and c.execute(f"SELECT {ident(duration['duration'])} FROM {ident(storage.schema)}."
                                       f"{ident(parent)} WHERE id = %s", [via_id]).fetchone()
            if got and got[0]:
                length = timedelta(minutes=int(got[0]))
        taken = []
        for overlap in (r.get("params", {}) for r in table.get("rules", []) if r["kind"] == "no_overlap"):
            if not end:
                break
            # each "no overlap" rule counts for its own resource (a stylist, a chair); one not picked yet can't clash
            own = overlap.get("resource")
            own_id = _uuid(choices.get(own)) if own else None        # not picked yet: every booking counts
            ignore = overlap.get("ignore_statuses") or []
            same = f" AND {ident(own)} = %s" if own and own_id else ""
            skip = f" AND status <> ALL(%s)" if ignore and _has(table, "status") else ""
            taken += c.execute(
                f"SELECT {ident(start)}, {ident(end)} FROM {ident(storage.schema)}.{ident(table['name'])} "
                f"WHERE {ident(start)} < %s AND {ident(end)} > %s{same}{skip}",
                [datetime.combine(when + timedelta(days=2), time(0), tz), datetime.combine(when, time(0), tz)]
                + ([own_id] if same else []) + ([ignore] if skip else [])).fetchall()
    out = []
    for first, last in windows:                      # a start on this day; late hours may end after midnight
        slot = first
        while slot < midnight and slot + length <= last:
            if slot >= now + lead and not any(a < slot + length and b > slot for a, b in taken):
                out.append(slot.strftime("%H:%M"))
            slot += timedelta(minutes=STEP_MINUTES)
    return sorted(dict.fromkeys(out))


def free_slots(storage: Storage, table_name: str, day: str, choices: dict[str, str], conn=None) -> list[dict]:
    """The rows of a pick-list (time slots) on `day` that no "only one per ..." rule of the booking table has used up,
    given the visitor's choices so far. Any number of fields: a slot is gone only when EVERY combination of the
    still-open choices is taken. [{id, label}], earliest first. The database re-checks every booking."""
    from agents.database_generator.slots import slot_pick_contract
    table = storage.table(table_name)
    pick = slot_pick_contract(storage.contract["tables"], table_name) if table else None
    if not pick:
        raise SiteDataError(404, "This form has no times to choose from.")
    try:
        when = date.fromisoformat(day)
    except ValueError:
        raise SiteDataError(422, "Please pick a date.") from None
    rules = booking_rules(table)
    tz, now = storage.tz, datetime.now(storage.tz)
    via = lambda kind: next((r["params"] for r in table["rules"] if r["kind"] == kind
                             and (r.get("params") or {}).get("via") == pick["field"]), {})
    lead = timedelta(hours=float(via("lead_time").get("hours") or 0))
    advance = via("max_advance").get("days")
    if when < now.date() or (advance and when > now.date() + timedelta(days=int(advance))):
        return []
    schema, start, end, target = ident(storage.schema), ident(pick["start"]), pick["end"], ident(pick["target"])
    kind = next(c["type"] for c in storage.table(pick["target"])["columns"] if c["name"] == pick["start"])
    with _site_tx(storage, conn) as c:
        span = [datetime.combine(when, time(0), tz), datetime.combine(when + timedelta(days=1), time(0), tz)]
        rows = c.execute(f"SELECT id, {start}" + (f", {ident(end)}" if end else "") + f" FROM {schema}.{target} WHERE "
                         + (f"{start} >= %s AND {start} < %s" if kind == "datetime" else f"{start} = %s")
                         + f" ORDER BY {start}", span if kind == "datetime" else [when]).fetchall()
        rows = [r for r in rows if not (kind == "datetime" and r[1] < now + lead)]
        if not rows:
            return []
        ids = [r[0] for r in rows]
        gone: set = set()
        for rule in (x for x in table["rules"] if x["kind"] == "unique_together"
                     and pick["field"] in (x.get("params") or {}).get("fields", [])):
            gone |= _used_up(storage, c, table, rule["params"], pick["field"], ids, choices)
    out = []
    for r in rows:
        if r[0] in gone:
            continue
        a = r[1].astimezone(tz).strftime("%H:%M") if kind == "datetime" else str(r[1])
        b = r[2].astimezone(tz).strftime("%H:%M") if end and kind == "datetime" and r[2] else ""
        out.append({"id": str(r[0]), "label": f"{a} – {b}" if b else a})
    return out


def _used_up(storage, c, table: dict, params: dict, slot: str, ids: list, choices: dict[str, str]) -> set:
    """Slots a single "only one per ..." rule has used up: those where every still-open combination of the rule's
    other fields is already booked (all combinations when the visitor has not chosen them yet)."""
    others = [f for f in params["fields"] if f != slot]
    schema, name = ident(storage.schema), ident(table["name"])
    ignore = params.get("ignore_statuses") or []
    skip = " AND status <> ALL(%s)" if ignore and _has(table, "status") else ""
    cols = ", ".join(ident(f) for f in [slot, *others])
    taken = {tuple(str(v) for v in r) for r in c.execute(
        f"SELECT {cols} FROM {schema}.{name} WHERE {ident(slot)} = ANY(%s){skip}", [ids] + ([ignore] if skip else []))}
    open_values: list[list[str]] = []
    for f in others:
        col = next(x for x in table["columns"] if x["name"] == f)
        if choices.get(f):
            open_values.append([str(_uuid(choices[f]) if col["type"] == "reference" else choices[f])])
        elif col["type"] == "reference" and col.get("reference"):
            rows = c.execute(f"SELECT id FROM {schema}.{ident(col['reference'])} LIMIT 500").fetchall()
            open_values.append([str(r[0]) for r in rows])
        else:
            return set()                                   # free text: it can never run out
    combos = 1
    for v in open_values:
        combos *= len(v)
    if not 0 < combos <= 5000:                              # nothing to choose from yet, or too many to count
        return set()
    return {i for i in ids if all((str(i), *combo) in taken for combo in itertools.product(*open_values))}


def _uuid(value) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        raise SiteDataError(422, "Please choose a valid option.") from None


# ---------------------------------------------------------------- the owner's dashboard (D-250)
PAGE_SIZE = 50
OWNER_LISTS = ("catalogue", "setting")


def _owner_table(storage: Storage, name: str) -> dict:
    table = storage.table(name)
    if not table:
        raise SiteDataError(404, "This site has no such list.")
    return table


def _status_moves(table: dict) -> dict[str, list[str]]:
    return next((r.get("params", {}).get("moves", {}) for r in table.get("rules", []) if r["kind"] == "status_flow"), {})


def owner_summary(storage: Storage, conn=None) -> list[dict]:
    """Every list the site keeps, for the owner: what it holds, how many rows, how many came today, and for each
    column how the dashboard shows and edits it."""
    out = []
    today = datetime.now(storage.tz).replace(hour=0, minute=0, second=0, microsecond=0)
    with _site_tx(storage, conn) as c:
        for t in storage.contract.get("tables", []):
            if _is_child(storage, t):
                continue
            total, new = c.execute(f"SELECT count(*), count(*) FILTER (WHERE created_at >= %s AND NOT is_sample) "
                                   f"FROM {ident(storage.schema)}.{ident(t['name'])}", [today]).fetchone()
            out.append({"name": t["name"], "label": t.get("label") or t["name"], "role": t["role"], "rows": total,
                        "new_today": new, "moves": _status_moves(t),
                        "columns": [{k: col.get(k) for k in ("name", "label", "type", "options", "required", "personal", "default",
                                                             "reference", "min", "max", "max_length", "visitor", "filled_by")}
                                    for col in t["columns"] if not (col["type"] == "reference" and col.get("multiple"))]})
    return out


def _label_column(table: dict | None) -> str | None:
    if not table:
        return None
    names = [c["name"] for c in table["columns"]]
    return next((n for n in ("name", "title") if n in names),
                next((c["name"] for c in table["columns"] if c["type"] == "text"), None))


def owner_rows(storage: Storage, table_name: str, page: int = 0, conn=None) -> dict:
    """One page of a list, newest first, with personal data (the owner's own), and the names behind every link."""
    table = _owner_table(storage, table_name)
    cols = ["id", "created_at", "is_sample"] + [c["name"] for c in table["columns"]
                                                 if not (c["type"] == "reference" and c.get("multiple"))]
    links = {c["name"]: c["reference"] for c in table["columns"] if c["type"] == "reference" and not c.get("multiple")}
    with _site_tx(storage, conn) as c:
        rows = c.execute(f"SELECT {', '.join(ident(x) for x in cols)} FROM {ident(storage.schema)}.{ident(table['name'])} "
                         f"ORDER BY created_at DESC, id LIMIT {PAGE_SIZE + 1} OFFSET %s",
                         [max(page, 0) * PAGE_SIZE]).fetchall()
        names = {}
        for col, target in links.items():
            label = _label_column(storage.table(target))
            if label:
                names[col] = {str(i): v for i, v in c.execute(
                    f"SELECT id, {ident(label)} FROM {ident(storage.schema)}.{ident(target)} LIMIT 500").fetchall()}
                continue
            when = next((x for x in (storage.table(target) or {}).get("columns", []) if x["type"] in ("datetime", "date")), None)
            if when:                                      # a list of time slots has no name: its start is its name
                shown = (f"to_char({ident(when['name'])} AT TIME ZONE %s, 'Dy DD Mon HH24:MI')" if when["type"] == "datetime"
                         else f"to_char({ident(when['name'])}, 'Dy DD Mon')")
                names[col] = {str(i): v for i, v in c.execute(
                    f"SELECT id, {shown} FROM {ident(storage.schema)}.{ident(target)} ORDER BY {ident(when['name'])} LIMIT 500",
                    [storage.tz.key] if when["type"] == "datetime" else []).fetchall()}
    return {"rows": [{k: _json(v) for k, v in zip(cols, r)} for r in rows[:PAGE_SIZE]], "more": len(rows) > PAGE_SIZE,
            "names": names}


def owner_update(storage: Storage, table_name: str, row_id: str, payload: Any, conn=None) -> dict:
    """Visitor submissions: their status (the database allows only the listed moves) and the fields the owner fills
    (notes). The owner's own lists and settings: any field, checked like a visitor's. Worked-out fields: never."""
    table = _owner_table(storage, table_name)
    if not isinstance(payload, dict) or not payload:
        raise SiteDataError(422, "Nothing to change.")
    owners = {c["name"] for c in table["columns"] if c.get("filled_by") == "owner"}
    if table["role"] == "submission" and set(payload) - {"status"} - owners:
        raise SiteDataError(422, "Only the status and your own notes on what visitors send can be changed.")
    cols = {c["name"]: c for c in table["columns"]
            if c.get("visitor", True) or c["name"] == "status" or c["name"] in owners}
    values = {}
    for name, raw in payload.items():
        col = cols.get(name)
        if not col or (col["type"] == "reference" and col.get("multiple")):
            raise SiteDataError(422, "This field cannot be changed here.", name)
        if raw is None or raw == "":
            if col["required"]:
                raise SiteDataError(422, f"Please fill in '{_label(col)}'.", name)
            values[name] = None
        else:
            values[name] = check_value(col, raw, storage.tz)
    rid = _uuid(row_id)
    try:
        with _site_tx(storage, conn) as c:
            done = c.execute(f"UPDATE {ident(storage.schema)}.{ident(table['name'])} SET "
                             + ", ".join(f"{ident(k)} = %s" for k in values) + " WHERE id = %s RETURNING id",
                             [*values.values(), rid]).fetchone()
    except psycopg.Error as error:
        raise friendly(error, table, storage.contract) from error
    if not done:
        raise SiteDataError(404, "That row is not there any more.")
    return {"id": str(rid)}


def owner_add(storage: Storage, table_name: str, payload: Any, conn=None) -> dict:
    """A row of the owner's own list or settings (a stylist, a service, opening hours)."""
    table = _owner_table(storage, table_name)
    if table["role"] not in OWNER_LISTS:
        raise SiteDataError(422, "Visitors add these through the site.")
    values = check_submission(table, payload, storage.tz)
    try:
        with _site_tx(storage, conn) as c:
            row = _insert(c, storage, table, values, ["id"])
    except psycopg.Error as error:
        raise friendly(error, table, storage.contract) from error
    return {"id": str(row["id"])}


def owner_delete(storage: Storage, table_name: str, row_id: str, conn=None) -> None:
    """Remove a row of the owner's own list or settings; what visitors sent is never deleted, only cancelled."""
    table = _owner_table(storage, table_name)
    if table["role"] not in OWNER_LISTS:
        raise SiteDataError(422, "What visitors send cannot be deleted; change its status instead.")
    try:
        with _site_tx(storage, conn) as c:
            done = c.execute(f"DELETE FROM {ident(storage.schema)}.{ident(table['name'])} WHERE id = %s RETURNING id",
                             [_uuid(row_id)]).fetchone()
    except psycopg.Error as error:
        raise friendly(error, table, storage.contract) from error
    if not done:
        raise SiteDataError(404, "That row is not there any more.")


def clear_samples(storage: Storage) -> dict:
    """Remove every sample row; the owner's real rows stay. Runs as FORGE (the schema's owner), because the site's
    own role may never delete what visitors sent. Rows that others still link to go in a later pass; a sample row a
    real row still uses (a sample stylist with a real booking) is kept and counted."""
    left, removed, kept = [t["name"] for t in storage.contract.get("tables", [])], 0, 0
    blocked = (psycopg.errors.ForeignKeyViolation, psycopg.errors.RestrictViolation)
    with pool().connection() as c, c.transaction():
        for _ in range(len(left) + 1):
            still = []
            for name in left:
                try:
                    with c.transaction():
                        removed += c.execute(f"DELETE FROM {ident(storage.schema)}.{ident(name)} WHERE is_sample").rowcount
                except blocked:
                    still.append(name)
            if not still or still == left:
                left = still
                break
            left = still
        for name in left:                                   # row by row: only the rows still in use stay
            table = f"{ident(storage.schema)}.{ident(name)}"
            for (row,) in c.execute(f"SELECT id FROM {table} WHERE is_sample").fetchall():
                try:
                    with c.transaction():
                        removed += c.execute(f"DELETE FROM {table} WHERE id = %s", (row,)).rowcount
                except blocked:
                    kept += 1
    return {"removed": removed, "kept": kept}
