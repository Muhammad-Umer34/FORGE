"""Recipes (site manifest, Day 4): a call described as data and run by one engine. "Track my order", "cancel my booking"
and "my bookings by phone" are three recipes on the same engine. The rules are checked without a database; the
engine runs on the real PostgreSQL of test_site_data.py."""
import asyncio
import copy

import httpx
import pytest
from fastapi import FastAPI

from agents.database_generator.compile import compile_schema
from agents.database_generator.recipes import check_recipe, recipe_route
from agents.planning import data_patterns as dp
from backend.routes import site_data as routes
from backend.services import site_data, site_recipes
from backend.services.site_data import SiteDataError, Storage
from pg_support import requires_db
from test_site_data import _booking, _slot, site  # noqa: F401  (the salon fixture and its helpers)


def _tables() -> list[dict]:
    entities, _ = dp.expand([{"pattern": "appointments", "names": {"staff": "stylists"}}, {"pattern": "orders"}])
    return compile_schema(entities, "site_abc123").schema_json["tables"]


def _route(name="track_booking", op="find", table="appointments", inputs=("code", "phone"),
           returns=("code", "status"), **extra):
    recipe = {"op": op, "inputs": list(inputs), "returns": list(returns), **extra}
    return {"name": name, "kind": "recipe", "method": "POST", "table": table, "who": "visitor",
            "limit": "read" if op == "list" else "lookup", "recipe": recipe}


CANCEL = {"column": "status", "to": "Cancelled", "when": ["New"]}
TRACK = _route()
BY_PHONE = _route("my_bookings", "list", inputs=("phone",), returns=("code", "start_at", "status"))
CANCEL_BOOKING = _route("cancel_booking", "set", returns=("code", "status"), set=CANCEL)


# ---------------------------------------------------------------- the rules (no database)
def test_the_three_example_recipes_are_allowed():
    for route in (TRACK, BY_PHONE, CANCEL_BOOKING):
        assert check_recipe(_tables(), route) is None


@pytest.mark.parametrize("route,why", [
    (_route(returns=("code", "phone")), "cannot be sent back"),                   # a personal field never comes back
    (_route(returns=("client_name",)), "cannot be sent back"),
    (_route(inputs=("code",)), "personal detail"),                                 # a code alone could be guessed
    (_route(op="list", inputs=("status",)), "cannot be typed"),                    # nothing personal, not matchable
    (_route(inputs=("phone",)), "needs its code"),                                 # one row is found by its code
    (_route(op="set", set=CANCEL | {"to": "Gone"}), "all from the column's choices"),
    (_route(op="set", set={"column": "phone", "to": "x", "when": ["y"]}), "one-choice column"),
    (_route(op="set"), "one-choice column"),                                        # 'set' without what to set
    (_route(table="order_items"), "table visitors fill in"),                        # an order's items are not a table
    (_route(table="stylists"), "table visitors fill in"),                           # an owner's list is not either
    (_route(table="nope"), "table visitors fill in"),
    (_route(op="drop"), "operation"),
    (_route(name="lookup"), "route name"),                                          # kept for the older call's address
    (_route(name="Bad Name"), "route name"),
    (_route(op="find", set=CANCEL), "only the 'set' operation"),
    (_route(returns=()), "returns must list"),
])
def test_a_recipe_that_could_leak_or_guess_is_refused(route, why):
    assert why in (check_recipe(_tables(), route) or "")


def test_a_stored_recipe_that_is_not_allowed_is_not_served():
    contract = {"tables": _tables(), "routes": [_route(returns=("code", "phone")), CANCEL_BOOKING]}
    assert recipe_route(contract, "track_booking") is None            # listed, but it would leak: refused
    assert recipe_route(contract, "cancel_booking")["recipe"]["op"] == "set"
    assert recipe_route(contract, "nothing_like_it") is None          # not listed: refused


# ---------------------------------------------------------------- the engine (real database)
def _with(storage: Storage, *recipes: dict) -> Storage:
    contract = copy.deepcopy(storage.contract)
    contract["routes"] = list(contract.get("routes") or []) + list(recipes)
    return Storage(storage.project_id, storage.schema, storage.role, contract)


