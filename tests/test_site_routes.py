"""The site's route list (Stage 1, Day 1): made from the contract by code, deny by default, and in step with what the
site data API accepts today, so a site that lists exactly these calls behaves as it always has. No database needed."""
import itertools

import pytest

from agents.database_generator import routes as rt
from agents.database_generator.compile import compile_schema
from agents.planning import data_patterns as dp
from backend.services import site_data
from backend.services.site_data import SiteDataError, Storage


def _combos(recipe):
    ids = [s["id"] for s in recipe["switches"]]
    for values in itertools.product(*[[o["value"] for o in s["options"]] for s in recipe["switches"]]):
        yield dict(zip(ids, values))


def _contract(pattern: str, switches: dict | None = None, names: dict | None = None) -> dict:
    entities, _ = dp.expand([{"pattern": pattern, "switches": switches or {}, "names": names or {}}])
    return compile_schema(entities, "site_abc123").schema_json


def _salon() -> dict:
    return _contract("appointments", names={"staff": "stylists"})


def test_contract_carries_a_route_list_with_known_kinds_only():
    contract = _salon()
    assert contract["routes"] == rt.build_routes(contract["tables"])
    assert {r["kind"] for r in contract["routes"]} <= set(rt.KINDS)
    names = [r["name"] for r in contract["routes"]]
    assert len(names) == len(set(names))                      # one name, one call
    assert {"submit_appointments", "times_appointments", "list_stylists", "photo", "upload"} <= set(names)


def test_deny_by_default():
    contract = _salon()
    assert rt.allows(contract, "submit", "appointments")
    assert not rt.allows(contract, "submit", "stylists")       # a public list is not a form
    assert not rt.allows(contract, "list", "appointments")     # visitor bookings are never listed
    assert not rt.allows(contract, "submit", "no_such_table")
    assert not rt.allows(contract, "drop_everything", None)


def test_a_site_built_before_the_list_gets_what_its_tables_give_it():
    old = {k: v for k, v in _salon().items() if k != "routes"}
    assert rt.routes_of(old) == rt.build_routes(old["tables"])
    assert rt.allows(old, "submit", "appointments")


def test_a_stored_list_wins_over_the_tables():
    contract = {**_salon(), "routes": [rt._entry("list", "stylists")]}
    assert rt.allows(contract, "list", "stylists")
    assert not rt.allows(contract, "submit", "appointments")


@pytest.mark.parametrize("pattern_id", sorted(dp.load()))
def test_the_list_matches_what_the_api_accepts_for_every_recipe(pattern_id):
    """For each table, 'listed' and 'the API does not answer 404' agree (a probe with an empty payload)."""
    for switches in _combos(dp.load()[pattern_id]):
        entities, _ = dp.expand([{"pattern": pattern_id, "switches": switches}])
        contract = compile_schema(entities, "site_abc123").schema_json
        storage = Storage("p", "site_abc123", "role", contract)
        for t in contract["tables"]:
            name = t["name"]
            assert rt.allows(contract, "submit", name) == _submit_is_taken(storage, name), (pattern_id, switches, name)
            assert rt.allows(contract, "list", name) == _list_is_taken(storage, name), (pattern_id, switches, name)
            assert rt.allows(contract, "times", name) == _times_is_taken(storage, name), (pattern_id, switches, name)


def _submit_is_taken(storage, name) -> bool:
    try:
        site_data.submit(storage, name, {}, conn=_NoDb())
    except SiteDataError as error:
        return error.message != "This site does not take that form."
    except _Reached:
        return True
    return True


def _list_is_taken(storage, name) -> bool:
    try:
        site_data.list_public(storage, name, conn=_NoDb())
    except SiteDataError as error:
        return error.message != "This site has no such list."
    except _Reached:
        return True
    return True


def _times_is_taken(storage, name) -> bool:
    for ask in (site_data.availability, site_data.free_slots):       # free times of a day, or the day's free slots
        try:
            ask(storage, name, "2030-01-01", {}, conn=_NoDb())
        except SiteDataError as error:
            if error.message != "This form has no times to choose from.":
                return True
        except _Reached:
            return True
        else:
            return True
    return False


