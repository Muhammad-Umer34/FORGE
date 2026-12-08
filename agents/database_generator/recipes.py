"""
Recipes: a call described as data (site manifest, Day 4). A route of kind "recipe" carries a small recipe, and one engine
(backend/services/site_recipes.py) runs any recipe against the site's own contract. A new kind of call ("track my order",
"cancel my booking", "my bookings by phone") is then a new recipe in that site's route list, not new code.

route = {"name", "kind": "recipe", "method": "POST", "table", "who": "visitor", "limit": "lookup"|"read", "recipe": {
    "op":      "find" (one row) | "list" (rows) | "set" (one field to a fixed value, on one row),
    "inputs":  what the visitor types: column names, and "code" (the short code of a row; find and set need it),
    "returns": the columns sent back (never a personal one; "code" and "created_at" are allowed),
    "set":     {"column", "to", "when": [the values the row must have now]}   (op "set" only)}}

A recipe can choose from these few operations but can never carry logic or SQL. Every recipe needs a visitor to type at
least one personal detail the owner has on file (the phone or email they gave), so it cannot be used to browse rows.
`check_recipe` is the one set of rules: the builder uses it before a recipe is stored, the engine again on every call.
"""
import re

from agents.database_generator.routes import _is_child

OPS = ("find", "list", "set")
NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
RESERVED = {"lookup", "availability"}              # URL words of older calls: a recipe never takes them
MATCHABLE = ("phone", "email", "text", "number", "date")
RETURNABLE_EXTRA = ("code", "created_at")
MAX_INPUTS, MAX_RETURNS, LIST_LIMIT = 3, 10, 50


def check_recipe(tables: list[dict], route: dict) -> str | None:
    """None when the recipe is allowed on this site's tables; otherwise the problem, in plain words."""
    recipe = route.get("recipe")
    if not NAME.match(str(route.get("name", ""))) or route["name"] in RESERVED:
        return "the route name is not allowed"
    if not isinstance(recipe, dict) or recipe.get("op") not in OPS:
        return f"the operation must be one of {', '.join(OPS)}"
    table = next((t for t in tables if t["name"] == route.get("table")), None)
    if not table or table["role"] != "submission" or _is_child(tables, table):
        return "a recipe works on a table visitors fill in (not an order's items)"
    cols = {c["name"]: c for c in table["columns"]}
    inputs, returns, op = recipe.get("inputs"), recipe.get("returns"), recipe["op"]
    if not (isinstance(inputs, list) and 1 <= len(inputs) <= MAX_INPUTS and len(set(inputs)) == len(inputs)):
        return f"inputs must be 1 to {MAX_INPUTS} different names"
    for name in inputs:
        if name != "code" and (name not in cols or cols[name]["type"] not in MATCHABLE):
            return f"'{name}' cannot be typed by a visitor to find a row"
    if not any(n != "code" and cols[n].get("personal") for n in inputs):
        return "a visitor must type a personal detail (the phone or email they gave)"
    if op in ("find", "set") and "code" not in inputs:
        return "finding or changing one row needs its code"
    if not (isinstance(returns, list) and 1 <= len(returns) <= MAX_RETURNS):
        return f"returns must list 1 to {MAX_RETURNS} columns"
    for name in returns:
        if name not in RETURNABLE_EXTRA and (name not in cols or cols[name].get("personal")
                                             or cols[name]["type"] in ("image", "reference")):
            return f"'{name}' cannot be sent back"
    if op == "set":
        change = recipe.get("set")
        col = cols.get((change or {}).get("column"))
        if not isinstance(change, dict) or not col or col["type"] != "choice" or col.get("multiple"):
            return "'set' must name a one-choice column"
        options, when = col.get("options") or [], change.get("when")
        if change.get("to") not in options or not (isinstance(when, list) and when and all(w in options for w in when)):
            return "'set' needs a value to set and the values the row must have now, all from the column's choices"
    elif "set" in recipe:
        return "only the 'set' operation may carry 'set'"
    return None


def recipe_route(contract: dict, name: str) -> dict | None:
    """The recipe route this site lists under that name; None when it has none or the recipe is not allowed."""
    from agents.database_generator.routes import routes_of
    route = next((r for r in routes_of(contract) if r.get("kind") == "recipe" and r.get("name") == name), None)
    return route if route and check_recipe(contract.get("tables", []), route) is None else None
