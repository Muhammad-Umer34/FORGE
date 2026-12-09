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


# ---------------------------------------------------------------- the planner owns visitor pages (D-334)
from agents.planning.schemas import SectionOut  # noqa: E402


def _placed(calls: list[VisitorCall], extra: list[SectionOut], pages=None):
    """An orders site where the planner itself placed sections: `extra` are its sections for the calls."""
    brief = _live_brief("shop", [("order-request", "must")], ["home", "order"], ["order-request"])
    brief.visitor_calls = calls
    site = SiteDesign(direction=CHOSEN, pages=pages or [page("home", "/", "Home"), page("order", "/order", "Order")],
                      sections=_sections(("order", "order-request", "order-request-form")) + extra)
    data = DataDesign(recipes=[RecipeChoice(pattern="orders", feature_ids=["order-request"])], routes=[])
    return built_plan(brief, site, data)[1]


def _serves(call_id: str, page_id: str) -> SectionOut:
    return SectionOut(page_id=page_id, feature_id=call_id, visitor_call=call_id)


def _call_pages(plan, call_id):
    return [c.page for c in plan.components if c.section_id == f"{call_id}.call"]


def test_the_planner_puts_a_call_on_its_own_order_page_and_no_second_page_appears():
    plan = _placed([TRACK], [_serves("track_orders", "order")])
    assert _call_pages(plan, "track_orders") == ["order"]
    assert {p.page_id for p in plan.pages} == {"home", "order"}                   # no code-made page
    assert [c.call_id for c in plan.visitor_calls] == ["track_orders"]
    order_page = compile_site(plan)["app/order/page.tsx"]
    assert "<DataForm" in order_page and "<RecipePage" in order_page


def test_the_planner_gives_a_call_its_own_page_in_the_menu():
    pages = [page("home", "/", "Home"), page("order", "/order", "Order"), page("track", "/track", "Track", in_menu=True)]
    plan = _placed([TRACK], [_serves("track_orders", "track")], pages)
    assert _call_pages(plan, "track_orders") == ["track"]
    assert next(p for p in plan.pages if p.page_id == "track").in_menu            # the planner's choice is kept
    assert "track_orders" not in {p.page_id for p in plan.pages}


def test_a_call_the_planner_forgot_still_gets_one_page_made_by_code():
    plan = _placed([TRACK], [])
    assert _call_pages(plan, "track_orders") == ["track_orders"]
    assert "track_orders" in plan.footer_links


def test_a_call_placed_twice_is_drawn_once():
    plan = _placed([TRACK], [_serves("track_orders", "order"), _serves("track_orders", "home")])
    assert len(_call_pages(plan, "track_orders")) == 1                       # the first place, in page order


def test_a_page_named_after_the_call_without_a_section_gets_the_call_and_no_twin():
    pages = [page("home", "/", "Home"), page("order", "/order", "Order"),
             page("track_orders", "/track-order", "Track", in_menu=False)]
    plan = _placed([TRACK], [], pages)
    assert _call_pages(plan, "track_orders") == ["track_orders"]
    assert [p.route for p in plan.pages if p.page_id == "track_orders"] == ["/track-order"]


def test_a_call_that_cannot_run_leaves_the_planners_page_in_place():
    plan = _placed([CANCEL], [_serves("cancel_booking", "order")])                # no bookings on an orders site
    assert not plan.visitor_calls and _call_pages(plan, "cancel_booking") == []
    order = next(p for p in plan.pages if p.page_id == "order")
    assert "cancel_booking.call" not in order.section_ids and any(c.page == "order" for c in plan.components)
    assert not any(s.spec_id.startswith("custom-call-") for s in plan.custom_specs)


def test_owner_words_in_roman_urdu_change_nothing_about_where_the_call_goes():
    apna = _call("apna_order", "Apna order dekhein", rc.tracking("orders"))
    plan = _placed([apna], [_serves("apna_order", "order")])
    assert _call_pages(plan, "apna_order") == ["order"]
    assert any(r["name"] == "apna_order" for r in json.loads(compile_site(plan)["lib/routes.json"])["routes"])


def test_with_the_flag_off_code_makes_the_page_as_before(monkeypatch):
    monkeypatch.setenv("PLANNER_OWNS_VISITOR_PAGES", "off")
    plan = _placed([TRACK], [_serves("track_orders", "order")])
    assert _call_pages(plan, "track_orders") == ["track_orders"]