class _Reached(Exception):
    """The API got past its own table checks and tried to use the database."""


class _NoDb:
    def __getattr__(self, _):
        raise _Reached


# ---- the API refuses what the site's own list does not name (Day 2), without a database --------------------------

import asyncio  # noqa: E402

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402

from backend.db.session import get_session  # noqa: E402
from backend.routes import site_data as api  # noqa: E402


def _call(contract: dict, method: str, path: str, monkeypatch, **kw) -> httpx.Response:
    async def storage(_session, _key):
        return Storage("p", "site_abc123", "role", contract)

    monkeypatch.setattr(api, "_storage", storage)
    monkeypatch.setattr(api, "_limited", lambda *a, **k: None)
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[get_session] = lambda: None

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            return await c.request(method, path, headers={"X-Forge-Site-Key": "k"}, **kw)
    return asyncio.run(go())


@pytest.mark.parametrize("method,path,message", [
    ("POST", "/api/site-data/stylists", "This site does not take that form."),
    ("GET", "/api/site-data/appointments", "This site has no such list."),
    ("GET", "/api/site-data/stylists/availability?date=2030-01-01", "This form has no times to choose from."),
    ("GET", "/api/site-data/photos/00000000-0000-0000-0000-000000000000", "Photo not found."),
    ("POST", "/api/site-data/visitor-files", "This site does not take photos."),
])
def test_a_call_not_in_the_sites_list_is_refused_with_a_plain_message(method, path, message, monkeypatch):
    contract = {**_salon(), "routes": []}                     # a site whose list names nothing
    kw = {"files": {"file": ("a.png", b"x", "image/png")}} if path.endswith("visitor-files") else (
        {"json": {}} if method == "POST" else {})
    res = _call(contract, method, path, monkeypatch, **kw)
    assert res.status_code == 404 and res.json()["message"] == message


def test_a_listed_call_gets_past_the_list(monkeypatch):
    """Past the list check the call reaches the old code (here it fails on the missing database, not with the list's
    404), so listing a call is what lets it through."""
    contract = _salon()
    res = _call(contract, "POST", "/api/site-data/stylists", monkeypatch, json={})
    assert res.status_code == 404 and res.json()["message"] == "This site does not take that form."   # not listed: stylists
    seen = []
    monkeypatch.setattr(api, "submit", lambda storage, table, payload: seen.append(table) or {"id": "1", "status": "New",
                                                                                                "message": None})
    res = _call(contract, "POST", "/api/site-data/appointments", monkeypatch, json={})
    assert res.status_code == 201 and seen == ["appointments"]


from agents.database_generator import recipes as rc  # noqa: E402


def test_a_site_has_only_the_recipes_its_owner_asked_for():
    assert not [r for r in _contract("orders")["routes"] if r["kind"] == "recipe"]    # none by default
    entities, _ = dp.expand([{"pattern": "orders"}])
    contract = compile_schema(entities, "site_abc123", recipes={"track_orders": rc.tracking("orders"),
                                                                 "cancel_orders": rc.cancel("orders")}).schema_json
    listed = {r["name"]: r for r in contract["routes"] if r["kind"] == "recipe"}
    assert set(listed) == {"track_orders", "cancel_orders"} and listed["track_orders"]["method"] == "POST"
    assert rt.recipe_named(contract, "track_orders") == rc.tracking("orders")
    assert rt.recipe_named(contract, "nothing_like_it") is None