@requires_db
def test_track_a_booking_with_the_code_and_the_phone_and_nothing_more(site):
    s = _with(site["storage"], TRACK)
    saved = site_data.submit(site["storage"], "appointments", _booking(site["storage"], start_at=_slot(9, 10), phone="0300 5550001"))
    found = site_recipes.run(s, TRACK, {"code": saved["code"].lower(), "phone": "+92 300 5550001"})
    assert found == {"row": {"code": saved["code"], "status": "New"}}          # only what the recipe names
    for wrong in ({"code": saved["code"], "phone": "0311 0000000"}, {"code": "ffffffff", "phone": "0300 5550001"}):
        with pytest.raises(SiteDataError) as refused:
            site_recipes.run(s, TRACK, wrong)
        assert refused.value.status == 404 and refused.value.message == site_recipes.NOT_FOUND   # every miss reads the same
    with pytest.raises(SiteDataError) as short:
        site_recipes.run(s, TRACK, {"code": "ab", "phone": "0300 5550001"})
    assert short.value.status == 422


@requires_db
def test_my_bookings_by_phone_lists_only_that_phones_rows(site):
    s = _with(site["storage"], BY_PHONE)
    a = site_data.submit(site["storage"], "appointments", _booking(site["storage"], start_at=_slot(10, 10), phone="0300 5550002"))
    site_data.submit(site["storage"], "appointments", _booking(site["storage"], start_at=_slot(10, 12), phone="0300 5550003"))
    rows = site_recipes.run(s, BY_PHONE, {"phone": "0300 5550002"})["rows"]
    assert [r["code"] for r in rows] == [a["code"]] and set(rows[0]) == {"code", "start_at", "status"}
    assert site_recipes.run(s, BY_PHONE, {"phone": "0300 5559999"}) == {"rows": []}


@requires_db
def test_cancel_my_booking_changes_one_field_once_and_only_for_the_right_phone(site):
    st = site["storage"]
    s = _with(st, CANCEL_BOOKING, TRACK)
    saved = site_data.submit(st, "appointments", _booking(st, start_at=_slot(11, 10), phone="0300 5550004"))
    with pytest.raises(SiteDataError):                                         # someone else's phone: nothing changes
        site_recipes.run(s, CANCEL_BOOKING, {"code": saved["code"], "phone": "0300 5559999"})
    assert site_recipes.run(s, TRACK, {"code": saved["code"], "phone": "0300 5550004"})["row"]["status"] == "New"
    done = site_recipes.run(s, CANCEL_BOOKING, {"code": saved["code"], "phone": "0300 5550004"})
    assert done == {"row": {"code": saved["code"], "status": "Cancelled"}}
    with pytest.raises(SiteDataError) as again:                                # it is not 'New' any more: nothing to change
        site_recipes.run(s, CANCEL_BOOKING, {"code": saved["code"], "phone": "0300 5550004"})
    assert again.value.status == 404


@requires_db
def test_the_engine_rechecks_the_recipe_on_every_call(site):
    leaky = _route(returns=("code", "phone"))
    with pytest.raises(SiteDataError) as refused:
        site_recipes.run(_with(site["storage"], leaky), leaky, {"code": "abcdef12", "phone": "0300 5550001"})
    assert refused.value.status == 404


@requires_db
def test_the_recipe_address_serves_only_recipes_the_site_lists(site, monkeypatch):
    s = _with(site["storage"], TRACK)
    saved = site_data.submit(site["storage"], "appointments", _booking(site["storage"], start_at=_slot(12, 10), phone="0300 5550005"))

    async def storage(_session, _key):
        return s
    monkeypatch.setattr(routes, "_storage", storage)
    routes._hits.clear()

    async def scenario():
        app = FastAPI()
        app.include_router(routes.router)
        app.dependency_overrides[routes.get_session] = lambda: None
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            ok = await client.post("/api/site-data/recipe/track_booking", headers={"X-Forge-Site-Key": "k"},
                                   json={"code": saved["code"], "phone": "0300 5550005"})
            unlisted = await client.post("/api/site-data/recipe/cancel_booking", headers={"X-Forge-Site-Key": "k"},
                                         json={"code": saved["code"], "phone": "0300 5550005"})
            miss = await client.post("/api/site-data/recipe/track_booking", headers={"X-Forge-Site-Key": "k"},
                                     json={"code": saved["code"], "phone": "0311 0000000"})
        return ok, unlisted, miss
    ok, unlisted, miss = asyncio.run(scenario())
    assert ok.status_code == 200 and ok.json() == {"ok": True, "row": {"code": saved["code"], "status": "New"}}
    assert unlisted.status_code == 404 and miss.status_code == 404


# ---------------------------------------------------------------- recipes live in the table's data design
def _entities(**recipe_for):
    entities, _ = dp.expand([{"pattern": "appointments", "names": {"staff": "stylists"}}, {"pattern": "orders"}])
    for e in entities:
        e.recipes = recipe_for.get(e.name, [])
    return entities


