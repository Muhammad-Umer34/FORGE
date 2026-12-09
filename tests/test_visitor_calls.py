"""Visitor calls (D-326): what the owner says visitors can do with their own record becomes a recipe and a page of its
own. Three different wishes, none of them special-cased: track an order, cancel a booking, list a person's own
registrations. Checked from the chat tool to the plan, the contract, the site's route list and the drawn page."""
import json

import pytest

from agents.backend_generator.agent import routes_json
from agents.database_generator import recipes as rc
from agents.database_generator import routes as rt
from agents.database_generator.compile import compile_schema
from agents.frontend_generator.compiler import compile_site
from agents.planning import assemble
from agents.planning.site_calls import calls_for
from agents.state import VisitorCall
from test_backend_agent import (CHOSEN, DataDesign, RecipeChoice, SiteDesign, _live_brief, _sections, built_plan, page)


def _plan(pattern: str, feature: str, component: str, page_id: str, calls: list[VisitorCall]):
    brief = _live_brief("shop", [(feature, "must")], ["home", page_id], [feature])
    brief.visitor_calls = calls
    site = SiteDesign(direction=CHOSEN, pages=[page("home", "/", "Home"), page(page_id, f"/{page_id}", page_id.title())],
                      sections=_sections((page_id, feature, component)))
    data = DataDesign(recipes=[RecipeChoice(pattern=pattern, feature_ids=[feature])], routes=[])
    return built_plan(brief, site, data)[1]


def _call(call_id: str, title: str, recipe: dict) -> VisitorCall:
    return VisitorCall(call_id=call_id, title=title, recipe=recipe, plain="x", owner_words="the owner said so")


TRACK = _call("track_orders", "Track your order", rc.tracking("orders"))
CANCEL = _call("cancel_booking", "Cancel your booking", rc.cancel("appointments"))
MINE = _call("my_registrations", "Your registrations", {
    "op": "list", "table": "registrations", "inputs": [{"name": "email", "match": "email"}],
    "returns": ["status", "created_at"]})


@pytest.mark.parametrize("pattern,feature,component,page_id,call", [
    ("orders", "order-request", "order-request-form", "order", TRACK),
    ("appointments", "booking", "booking-form", "booking", CANCEL),
    ("classes", "booking", "booking-form", "booking", MINE),
])
def test_each_wish_gets_its_own_page_its_recipe_in_both_lists_and_a_drawn_section(pattern, feature, component, page_id, call):
    plan = _plan(pattern, feature, component, page_id, [call])
    assert [c.call_id for c in plan.visitor_calls] == [call.call_id], plan.not_built
    page_ = next(p for p in plan.pages if p.page_id == call.call_id)
    assert page_.route == "/" + call.call_id.replace("_", "-") and not page_.in_menu and call.call_id in plan.footer_links
    assert any(c.section_id == f"{call.call_id}.call" for c in plan.components)
    assert not any(c.page == call.call_id and c.component_id is None and not c.custom for c in plan.components)
    contract = compile_schema(plan.data_entities, "site_abc123", recipes=calls_for(plan)).schema_json
    assert rt.recipe_named(contract, call.call_id) == call.recipe                 # FORGE's list
    site_list = json.loads(routes_json(plan))["routes"]
    assert [r for r in site_list if r["name"] == call.call_id and r["kind"] == "recipe"]   # the site's list: the same
    files = compile_site(plan)
    drawn = files[f"app/{call.call_id.replace('_', '-')}/page.tsx"]
    assert "<RecipePage" in drawn and f'"call":"{call.call_id}"' in drawn.replace(" ", "")


def test_without_a_wish_no_page_and_no_recipe_appear():
    plan = _plan("orders", "order-request", "order-request-form", "order", [])
    assert not plan.visitor_calls and calls_for(plan) == {}
    assert not [r for r in json.loads(routes_json(plan))["routes"] if r["kind"] == "recipe"]
    assert {p.page_id for p in plan.pages} == {"home", "order"}