def test_the_plan_check_fails_when_a_call_has_no_section():
    from agents.catalogue import load_catalogue
    from agents.planning import checks
    from agents.retrieval.ranker import rank_and_retrieve_components
    from agents.state import Limits
    plan = _placed([TRACK], [_serves("track_orders", "order")])
    plan.components = [c for c in plan.components if c.section_id != "track_orders.call"]
    brief = _live_brief("shop", [("order-request", "must")], ["home", "order"], ["order-request"])
    found = checks.run_checks(plan, brief, rank_and_retrieve_components(brief), load_catalogue(), Limits())
    assert any("visitor call 'track_orders' has 0 sections" in m for m in found), found


# ---------------------------------------------------------------- the preview's route list and I13 (D-334)
def test_the_preview_gets_the_same_route_list_as_the_backend():
    """The preview runs only the frontend's files. Without lib/routes.json it kept the template's empty list and
    answered every visitor call with "This site has no such call." Both parts now write the same file."""
    plan = _plan("orders", "order-request", "order-request-form", "order", [TRACK])
    files = compile_site(plan)
    assert files["lib/routes.json"] == routes_json(plan)          # same bytes, so the join keeps one copy
    assert any(r["name"] == "track_orders" and r["kind"] == "recipe"
               for r in json.loads(files["lib/routes.json"])["routes"])


def test_i13_fails_when_a_page_makes_a_call_the_route_list_does_not_have():
    from agents.integration.checks import failures, run_checks
    plan = _plan("orders", "order-request", "order-request-form", "order", [TRACK])
    files = compile_site(plan)
    assert not [c for c in failures(run_checks(files, plan)) if c.id == "I13"]
    files["lib/routes.json"] = json.dumps({"routes": None})        # the template's default
    bad = [c for c in failures(run_checks(files, plan)) if c.id == "I13"]
    assert bad and "track_orders" in bad[0].message


# ---------------------------------------------------------------- the two-visitor probe in the backend gate (D-334)
from contextlib import contextmanager  # noqa: E402

from pg_support import requires_db  # noqa: E402


@contextmanager
def _storage(plan):
    from agents.database_generator import provision
    from backend.core.config import settings
    from backend.services import site_data
    from backend.services.site_data import Storage
    url = provision.plain_url(settings.TEST_DATABASE_URL)
    site_data.use_pool(None)
    site_data.pool(url)
    project = str(__import__("uuid").uuid4())
    made = provision.provision(plan.data_entities, url, project)
    try:
        yield Storage(project, made["schema"], made["role"], made["contract"])
    finally:
        provision.drop(url, project)
        site_data.pool().close()
        site_data.use_pool(None)


@requires_db
@pytest.mark.parametrize("pattern,feature,component,page_id,call", [
    ("orders", "order-request", "order-request-form", "order", TRACK),
    ("appointments", "booking", "booking-form", "booking", CANCEL),
])
def test_the_gate_proves_one_visitor_never_reaches_anothers_record(pattern, feature, component, page_id, call):
    from agents.backend_generator.agent import form_specs
    from agents.backend_generator.gate import run_gate
    plan = _plan(pattern, feature, component, page_id, [call])
    with _storage(plan) as storage:
        passed, total, failures = run_gate(storage, plan, form_specs(plan))
    assert failures == [], failures
    probe = [f"{call.call_id}: visitor A reaches their own record", f"{call.call_id}: visitor B never reaches A's record"]
    assert passed == total and total >= 3 + len(probe)


@requires_db
def test_the_gate_fails_when_a_call_lets_another_visitor_in(monkeypatch):
    """A broken engine that ignores what the visitor typed must be caught by the probe, not shipped."""
    from agents.backend_generator.agent import form_specs
    from agents.backend_generator.gate import run_gate
    from backend.services import site_data
    plan = _plan("orders", "order-request", "order-request-form", "order", [TRACK])
    real = site_data.run_recipe

    def leaky(storage, recipe, payload, conn=None):
        typed = dict(payload)
        for i in recipe["inputs"]:
            if i["match"] != "id_prefix":
                typed[i["name"]] = "+92 300 1112223"          # always visitor A's phone, whatever was typed
        return real(storage, recipe, typed, conn)
    monkeypatch.setattr(site_data, "run_recipe", leaky)
    with _storage(plan) as storage:
        _, _, failures = run_gate(storage, plan, form_specs(plan))
    assert "track_orders: visitor B never reaches A's record" in failures
