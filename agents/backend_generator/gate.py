# D:\FYP\FORGE-1\agents\backend_generator\gate.py
"""
The backend gate (D-247): before the site goes live, FORGE's real data service is tried on the site's own storage,
inside one transaction that is always rolled back:
- for every form: a valid submission (built from a sample row, moved a week on) is saved; the same without one
  required field, and with an unknown field, are refused with plain messages;
- for every public list: no personal field comes back;
- for every visitor call (track my order, cancel my booking, ...): two visitors, A and B, each send one; A's own
  details find A's record, B's details never reach A's record, and nothing personal comes back (D-334). No word
  list and no model: the probe is built from the call's own inputs and the table's columns.
A failure is a FORGE bug: every part of this is code-made.
"""
from datetime import date, datetime, time, timedelta

import logging

import psycopg

from agents.database_generator.seed import seed_rows
from agents.state import BuildPlan


logger = logging.getLogger(__name__)

def _json(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return value


def _fresh(kind: str, value):
    """A value of the same kind that no sample row holds."""
    if kind == "phone":
        return "+92 300 9876543"
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return value + 100000
    return f"{value}-2"


def sample_payload(spec: dict, rows: dict[str, list[dict]], plan: BuildPlan) -> dict:
    """A submission a visitor could send: a sample row's visitor fields, its times moved a week on so it does not
    clash with the sample bookings, a fresh email so a 'once per person' rule does not object, and a fresh value for
    any other field no two rows may share (D-483: a copied unique code was refused as "already registered")."""
    base = dict((rows.get(spec["table"]) or [{}])[-1])
    unique = {f.name for e in plan.data_entities if e.name == spec["table"] for f in e.fields if f.unique}
    out = {}
    for f in spec["fields"]:
        value = base.get(f["name"])
        if isinstance(value, (datetime, date)):
            value = value + timedelta(days=7)
        if f["kind"] == "email":
            value = "gate.check@example.com"
        elif f["name"] in unique:
            value = _fresh(f["kind"], value)
        if value is not None:
            out[f["name"]] = _json(value)
    if spec.get("items"):
        item_rows = rows.get(spec["items"]["table"]) or []
        out["items"] = [{f["name"]: _json(r[f["name"]]) for f in spec["items"]["fields"] if f["name"] in r}
                        for r in item_rows[:1]]
    return out


def _real_refs(payload: dict, spec: dict, site_data, storage, conn) -> dict:
    """A choice of a listed row (a cake, a stylist) uses a row the site's database really holds (D-476, acceptance
    U12): the sample rows FORGE makes for the check get new ids when stored, so their ids are not in the table."""
    ids: dict[str, list] = {}

    def first_id(table: str):
        if table not in ids:
            try:
                ids[table] = [r["id"] for r in site_data.list_public(storage, table, conn) if r.get("id")]
            except Exception as error:               # the save check below then reports the real problem
                logger.warning("backend gate: could not list %s: %s", table, error)
                ids[table] = []
        return _json(ids[table][0]) if ids[table] else None

    def fix(fields: list[dict], values: dict) -> dict:
        out = dict(values)
        for f in fields:
            target = (f.get("list") or {}).get("table")
            if f["kind"] == "reference" and target and (real := first_id(target)) is not None:
                out[f["name"]] = [real] if f.get("multiple") else str(real)
        return out

    out = fix(spec["fields"], payload)
    if spec.get("items") and out.get("items"):
        out["items"] = [fix(spec["items"]["fields"], item) for item in out["items"]]
    return out


def run_gate(storage, plan: BuildPlan, specs: dict[str, dict]) -> tuple[int, int, list[str]]:
    """(checks passed, checks run, what failed)."""
    from backend.services import site_data
    rows = seed_rows(plan.data_entities, storage.contract.get("time_zone") or "Asia/Karachi")
    checks: list[tuple[str, bool]] = []
    with site_data.pool().connection() as conn:
        with conn.transaction(force_rollback=True):
            for spec in {s["table"]: s for s in specs.values()}.values():
                payload = _real_refs(sample_payload(spec, rows, plan), spec, site_data, storage, conn)
                table = spec["table"]
                ok = _saved(site_data, storage, table, payload, conn)
                checks.append((f"{table}: a valid submission is saved"
                               + ("" if ok else f" (refused: {_WHY.pop(id(payload), 'no reason')})"), ok))
                required = next((f["name"] for f in spec["fields"] if f["required"] and f["name"] in payload), None)
                if required:
                    missing = {k: v for k, v in payload.items() if k != required}
                    checks.append((f"{table}: a missing '{required}' is refused",
                                   _refused(site_data, storage, table, missing, conn, required)))
                checks.append((f"{table}: an unknown field is refused",
                               _refused(site_data, storage, table, {**payload, "gate_unknown": "x"}, conn,
                                        "gate_unknown")))
            for e in plan.data_entities:
                if e.public_status:                                # shown reviews: only the allow-listed columns
                    listed = site_data.list_public(storage, e.name, conn)
                    checks.append((f"{e.name}: the public list holds only its allow-listed columns",
                                   all(set(r) <= {"id", *e.public_columns} for r in listed)))
                if e.role in ("catalogue", "setting"):
                    personal = {f.name for f in e.fields if f.personal}
                    listed = site_data.list_public(storage, e.name, conn)
                    checks.append((f"{e.name}: the public list holds no personal data",
                                   not any(personal & set(r) for r in listed)))
            checks += _isolation(site_data, storage, plan, specs, rows, conn)
    failures = [name for name, ok in checks if not ok]
    return len(checks) - len(failures), len(checks), failures


# Two made-up visitors. Only the personal values the calls match on differ; everything else is the sample row's.
_VISITOR = {"A": {"phone": "+92 300 1112223", "email": "gate.visitor.a@example.com"},
            "B": {"phone": "+92 321 4445556", "email": "gate.visitor.b@example.com"}}


def _as(who: str, kind: str, personal: bool, payload_value):
    """Visitor `who`'s value for one form field: their own phone or email; another personal field gets their letter
    added (so does a field no two rows may share), so A's and B's rows always differ; anything else is the sample row's."""
    if kind in _VISITOR[who]:
        return _VISITOR[who][kind]
    return f"{payload_value} {who}" if personal and isinstance(payload_value, str) else payload_value


def _isolation(site_data, storage, plan: BuildPlan, specs: dict[str, dict], rows: dict, conn) -> list[tuple[str, bool]]:
    """The two-visitor probe for every visitor call (D-334). A call whose records cannot be sent by a form of this
    site is not probed (nothing to seed it with); everything runs inside the gate's rolled-back transaction."""
    from agents.planning.site_calls import calls_for
    by_table = {s["table"]: s for s in specs.values()}
    out: list[tuple[str, bool]] = []
    for name, recipe in calls_for(plan).items():
        spec = by_table.get(recipe.get("table"))
        table = storage.table(recipe.get("table")) if spec else None
        if not spec or not table:
            continue
        cols = {c["name"]: c for c in table["columns"]}
        personal = {n for n, c in cols.items() if c.get("personal")}
        unique = {f.name for e in plan.data_entities if e.name == recipe.get("table") for f in e.fields if f.unique}
        kinds = {f["name"]: f["kind"] for f in spec["fields"]}
        base = sample_payload(spec, rows, plan)
        made: dict[str, dict] = {}
        with conn.transaction(force_rollback=True):
            try:
                for who in ("A", "B"):
                    payload = {k: _as(who, kinds.get(k, ""), k in personal or k in unique, v) for k, v in base.items()}
                    saved = site_data.submit(storage, recipe["table"], payload, conn)
                    made[who] = {"code": saved["code"], "payload": payload}
            except (site_data.SiteDataError, psycopg.Error):
                continue                                          # rules of the site refused the seed: not probed
            def typed(who: str, code_of: str) -> dict:
                out_ = {}
                for i in recipe["inputs"]:
                    out_[i["name"]] = (made[code_of]["code"] if i["match"] == "id_prefix"
                                       else str(made[who]["payload"].get(i["match"], "")))
                return out_

            def ask(payload: dict):
                try:
                    with conn.transaction(force_rollback=True):
                        return site_data.run_recipe(storage, recipe, payload, conn)
                except site_data.SiteDataError:
                    return None

            own, other = ask(typed("A", "A")), ask(typed("B", "A"))
            rows_of = lambda answer: (answer or {}).get("rows", [answer] if answer else [])   # noqa: E731
            a_code = made["A"]["code"]
            if recipe["op"] == "list":
                reached = len(rows_of(own)) >= 1
                # B types their own details: their list holds only their own record, never A's
                safe = len(rows_of(other)) <= 1 and not any(r.get("code") == a_code for r in rows_of(other))
            else:
                reached = own is not None
                safe = other is None                       # B's details with A's code: the same "not found" as any miss
            out.append((f"{name}: visitor A reaches their own record", reached))
            out.append((f"{name}: visitor B never reaches A's record", safe))
            out.append((f"{name}: nothing personal comes back",
                        not any(personal & set(r) for r in rows_of(own) + rows_of(other) if isinstance(r, dict))))
    return out


_WHY: dict[int, str] = {}       # id(payload) -> why its save was refused, for the failure line (D-474)


def _saved(site_data, storage, table, payload, conn) -> bool:
    try:
        with conn.transaction(force_rollback=True):
            site_data.submit(storage, table, payload, conn)
        return True
    except (site_data.SiteDataError, psycopg.Error) as error:
        field = getattr(error, "field", None)
        _WHY[id(payload)] = f"{type(error).__name__}{f' on {field}' if field else ''}: {str(error)[:200]}"
        logger.warning("Backend gate: %s refused %s: %s", table, sorted(payload), _WHY[id(payload)])
        return False


def _refused(site_data, storage, table, payload, conn, field) -> bool:
    try:
        with conn.transaction(force_rollback=True):
            site_data.submit(storage, table, payload, conn)
    except site_data.SiteDataError as error:
        return error.field == field and error.status == 422
    return False