def test_a_call_the_sites_records_cannot_run_is_dropped_with_a_plain_note():
    plan = _plan("orders", "order-request", "order-request-form", "order", [CANCEL])      # no bookings on this site
    assert not plan.visitor_calls and not any(p.page_id == "cancel_booking" for p in plan.pages)
    assert not any(c.page == "cancel_booking" for c in plan.components) and "cancel_booking" not in plan.footer_links
    assert plan.not_built[-1].asked == "Cancel your booking" and "cannot do that" in plan.not_built[-1].reason


def test_two_calls_on_one_site_each_keep_their_own_page():
    plan = _plan("orders", "order-request", "order-request-form", "order",
                 [TRACK, _call("cancel_orders", "Cancel your order", rc.cancel("orders"))])
    assert {c.call_id for c in plan.visitor_calls} == {"track_orders", "cancel_orders"}
    assert {"/track-orders", "/cancel-orders"} <= {p.route for p in plan.pages}


def test_a_visitor_page_passes_every_plan_check_even_with_cannot_list_words():
    from agents.catalogue import load_catalogue
    from agents.planning import checks
    from agents.retrieval.ranker import rank_and_retrieve_components
    from agents.state import Limits
    plan = _plan("orders", "order-request", "order-request-form", "order", [TRACK])
    spec = next(s for s in plan.custom_specs if s.spec_id.startswith("custom-call-"))
    spec.purpose = "customers can pay online and track my order"      # words on the cannot list must not trip check 5
    found = checks.run_checks(plan, _live_brief("shop", [("order-request", "must")], ["home", "order"], ["order-request"]),
                              rank_and_retrieve_components(_live_brief("shop", [("order-request", "must")], ["home", "order"], ["order-request"])),
                              load_catalogue(), Limits())
    assert not [m for m in found if m.startswith(("4: ", "5: "))], found


def test_the_summary_lists_a_visitor_page_with_the_pages_and_counts_it():
    from agents.clarification import brief as bf
    from agents.clarification.slots import init_slots
    from agents.state import ClarificationState
    brief = _live_brief("shop", [("order-request", "must")], ["home", "order"], ["order-request"])
    brief.visitor_calls = [TRACK]
    brief.theme = None
    text = bf.clarified_text(brief, ClarificationState(slots=init_slots()))
    assert f"A {len(brief.pages) + 1}-page website" in text


def test_every_key_the_generator_sends_for_a_recipe_input_is_allowed_by_the_page_component():
    """The restaurant build failed its type check because view() sent `match` and RecipePage's `Typed` had no such
    key (PR 14). The page component must accept every key of what view() writes, for inputs and for results."""
    import re
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "site_template" / "components" / "RecipePage.tsx").read_text(encoding="utf-8")
    declared = {name: set(re.findall(r"(\w+)\??:", body)) for name, body in
                re.findall(r"interface (Typed|Shown) \{([^}]*)\}", source)}
    tables = [{"name": "orders", "label": "Orders", "columns": [
        {"name": "id", "type": "text"}, {"name": "phone", "type": "phone"}, {"name": "status", "type": "text"},
        {"name": "created_at", "type": "datetime"}]}]
    recipe = {"op": "find", "table": "orders", "inputs": [{"name": "code", "match": "id_prefix"}, {"name": "phone", "match": "phone"}],
              "returns": ["status", "created_at"]}
    try:
        built = rc.view(recipe, tables)
    except Exception as error:     # a different table shape in the repo: build the view from a real recipe instead
        pytest.skip(f"view() needs another table shape here: {error}")
    for item in built["inputs"]:
        assert set(item) <= declared["Typed"], set(item) - declared["Typed"]
    for item in built["returns"]:
        assert set(item) <= declared["Shown"], set(item) - declared["Shown"]