def _as_recipe(route):
    return {"name": route["name"], **route["recipe"]}


def test_a_tables_recipes_become_routes_in_the_sites_contract():
    contract = compile_schema(_entities(appointments=[_as_recipe(TRACK), _as_recipe(CANCEL_BOOKING)]), "site_abc123").schema_json
    named = {r["name"]: r for r in contract["routes"] if r["kind"] == "recipe"}
    assert set(named) == {"track_booking", "cancel_booking"}
    assert named["cancel_booking"]["table"] == "appointments" and named["cancel_booking"]["recipe"]["op"] == "set"
    assert any(r["kind"] == "submit" for r in contract["routes"])             # the built-in calls are still there
    assert recipe_route(contract, "track_booking") is not None


def test_a_recipe_that_breaks_the_rules_stops_the_build_instead_of_being_dropped():
    from agents.database_generator.compile import UnsafeName
    leaky = _as_recipe(_route(returns=("code", "phone")))
    with pytest.raises(UnsafeName, match="cannot be sent back"):
        compile_schema(_entities(appointments=[leaky]), "site_abc123")
    twice = _as_recipe(TRACK)
    with pytest.raises(UnsafeName, match="used twice"):
        compile_schema(_entities(appointments=[twice], orders=[{**twice, "inputs": ["code", "phone"]}]), "site_abc123")


def test_the_sites_own_routes_file_carries_the_recipe_inputs():
    import json
    from agents.backend_generator.agent import routes_json
    from agents.state import BuildPlan
    plan = BuildPlan(data_entities=_entities(appointments=[_as_recipe(TRACK)]))
    shipped = {r["name"]: r for r in json.loads(routes_json(plan))["routes"]}
    assert shipped["track_booking"]["recipe"]["inputs"] == ["code", "phone"]


# ---------------------------------------------------------------- the planner proposes calls from the owner's words
def _plan(calls=()):
    from agents.planning import calls as planner_calls
    from agents.state import BuildPlan
    plan = BuildPlan(data_entities=_entities())
    planner_calls.apply(plan, [planner_calls.CallOut(**c) for c in calls])
    return plan


def _find(plan, name):
    return next((r for e in plan.data_entities for r in e.recipes if r["name"] == name), None)


def test_a_table_with_status_and_phone_gets_a_tracking_call_by_default():
    plan = _plan()
    tracked = [e.name for e in plan.data_entities if any(r["op"] == "find" for r in e.recipes)]
    assert tracked and all(_find(plan, f"track_{n}") for n in tracked)
    compile_schema(plan.data_entities, "site_abc123")                          # and the build accepts them


@pytest.mark.parametrize("ask", [
    dict(entity="appointments", name="my_bookings", label="See my bookings", op="list", inputs=["phone"], returns=["code", "status"]),
    dict(entity="appointments", name="cancel_it", label="Cancel", op="set", inputs=["code", "phone"], returns=["status"],
         set_column="status", set_to="Cancelled", set_when=["New", "Confirmed"]),
    dict(entity="orders", name="where_is_my_cake", label="Where is my cake", op="find", inputs=["code", "phone"], returns=["status"]),
])
def test_different_owner_requests_become_different_calls_without_new_code(ask):
    plan = _plan([ask])
    assert _find(plan, ask["name"]) and not plan.not_built


def test_a_proposed_call_that_breaks_the_rules_is_listed_as_not_built_and_the_plan_still_builds():
    plan = _plan([dict(entity="appointments", name="leaky", label="Show my details", op="list", inputs=["phone"],
                       returns=["phone", "status"]),
                  dict(entity="nowhere", name="x", label="Something", op="list", inputs=["phone"], returns=["status"])])
    assert _find(plan, "leaky") is None
    assert [n.asked for n in plan.not_built] == ["Show my details", "Something"]
    compile_schema(plan.data_entities, "site_abc123")


def test_the_owner_can_remove_a_call_on_the_plan_screen_and_it_stays_removed():
    from agents.planning import data_edits as de
    plan = _plan()
    name = next(r["name"] for e in plan.data_entities for r in e.recipes)
    owner = next(e.name for e in plan.data_entities if e.recipes)
    base = [e.model_dump(mode="json") for e in plan.data_entities]
    edits = [{"op": "remove_call", "entity": owner, "field": name}]
    entities, kept = de.replay(base, edits, limits=None)
    assert kept == edits and not any(r["name"] == name for e in entities for r in e.recipes)
    assert all(c["name"] != name for v in de.view(entities) for c in v["calls"])
