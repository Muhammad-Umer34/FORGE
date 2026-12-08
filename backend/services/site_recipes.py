# D:\FYP\FORGE-1\backend\services\site_recipes.py
"""
The recipe engine (site manifest, Day 4): runs any recipe from a site's route list (agents/database_generator/recipes.py)
against that site's own contract. Table and column names come only from the contract and are quoted; everything the
visitor types goes in as a query parameter. The recipe is checked again on every call, so a stored recipe is never
trusted. Every miss (wrong code, wrong phone, nothing to change) gets the same plain answer.
"""
import re
from typing import Any

from agents.database_generator.compile import ident
from agents.database_generator.recipes import LIST_LIMIT, check_recipe
from backend.services.site_data import SiteDataError, Storage, _json, _site_tx, check_value, order_code

NOT_FOUND = "We could not find that. Please check what you typed."
ASK = "Please fill in everything that is asked and try again."


def _typed(table: dict, recipe: dict, payload: Any, storage: Storage) -> list[tuple[str, Any]]:
    """What the visitor typed -> [(column or "code", value to match)], or the plain 422."""
    if not isinstance(payload, dict):
        raise SiteDataError(422, ASK)
    cols, out = {c["name"]: c for c in table["columns"]}, []
    for name in recipe["inputs"]:
        raw = payload.get(name)
        if raw is None or str(raw).strip() == "":
            raise SiteDataError(422, ASK)
        if name == "code":
            code = re.sub(r"[^0-9a-f]", "", str(raw).lower())
            if not 6 <= len(code) <= 12:
                raise SiteDataError(422, ASK)
            out.append((name, code))
        elif cols[name]["type"] == "phone":
            digits = re.sub(r"\D", "", str(raw))
            if len(digits) < 7:
                raise SiteDataError(422, ASK)
            out.append((name, digits[-9:]))
        else:
            value = check_value(cols[name], raw, storage.tz)
            out.append((name, value.lower() if cols[name]["type"] == "email" else value))
    return out


def _where(table: dict, typed: list[tuple[str, Any]]) -> tuple[str, list]:
    cols, parts, params = {c["name"]: c for c in table["columns"]}, [], []
    for name, value in typed:
        if name == "code":
            parts.append("replace(id::text, '-', '') LIKE %s"); params.append(value + "%")
        elif cols[name]["type"] == "phone":
            parts.append(f"right(regexp_replace({ident(name)}, '\\D', '', 'g'), 9) = %s"); params.append(value)
        elif cols[name]["type"] == "email":
            parts.append(f"lower({ident(name)}) = %s"); params.append(value)
        else:
            parts.append(f"{ident(name)} = %s"); params.append(value)
    return " AND ".join(parts), params


def run(storage: Storage, route: dict, payload: Any, conn=None) -> dict:
    """Run one recipe route. Returns {"row": {...}} (find, set) or {"rows": [...]} (list)."""
    if check_recipe(storage.contract.get("tables", []), route) is not None:
        raise SiteDataError(404, "This site has no such call.")
    recipe, table = route["recipe"], storage.table(route["table"])
    typed = _typed(table, recipe, payload, storage)
    where, params = _where(table, typed)
    # "code" is worked out from the id, so it is not selected; the others are selected in the recipe's order
    returns = [n for n in recipe["returns"] if n != "code"]
    select = "id" + "".join(f", {ident(n)}" for n in returns)
    source = f"{ident(storage.schema)}.{ident(table['name'])}"

    def shaped(row: tuple) -> dict:
        values = iter(row[1:])
        return {n: (order_code(row[0]) if n == "code" else _json(next(values))) for n in recipe["returns"]}

    with _site_tx(storage, conn) as c:
        if recipe["op"] == "list":
            rows = c.execute(f"SELECT {select} FROM {source} WHERE {where} ORDER BY created_at DESC LIMIT {LIST_LIMIT}",
                             params).fetchall()
            return {"rows": [shaped(r) for r in rows]}
        change = recipe.get("set") or {}
        extra, extra_params = "", []
        if recipe["op"] == "set":
            extra, extra_params = f" AND {ident(change['column'])} = ANY(%s)", [change["when"]]
        found = c.execute(f"SELECT {select} FROM {source} WHERE {where}{extra} LIMIT 2 FOR UPDATE" if recipe["op"] == "set"
                          else f"SELECT {select} FROM {source} WHERE {where} LIMIT 2", params + extra_params).fetchall()
        if len(found) != 1:
            raise SiteDataError(404, NOT_FOUND)
        if recipe["op"] == "set":
            c.execute(f"UPDATE {source} SET {ident(change['column'])} = %s WHERE id = %s", [change["to"], found[0][0]])
            found = c.execute(f"SELECT {select} FROM {source} WHERE id = %s", [found[0][0]]).fetchall()
        return {"row": shaped(found[0])}
