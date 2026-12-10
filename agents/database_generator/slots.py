"""A form where the visitor picks one of a list's rows by day (a time slot, a class date, a table) is found from the
data's own rules, never from a name: a link field that sits inside an "only one per ..." rule and points at a list
that has a date or time. Used by the planner (entities), the route list and the site API (the stored contract)."""
from __future__ import annotations

TIMES = ("datetime", "date")


def _pick(columns: dict[str, dict[str, tuple[str, str | None]]], unique: list[list[str]], table: str,
          lists: set[str]) -> dict | None:
    """columns: table -> {column: (type, referenced table)}; unique: the field lists of `table`'s one-per rules;
    lists: the tables the owner manages (a pick-list is never another visitor submission, like an order)."""
    mine = columns.get(table, {})
    for fields in unique:
        for f in fields:
            kind, target = mine.get(f, (None, None))
            if kind != "reference" or target not in lists:
                continue
            times = [c for c, (t, _) in columns[target].items() if t in TIMES]
            if times:
                others = list(dict.fromkeys(x for u in unique if f in u for x in u if x != f))
                return {"field": f, "target": target, "start": times[0],
                        "end": times[1] if len(times) > 1 and columns[target][times[1]][0] == columns[target][times[0]][0]
                        else None, "others": others}
    return None


def slot_pick_contract(tables: list[dict], table: str) -> dict | None:
    """From a stored contract (db/schema.json): the table's own unique_together rules decide."""
    columns = {t["name"]: {c["name"]: (c["type"], c.get("reference")) for c in t["columns"]} for t in tables}
    mine = next((t for t in tables if t["name"] == table), None)
    if not mine or mine.get("role") != "submission":
        return None
    unique = [r["params"]["fields"] for r in mine.get("rules", []) if r["kind"] == "unique_together"
              and (r.get("params") or {}).get("fields")]
    return _pick(columns, unique, table, {t["name"] for t in tables if t["role"] != "submission"})


def slot_pick_entities(entities: list, name: str) -> dict | None:
    """The same, from the plan's record types."""
    columns = {e.name: {f.name: (f.type, f.reference) for f in e.fields} for e in entities}
    e = next((x for x in entities if x.name == name), None)
    if not e or e.role != "submission":
        return None
    unique = [r.params["fields"] for r in e.rules if r.enabled and r.kind == "unique_together" and r.params.get("fields")]
    return _pick(columns, unique, name, {x.name for x in entities if x.role != "submission"})
