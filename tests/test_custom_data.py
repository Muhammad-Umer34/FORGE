"""Plan A Phase 3 (D-403): custom parts read and send the business's data through @/lib/site-data only, with the
tables their plan gives them; the scan, the writer brief and integration check I9 hold them to it."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_backend_agent import salon_plan  # noqa: E402

from agents.frontend_generator import code_scan  # noqa: E402
from agents.frontend_generator.compiler import Site, compile_site  # noqa: E402
from agents.frontend_generator.custom_writer import DATA_MODULE, parts_to_write  # noqa: E402
from agents.integration.checks import run_checks  # noqa: E402
from agents.planning.assemble import custom_data, custom_file  # noqa: E402
from agents.state import ApiRoute, CustomComponentSpec, Need, PlannedComponent  # noqa: E402

SPEC = "custom-price-finder"


def data_plan(own_form=False, reads=("services",), sends="appointments"):
    """The salon plan plus a custom part on Services that shows the services list and books through its own form."""
    plan = salon_plan()
    file, export = custom_file(SPEC)
    plan.custom_specs.append(CustomComponentSpec(
        spec_id=SPEC, feature_id=SPEC, name="Price finder", page="services", purpose="Find a service by budget.",
        behaviour=["Shows services under the chosen budget"], needs=[Need(name="title", kind="copy", max_length=60)],
        sends=["client_name"] if sends else [], own_form=own_form, file=file, export_name=export))
    sid = "services.price-finder"
    plan.components.append(PlannedComponent(section_id=sid, page="services", order=9, role="custom", feature_id=SPEC,
                                            custom=True, custom_spec_id=SPEC))
    next(p for p in plan.pages if p.page_id == "services").section_ids.append(sid)
    for t in reads:
        plan.api_routes.append(ApiRoute(route_id=f"GET /api/data/{t}", method="GET", path=f"/api/data/{t}", entity=t,
                                        used_by=[sid]))
    if sends:
        next(r for r in plan.api_routes if r.method == "POST" and r.entity == sends).used_by.append(sid)
    custom_data(plan)
    return plan, sid


def _spec(plan):
    return next(s for s in plan.custom_specs if s.spec_id == SPEC)


def test_the_parts_data_comes_from_the_routes_that_serve_it():
    plan, _ = data_plan()
    spec = _spec(plan)
    assert spec.reads == ["services"] and spec.sends_to == "appointments" and spec.calls == []


def test_the_writer_gets_the_data_client_and_exact_tables():
    plan, sid = data_plan(own_form=True)
    part = next(p for p in parts_to_write(plan, Site(plan, "hair salon", "x")) if p.section_id == sid)
    assert part.data == {"list": ["services"], "send": ["appointments"], "call": []}
    assert DATA_MODULE in part.allowed_imports
    assert 'listRows("services")' in part.brief and 'submitRow("appointments"' in part.brief


def test_a_plain_sending_part_is_still_the_code_built_form():
    plan, sid = data_plan(own_form=False, reads=())
    assert all(p.section_id != sid for p in parts_to_write(plan, Site(plan, "hair salon", "x")))


def test_an_own_form_part_replaces_the_code_form_only_once_written():
    plan, sid = data_plan(own_form=True)
    spec = _spec(plan)
    written = {sid: {"module": "@/" + spec.file.removesuffix(".tsx"), "export_name": spec.export_name}}
    assert spec.export_name in compile_site(plan, "hair salon", "x", written)["app/services/page.tsx"]
    assert "<DataForm" in compile_site(plan, "hair salon", "x")["app/services/page.tsx"]


GOOD = '''"use client"
import { useEffect, useState } from "react"
import { listRows, submitRow, type Row } from "@/lib/site-data"
export function PriceFinder() {
  const [rows, setRows] = useState<Row[]>([])
  useEffect(() => { listRows("services").then(setRows) }, [])
  return <button type="button" onClick={() => submitRow("appointments", { client_name: "A" })}>{rows.length}</button>
}
'''


@pytest.mark.parametrize("bad, rule", [
    (GOOD.replace('listRows("services")', 'listRows("appointments")'), "not a table this part may use"),
    (GOOD.replace('listRows("services")', "listRows(name)"), "plain string"),
    (GOOD.replace("listRows, submitRow", "listRows as l, submitRow"), "rename"),
    (GOOD.replace('import { listRows, submitRow, type Row } from "@/lib/site-data"', 'import * as d from "@/lib/site-data"'),
     "named functions"),
    (GOOD + "const go = submitRow\n", "only be called directly"),
])
def test_the_scan_holds_a_part_to_its_tables(bad, rule):
    data = {"list": ["services"], "send": ["appointments"], "call": []}
    allowed = frozenset({DATA_MODULE})
    assert code_scan.scan_model_code(GOOD, "p.tsx", extra_imports=allowed, data=data) == []
    found = code_scan.scan_model_code(bad, "p.tsx", extra_imports=allowed, data=data)
    assert any(rule in v.rule for v in found), found


def test_a_part_without_data_may_not_import_the_client():
    found = code_scan.scan_model_code(GOOD, "p.tsx")
    assert any("not allowed" in v.rule for v in found)


def test_integration_check_i9_names_a_table_the_plan_did_not_give():
    plan, sid = data_plan(own_form=True)
    spec = _spec(plan)
    files = compile_site(plan, "hair salon", "x")
    files[spec.file] = GOOD
    ok = [c for c in run_checks(files, plan, {spec.file}) if c.id == "I9"]
    assert ok and all(c.ok for c in ok)
    files[spec.file] = GOOD.replace('listRows("services")', 'listRows("stylists")')
    assert any(not c.ok and "stylists" in c.message for c in run_checks(files, plan, {spec.file}) if c.id == "I9")


def test_plan_check_9_refuses_a_part_reading_what_visitors_send():
    from test_backend_agent import _live_brief
    from agents.catalogue import load_catalogue
    from agents.planning import checks
    from agents.retrieval.ranker import rank_and_retrieve_components
    from agents.state import Limits
    plan, _ = data_plan(reads=("appointments",))
    brief = _live_brief("hair salon", [("booking", "must"), ("services-price-list", "must")],
                        ["home", "booking", "services"], ["booking", "services-price-list"])
    issues = checks.run_checks(plan, brief, rank_and_retrieve_components(brief), load_catalogue(), Limits())
    assert any("reads 'appointments'" in i for i in issues), issues


# ---------------------------------------------------------------- any list can be shown (step 3)
def test_a_list_with_no_price_is_still_shown_live():
    from agents.backend_generator.site_lists import site_lists
    plan = salon_plan()
    services = next(e for e in plan.data_entities if e.name == "services")
    services.fields = [f for f in services.fields if f.type != "money"]
    services.feature_ids.append("services-price-list")           # the list that serves the price-list section
    assert "services" in site_lists(plan).values()


def test_list_columns_come_from_the_catalogue_file():
    from agents.backend_generator.site_lists import COLUMN_FOR
    assert COLUMN_FOR["imageUrl"] == ("photo", "image") and COLUMN_FOR["name"] == ("name", "title")


# ---------------------------------------------------------------- the model picks the recipe (step 4)
def test_every_recipe_can_be_offered_in_one_line():
    from agents.planning import data_patterns
    lines = {r: data_patterns.one_line(r) for r in data_patterns.load()}
    assert len(lines) >= 16 and all(line.startswith(f"{r}: ") for r, line in lines.items())
    assert "rental_items (catalogue)" in lines["rentals"]


# ---------------------------------------------------------------- fields and forms (step 5)
def _restaurant(options="yes", **data_extra):
    from test_planning import CHOSEN, DataDesign, RecipeChoice, SiteDesign, SwitchValue, _live_brief, _sections, built_plan, page
    brief = _live_brief("restaurant", [("menu-catalog", "must"), ("order-request", "must")], ["home", "menu", "order"],
                        ["menu-catalog", "order-request"])
    site = SiteDesign(direction=CHOSEN, pages=[page("home", "/", "Home"), page("menu", "/menu", "Menu"),
                                               page("order", "/order", "Order")],
                      sections=_sections(("menu", "menu-catalog", "menu-catalog-grid"),
                                         ("order", "order-request", "order-request-form")),
                      left_out_details=data_extra.pop("left_out", []))
    data = DataDesign(recipes=[RecipeChoice(pattern="orders", feature_ids=["order-request", "menu-catalog"],
                                            switches=[SwitchValue(switch="item_options", value=options)])],
                      routes=[], **data_extra)
    return built_plan(brief, site, data)


def test_sizes_reach_the_menu_and_the_order_line():
    _, plan = _restaurant()
    files = compile_site(plan, "restaurant", "req_x")
    assert '"options": [\n' in files["app/menu/page.tsx"] or '"options"' in files["app/menu/page.tsx"]   # column map
    form = next(iter(Site(plan, "restaurant", "x").forms.values()))
    assert any(f["name"] == "chosen_option" for f in form["items"]["fields"])
    assert "Sample options" not in files["app/menu/page.tsx"]                  # no made-up sizes on sample items


def test_a_standard_field_can_be_made_optional():
    from agents.planning.schemas import FieldRef
    _, plan = _restaurant(optional_fields=[FieldRef(entity="orders", field="phone")])
    phone = next(f for e in plan.data_entities if e.name == "orders" for f in e.fields if f.name == "phone")
    assert phone.required is False


def test_a_business_with_no_phone_is_never_asked_for_one_or_shown_a_sample():
    brief, plan = _restaurant(left_out=["phone", "whatsapp", "made_up"])
    assert plan.left_out_details == ["phone", "whatsapp"]
    assert all(f.key not in ("phone", "whatsapp") for f in plan.content_schema)
    from test_planning import _issues
    assert not [i for i in _issues(brief, plan) if i.startswith("6:")]
    assert Site(plan, "restaurant", "x").content({"name": "phone", "kind": "fact"}, "phone") is None


# ---------------------------------------------------------------- locale (step 7)
def test_a_uk_site_gets_pounds_its_dialling_code_language_and_this_year():
    from datetime import date
    from agents.frontend_generator.compiler import whatsapp_number
    from agents.state import SiteLocale
    _, plan = _restaurant()
    plan.locale = SiteLocale(country_code="44", currency="£", time_zone="Europe/London", language="en-GB")
    files = compile_site(plan, "cleaning", "x")
    assert '"currency": "£"' in files["lib/locale.ts"] and '"numberFormat": "en-GB"' in files["lib/locale.ts"]
    assert 'lang="en-GB"' in files["app/layout.tsx"] and f"© {date.today().year}" in "".join(files.values())
    assert "£ 1,000" in files["app/menu/page.tsx"] and "Rs." not in files["app/menu/page.tsx"]
    assert whatsapp_number("07700 900123", "44") == "447700900123"
    assert Site(plan, "cleaning", "x").content({"name": "mapEmbedUrl", "kind": "fact"}, "map").endswith("q=London&output=embed")


def test_a_brief_with_no_locale_keeps_the_home_market():
    from agents import site_locale
    _, plan = _restaurant()
    files = compile_site(plan, "restaurant", "x")
    assert '"currency": "Rs."' in files["lib/locale.ts"] and 'lang="en"' in files["app/layout.tsx"]
    assert site_locale.effective(plan.locale).time_zone == "Asia/Karachi"
