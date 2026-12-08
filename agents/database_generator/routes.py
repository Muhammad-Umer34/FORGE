"""
The site's route list (the "manifest", Stage 1): which calls one generated site may make to its data, by name.

Made by code from the site's contract, never by a model. Each entry is a call the site data API already handles
(D-247, D-268, D-270), so a site that lists exactly these behaves as it always has. Anything not listed is refused
(deny by default). A table's role and rules decide which calls it gets, with the same tests the API uses.

Entry: {"name", "kind", "method", "table" (or None), "who": "visitor", "limit": "write"|"read"|"upload"}.
Kinds: submit (save a form), list (a public list), times (free booking times), photo (an owner's item photo),
upload (a visitor's photo for a form), lookup (a visitor checks the status of their own order or booking with the
code they were given and their phone number), recipe (a call described as data, see recipes.py: the route carries its own
recipe and limit, and one engine runs it). New kinds are added here and in the API handler together, as named, tested
code: a route list can choose a kind but can never carry logic.
"""

KINDS = ("submit", "list", "times", "photo", "upload", "lookup", "recipe")
LIMITS = {"submit": "write", "list": "read", "times": "read", "photo": "read", "upload": "upload", "lookup": "lookup"}


def _has(table: dict, column: str) -> bool:
    return any(c["name"] == column for c in table["columns"])


def _links_to(child: dict, parent: str) -> bool:
    return any(c["type"] == "reference" and c.get("reference") == parent and c["required"] for c in child["columns"])


def _is_child(tables: list[dict], table: dict) -> bool:
    """An order's items: sent inside the order, never saved on their own."""
    return not _has(table, "status") and any(
        _links_to(table, t["name"]) for t in tables if t["role"] == "submission" and t["name"] != table["name"])


def phone_column(table: dict) -> str | None:
    return next((c["name"] for c in table["columns"] if c["type"] == "phone"), None)


def can_lookup(table: dict) -> bool:
    """A table a visitor can track: it has a status the owner moves and the phone number the visitor gave."""
    return _has(table, "status") and phone_column(table) is not None


def _entry(kind: str, table: str | None) -> dict:
    name = kind if table is None else f"{kind}_{table}"
    return {"name": name, "kind": kind, "method": "POST" if kind in ("submit", "upload", "lookup") else "GET",
            "table": table, "who": "visitor", "limit": LIMITS[kind]}


def build_routes(tables: list[dict]) -> list[dict]:
    """The calls a visitor's browser may make through the site, from the contract's tables."""
    out: list[dict] = []
    for t in tables:
        rules = {r["kind"] for r in t.get("rules", [])}
        if t["role"] == "submission" and not _is_child(tables, t):
            out.append(_entry("submit", t["name"]))
            if rules & {"no_overlap", "within_hours"}:
                out.append(_entry("times", t["name"]))
            if can_lookup(t):
                out.append(_entry("lookup", t["name"]))
        if t["role"] in ("catalogue", "setting") or (t["role"] == "submission" and t.get("public_status")):
            out.append(_entry("list", t["name"]))
    return out + [_entry("photo", None), _entry("upload", None)]


def routes_of(contract: dict) -> list[dict]:
    """A stored contract's routes. A site built before this list existed has none: it gets what its tables give it
    today, so nothing that worked stops working."""
    stored = contract.get("routes")
    return stored if isinstance(stored, list) else build_routes(contract.get("tables", []))


def allows(contract: dict, kind: str, table: str | None) -> bool:
    """Is this call in the site's own list? (Used by the API in Day 2.)"""
    return any(r["kind"] == kind and r["table"] == table for r in routes_of(contract))
