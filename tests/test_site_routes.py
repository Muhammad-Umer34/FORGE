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
            assert rt.allows(contract, "lookup", name) == _lookup_is_taken(storage, name), (pattern_id, switches, name)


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
    try:
        site_data.availability(storage, name, "2030-01-01", {}, conn=_NoDb())
    except SiteDataError as error:
        return error.message != "This form has no times to choose from."
    except _Reached:
        return True
    return True


def _lookup_is_taken(storage, name) -> bool:
    try:
        site_data.lookup(storage, name, {}, conn=_NoDb())
    except SiteDataError as error:
        return error.message != "This site has no way to check that."
    except _Reached:
        return True
    return True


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


def test_orders_and_bookings_can_be_tracked_but_lists_and_messages_cannot():
    orders = _contract("orders")
    assert rt.allows(orders, "lookup", "orders")
    assert not rt.allows(orders, "lookup", "order_items")      # an order's items are part of the order
    assert rt.allows(_salon(), "lookup", "appointments")
    assert not rt.allows(_salon(), "lookup", "stylists")       # a public list has no owner to check for


def test_a_lookup_needs_the_code_and_the_phone_before_it_touches_the_database():
    storage = Storage("p", "site_abc123", "role", _contract("orders"))
    for payload in ({}, {"code": "ABCDEF12"}, {"phone": "03001234567"}, {"code": "12", "phone": "03001234567"}, "x"):
        with pytest.raises(SiteDataError) as error:
            site_data.lookup(storage, "orders", payload, conn=_NoDb())
        assert error.value.status == 422


def test_the_lookup_route_is_listed_limited_and_refused_when_unlisted(monkeypatch):
    contract = {**_contract("orders"), "routes": []}
    res = _call(contract, "POST", "/api/site-data/orders/lookup", monkeypatch, json={"code": "ABCDEF12", "phone": "0300123456"})
    assert res.status_code == 404 and res.json()["message"] == "This site has no way to check that."
    monkeypatch.setattr(api, "lookup", lambda storage, table, payload: {"code": "ABCDEF12", "status": "New",
                                                                         "placed_at": "x", "steps": ["New"]})
    res = _call(_contract("orders"), "POST", "/api/site-data/orders/lookup", monkeypatch, json={})
    assert res.status_code == 200 and res.json()["status"] == "New"
