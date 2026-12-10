"""
The site's route list (the "manifest", Stage 1): which calls one generated site may make to its data, by name.

Made by code from the site's contract, never by a model. Each entry is a call the site data API already handles
(D-247, D-268, D-270), so a site that lists exactly these behaves as it always has. Anything not listed is refused
(deny by default). A table's role and rules decide which calls it gets, with the same tests the API uses.

Entry: {"name", "kind", "method", "table" (or None), "who": "visitor", "limit": "write"|"read"|"upload"}.
Kinds: submit (save a form), list (a public list), times (free booking times), photo (an owner's item photo),
upload (a visitor's photo for a form), recipe (any other call, described by a small recipe: agents/database_generator/
recipes.py; "track my order" and "cancel my booking" are recipes). New kinds are added here and in the API handler together, as named, tested
code: a route list can choose a kind but can never carry logic.
"""
import re

from agents.database_generator.slots import slot_pick_contract

KINDS = ("submit", "list", "times", "taken", "photo", "upload", "recipe")
LIMITS = {"submit": "write", "list": "read", "times": "read", "taken": "read", "photo": "read", "upload": "upload",
          "recipe": "recipe"}


def _has(table: dict, column: str) -> bool:
    return any(c["name"] == column for c in table["columns"])


def _links_to(child: dict, parent: str) -> bool:
    return any(c["type"] == "reference" and c.get("reference") == parent and c["required"] for c in child["columns"])


def _is_child(tables: list[dict], table: dict) -> bool:
    """An order's items: sent inside the order, never saved on their own."""
    return not _has(table, "status") and any(
        _links_to(table, t["name"]) for t in tables if t["role"] == "submission" and t["name"] != table["name"])


def free_fields(table: dict) -> set[str]:
    """Link fields of a visitor form whose options can be taken: they are in a combination rule (data blocks)."""
    cols = {c["name"]: c for c in table["columns"]}
    return {n for r in table.get("rules", []) if r["kind"] == "unique_together"
            for n in r.get("params", {}).get("fields", []) if cols.get(n, {}).get("type") == "reference"}


def _entry(kind: str, table: str | None) -> dict:
    name = kind if table is None else f"{kind}_{table}"
    return {"name": name, "kind": kind, "method": "POST" if kind in ("submit", "upload", "recipe") else "GET",
            "table": table, "who": "visitor", "limit": LIMITS[kind]}


def build_routes(tables: list[dict], recipes: dict[str, dict] | None = None) -> list[dict]:
    """The calls a visitor's browser may make through the site, from the contract's tables, plus the site's recipes
    (name -> recipe). A recipe the tables cannot run (`problems`) is left out, so the list never holds one."""
    from agents.database_generator.recipes import problems
    out: list[dict] = []
    for t in tables:
        rules = {r["kind"] for r in t.get("rules", [])}
        if t["role"] == "submission" and not _is_child(tables, t):
            out.append(_entry("submit", t["name"]))
            if rules & {"no_overlap", "within_hours"} or slot_pick_contract(tables, t["name"]):
                out.append(_entry("times", t["name"]))
            if free_fields(t):
                out.append(_entry("taken", t["name"]))
        if t["role"] in ("catalogue", "setting") or (t["role"] == "submission" and t.get("public_status")):
            out.append(_entry("list", t["name"]))
    taken = {r["name"] for r in out} | {"photo", "upload"}
    for name, recipe in sorted((recipes or {}).items()):
        if re.fullmatch(r"[a-z][a-z0-9_]{0,40}", name) and name not in taken and not problems(recipe, tables):
            out.append({**_entry("recipe", recipe["table"]), "name": name, "recipe": recipe})
    return out + [_entry("photo", None), _entry("upload", None)]


def routes_of(contract: dict) -> list[dict]:
    """A stored contract's routes. A site built before this list existed has none: it gets what its tables give it
    today, so nothing that worked stops working."""
    stored = contract.get("routes")
    return stored if isinstance(stored, list) else build_routes(contract.get("tables", []))


def recipe_named(contract: dict, name: str) -> dict | None:
    """The recipe of a listed call, checked again against this site's tables; None when it is not listed or cannot
    run (a stored list is data: it is never trusted to be safe)."""
    from agents.database_generator.recipes import problems
    entry = next((r for r in routes_of(contract) if r["kind"] == "recipe" and r["name"] == name), None)
    recipe = entry.get("recipe") if entry else None
    return recipe if recipe and not problems(recipe, contract.get("tables", [])) else None


def allows(contract: dict, kind: str, table: str | None) -> bool:
    """Is this call in the site's own list? (Used by the API in Day 2.)"""
    return any(r["kind"] == kind and r["table"] == table for r in routes_of(contract))