@pytest.mark.parametrize("recipe", [
    {"op": "find", "table": "orders", "inputs": [{"name": "code", "match": "id_prefix"}], "returns": ["status"]},   # nothing personal to prove
    {"op": "list", "table": "orders", "inputs": [{"name": "notes", "match": "notes"}], "returns": ["status"]},      # notes are not personal: browsable
    {"op": "find", "table": "orders", "inputs": [{"name": "code", "match": "id_prefix"}, {"name": "phone", "match": "phone"}],
     "returns": ["phone"]},                                                                                          # personal field back
    {"op": "find", "table": "orders", "inputs": [{"name": "code", "match": "id_prefix"}, {"name": "phone", "match": "phone"}],
     "returns": ["status", "address"]},                                                                              # personal field back
    {"op": "set", "table": "orders", "inputs": [{"name": "code", "match": "id_prefix"}, {"name": "phone", "match": "phone"}],
     "set": {"field": "status", "to": "Deleted"}, "returns": []},                                                    # not an option
    {"op": "set", "table": "orders", "inputs": [{"name": "code", "match": "id_prefix"}, {"name": "phone", "match": "phone"}],
     "set": {"field": "customer_name", "to": "x"}, "returns": []},                                                   # not a choice column
    {"op": "find", "table": "order_items", "inputs": [{"name": "phone", "match": "phone"}, {"name": "c", "match": "id_prefix"}],
     "returns": []},                                                                                                 # no phone there
    {"op": "drop", "table": "orders", "inputs": [], "returns": []},
    {"op": "find", "table": "no_such", "inputs": [], "returns": []},
    "not a recipe",
])
def test_a_recipe_that_could_leak_or_cannot_run_is_refused(recipe):
    tables = _contract("orders")["tables"]
    assert rc.problems(recipe, tables), recipe
    entities, _ = dp.expand([{"pattern": "orders"}])
    contract = compile_schema(entities, "site_abc123", recipes={"bad": recipe} if isinstance(recipe, dict) else None).schema_json
    assert rt.recipe_named(contract, "bad") is None                       # never listed, and never run if stored by hand
    stored = {**contract, "routes": [{"name": "bad", "kind": "recipe", "method": "POST", "table": "orders",
                                      "who": "visitor", "limit": "recipe", "recipe": recipe}]}
    assert rt.recipe_named(stored, "bad") is None


def test_the_good_recipes_are_clean():
    for recipe in (rc.tracking("orders"), rc.cancel("orders")):
        assert rc.problems(recipe, _contract("orders")["tables"]) == []
    assert rc.problems({**rc.tracking("appointments"), "op": "list", "inputs": [{"name": "phone", "match": "phone"}]},
                       _salon()["tables"]) == []


def test_a_recipe_needs_the_inputs_before_it_touches_the_database():
    storage = Storage("p", "site_abc123", "role", _contract("orders"))
    for payload in ({}, {"code": "ABCDEF12"}, {"phone": "03001234567"}, {"code": "12", "phone": "03001234567"}, "x",
                    {"code": "ABCDEF12", "phone": "12"}):
        with pytest.raises(SiteDataError) as error:
            site_data.run_recipe(storage, rc.tracking("orders"), payload, conn=_NoDb())
        assert error.value.status == 422


def test_an_unrunnable_recipe_is_refused_even_if_it_reaches_the_engine():
    storage = Storage("p", "site_abc123", "role", _contract("orders"))
    with pytest.raises(SiteDataError) as error:
        site_data.run_recipe(storage, {**rc.tracking("orders"), "returns": ["phone"]}, {}, conn=_NoDb())
    assert error.value.status == 404


def test_the_call_route_runs_a_listed_recipe_and_refuses_the_rest(monkeypatch):
    entities, _ = dp.expand([{"pattern": "orders"}])
    listed = compile_schema(entities, "site_abc123", recipes={"track_orders": rc.tracking("orders")}).schema_json
    res = _call(_contract("orders"), "POST", "/api/site-data/call/track_orders", monkeypatch, json={})
    assert res.status_code == 404 and res.json()["message"] == "This site has no way to do that."
    monkeypatch.setattr(api, "run_recipe", lambda storage, recipe, payload: {"code": "ABCDEF12", "status": "New"})
    res = _call(listed, "POST", "/api/site-data/call/track_orders", monkeypatch, json={})
    assert res.status_code == 200 and res.json()["status"] == "New"
