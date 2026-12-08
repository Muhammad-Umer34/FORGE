"""
Recipes: a call a site may make that is described, not coded (Stage 1, general version).

A route-list entry of kind "recipe" carries a small recipe; one safe engine (backend/services/site_data.py,
`run_recipe`) runs any recipe. A tracking page, "cancel my booking" or "my bookings by phone" are recipes, so a new
request of that kind needs no new code. The engine builds its queries only from the site's contract and never runs
free-form SQL; this module says what a recipe may be (`problems`) and makes the common ones.

  {"op": "find" | "list" | "set",
   "table": "orders",
   "inputs": [{"name": "code", "match": "id_prefix"}, {"name": "phone", "match": "phone"}],   # all must match
   "returns": ["code", "status", "created_at"],       # non-personal columns, plus the virtual "code" and "created_at"
   "set": {"field": "status", "to": "Cancelled"},     # op "set" only: one field, one fixed value
   "limit": 10}                                       # op "list" only (at most 20)

Rules (a stranger must never be able to browse or guess): every input matches `id_prefix` or a column of the table;
at least one input matches a personal column (the phone or email the visitor gave); find and set need two or more
inputs; nothing personal is ever returned; `set` changes one choice column to one of its own options (the database's
status rules still decide whether that move is allowed).
"""
from typing import Any

OPS = ("find", "list", "set")
VIRTUAL = ("code", "created_at")
MAX_RETURNS = 12
MAX_LIST = 20


def _columns(table: dict) -> dict[str, dict]:
    return {c["name"]: c for c in table["columns"]}


def problems(recipe: Any, tables: list[dict]) -> list[str]:
    """Why this recipe may not run on this site's tables; empty when it is fine."""
    if not isinstance(recipe, dict) or recipe.get("op") not in OPS:
        return [f"op must be one of {', '.join(OPS)}"]
    table = next((t for t in tables if t["name"] == recipe.get("table")), None)
    if table is None or table["role"] != "submission":
        return ["table must be a table that visitors' own submissions are saved in"]
    cols = _columns(table)
    bad: list[str] = []
    inputs = recipe.get("inputs")
    if not isinstance(inputs, list) or not inputs or len(inputs) > 4:
        return ["inputs must be 1 to 4 things the visitor types"]
    names = [i.get("name") if isinstance(i, dict) else None for i in inputs]
    if len(set(names)) != len(names) or not all(isinstance(n, str) and n.isidentifier() for n in names):
        bad.append("input names must be different plain words")
    personal = False
    for i in inputs:
        match = i.get("match") if isinstance(i, dict) else None
        if match == "id_prefix":
            continue
        col = cols.get(match)
        if col is None or col["type"] in ("reference", "image", "long_text") or col.get("multiple"):
            bad.append(f"input {i.get('name')!r} matches {match!r}, which is not a column that can be matched")
        elif col.get("personal"):
            personal = True
    if not personal:
        bad.append("one input must match a personal column the visitor gave (phone or email)")
    if recipe["op"] in ("find", "set") and len(inputs) < 2:
        bad.append("find and set need two or more inputs")
    returns = recipe.get("returns", [])
    if not isinstance(returns, list) or len(returns) > MAX_RETURNS:
        bad.append(f"returns must be a list of at most {MAX_RETURNS} names")
    else:
        for name in returns:
            if name not in VIRTUAL and (name not in cols or cols[name].get("personal")
                                       or cols[name]["type"] in ("reference", "image") or cols[name].get("multiple")):
                bad.append(f"{name!r} cannot be returned (personal, a link, or not a column)")
    if recipe["op"] == "list" and not 1 <= recipe.get("limit", 10) <= MAX_LIST:
        bad.append(f"list limit must be 1 to {MAX_LIST}")
    if recipe["op"] == "set":
        change = recipe.get("set")
        col = cols.get(change.get("field")) if isinstance(change, dict) else None
        if col is None or col["type"] != "choice" or change.get("to") not in (col.get("options") or []):
            bad.append("set must change one choice column to one of its own options")
    return bad


def tracking(table: str, returns: tuple[str, ...] = ("code", "status", "created_at")) -> dict:
    """"Where is my order": the code from the confirmation plus the phone the visitor gave."""
    return {"op": "find", "table": table, "inputs": [{"name": "code", "match": "id_prefix"},
                                                       {"name": "phone", "match": "phone"}], "returns": list(returns)}


def cancel(table: str, to: str = "Cancelled") -> dict:
    """"Cancel my booking": the same two inputs, then one status change the database's own rules must allow."""
    return {**tracking(table, ("code", "status")), "op": "set", "set": {"field": "status", "to": to}}


def label_of(table: dict, name: str) -> str:
    """The words a visitor sees for an input or a returned field."""
    if name == "id_prefix" or name == "code":
        return "Your code"
    if name == "created_at":
        return "Sent on"
    col = _columns(table).get(name)
    return (col.get("label") or name.replace("_", " ").capitalize()) if col else name


def _plural(table: dict) -> str:
    return (table.get("label") or table["name"].replace("_", " ")).lower()


def _typed(table: dict, item: dict) -> str:
    if item["match"] == "id_prefix":
        return "the code they were given"
    col = _columns(table)[item["match"]]
    if col["type"] == "phone":
        return "the phone number they gave"
    if col["type"] == "email":
        return "the email they gave"
    return f"their {label_of(table, item['match']).lower()}"


def _shown(table: dict, names: list[str]) -> str:
    parts = ["when it was sent" if n == "created_at" else label_of(table, n).lower() for n in names if n != "code"]
    return ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1] if parts else "that it was found"


def describe(recipe: dict, tables: list[dict]) -> str:
    """The recipe in plain words, for the owner to confirm: what the visitor types and what happens."""
    table = next(t for t in tables if t["name"] == recipe["table"])
    typed = " and ".join(_typed(table, i) for i in recipe["inputs"])
    one = (table.get("label") or table["name"]).lower()
    one = one[:-1] if one.endswith("s") else one
    if recipe["op"] == "set":
        change = recipe["set"]
        return (f"Visitors type {typed}. If it matches their own {one}, they can change its "
                f"{label_of(table, change['field']).lower()} to {change['to']} (the usual rules still apply).")
    if recipe["op"] == "list":
        return f"Visitors type {typed} and see a list of all their {one}s, showing {_shown(table, recipe['returns'])}."
    return f"Visitors type {typed} and see {_shown(table, recipe['returns'])} of their {one}."


def view(recipe: dict, tables: list[dict]) -> dict:
    """What the generic page needs to draw the recipe: labelled inputs and results, and the one action of a set."""
    table = next(t for t in tables if t["name"] == recipe["table"])
    cols = _columns(table)
    out = {"op": recipe["op"],
           "inputs": [{"name": i["name"], "match": i["match"],
                       "label": label_of(table, "code" if i["match"] == "id_prefix" else i["match"]),
                       "kind": "phone" if i["match"] != "id_prefix" and cols[i["match"]]["type"] == "phone" else
                               ("email" if i["match"] != "id_prefix" and cols[i["match"]]["type"] == "email" else "text")}
                      for i in recipe["inputs"]],
           "returns": [{"name": n, "label": label_of(table, n),
                        "kind": "datetime" if n == "created_at" or (n in cols and cols[n]["type"] in ("datetime", "date", "time"))
                                else "text"} for n in recipe["returns"]]}
    if recipe["op"] == "set":
        out["set"] = {"field": recipe["set"]["field"], "to": recipe["set"]["to"]}
    status = cols.get("status")
    if "status" in recipe["returns"] and status:
        out["steps"] = [o for o in (status.get("options") or []) if o != "Cancelled"]
    return out
