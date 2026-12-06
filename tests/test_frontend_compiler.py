"""The frontend agent's compiler (D-240): an approved plan in, the site's files out. No model calls, no Node."""
import json
import re
import sys

import pytest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_planning import built_plan  # noqa: E402

from agents.frontend_generator import compile_site, input_summary  # noqa: E402
from agents.frontend_generator.photos import Dealer  # noqa: E402


def _files():
    brief, plan = built_plan()
    return brief, plan, compile_site(plan, brief.business_type, "req-1")


def test_the_same_plan_and_seed_give_the_same_files():
    brief, plan, files = _files()
    assert compile_site(plan, brief.business_type, "req-1") == files


def test_one_page_per_route_plus_the_site_files():
    _, plan, files = _files()
    for page in plan.pages:
        assert ("app/page.tsx" if page.route == "/" else f"app{page.route}/page.tsx") in files
    for path in ("app/layout.tsx", "app/globals.css", "app/not-found.tsx", "app/sitemap.ts", "app/robots.ts",
                 "content/site.json"):
        assert path in files


def test_texts_land_in_their_props_and_no_placeholder_is_left():
    brief, plan, _ = _files()
    for t in plan.texts:
        if t.section_id == "home.hero" and t.prop == "headline":
            t.text = "Welcome to {business_name}"
    files = compile_site(plan, brief.business_type, "req-1")
    assert '"headline": "Welcome to Your Hair Salon"' in files["app/page.tsx"] or \
        f'"headline": "Welcome to {plan.sample_content["business_name"]}"' in files["app/page.tsx"]
    for content in files.values():
        assert not re.search(r'"[^"\n]*\{[a-z_]+\}[^"\n]*"', content), "a placeholder was left in a text"


def test_list_items_get_ids_and_links_point_at_real_pages():
    _, plan, files = _files()
    home = files["app/page.tsx"]
    assert '"id": "services-1"' in home and '"id": "services-2"' in home
    routes = {p.route for p in plan.pages}
    for href in re.findall(r'"[a-zA-Z]*(?:Href|Link)": "([^"]+)"', "".join(files.values())):
        assert href in routes or href.startswith("#section-"), href


def test_layout_carries_the_direction_and_menu_pages_in_order():
    _, plan, files = _files()
    layout, d = files["app/layout.tsx"], plan.direction
    for attr, value in (("density", d.density), ("corners", d.corners), ("type", d.type_scale),
                        ("surfaces", d.surfaces), ("rhythm", d.rhythm), ("images", d.images),
                        ("headings", d.headings)):
        assert f'data-{attr}="{value}"' in layout
    menu = sorted((p for p in plan.pages if p.in_menu), key=lambda p: p.menu_order)
    positions = [layout.index(f'"href": "{p.route}"') for p in menu]
    assert positions == sorted(positions)


def test_theme_tokens_and_seo_metadata():
    _, plan, files = _files()
    css = files["app/globals.css"]
    for name, value in plan.theme["tokens"]["light"].items():
        assert f"--{name}: {value};" in css
    seo = {(t.section_id, t.prop): t.text for t in plan.texts}
    assert json.dumps(seo[("home.seo", "title")]) in files["app/page.tsx"]


def test_a_custom_part_becomes_its_fallback_section():
    _, _, files = _files()
    assert "<CtaBanner" in files["app/page.tsx"]


def test_photos_do_not_repeat_within_a_site():
    dealer = Dealer("food", "req-1")
    picks = [dealer.photo() for _ in range(5)]
    assert len(set(picks)) == len(picks) or all(p.startswith("data:image/svg") for p in picks)


def test_settings_are_shaped_to_their_type():
    from agents.frontend_generator.compiler import _setting
    assert _setting({"type": "2 | 3 | 4"}, "3") == 3                      # found live: the planner wrote "3"
    assert _setting({"type": "2 | 3 | 4"}, "7") is None                   # not allowed: the default applies
    assert _setting({"type": '"split" | "centred"'}, "split") == "split"
    assert _setting({"type": "boolean"}, "true") is True


def test_input_summary_lists_pages_sections_and_direction():
    brief, plan, _ = _files()
    s = input_summary(plan, brief.business_type)
    assert [p["route"] for p in s["pages"]] == [p.route for p in plan.pages]
    assert s["direction"]["hero_variant"] == plan.direction.hero_variant
    assert all(sec["component"] != "seo-head" for p in s["pages"] for sec in p["sections"])


def test_a_bakery_menu_orders_on_the_order_page():                     # H2, D-265 (Round 4)
    from test_planning import bakery_plan
    _, plan = bakery_plan()
    files = compile_site(plan, "bakery", "req_bakery")
    assert '"orderHref": "/order"' in files["app/menu/page.tsx"]
    assert '"primaryCtaHref": "/order"' in files["app/page.tsx"]          # was the contact page


def test_whatsapp_numbers_are_international():                           # H4, D-266 (Round 4)
    from agents.frontend_generator.compiler import whatsapp_number
    assert whatsapp_number("0300 1234567") == "923001234567"           # wa.me/0300... does not open a chat
    assert whatsapp_number("+92 300 1234567") == whatsapp_number("0092-300-1234567") == "923001234567"
    assert whatsapp_number("923001234567") == "923001234567"


def test_a_price_list_reads_the_owners_site_data_list():                  # H3, D-268 (Round 4)
    from agents.backend_generator.site_lists import owner_fields, site_lists
    from test_backend_agent import salon_plan
    plan = salon_plan()
    sid = next(s for s, t in site_lists(plan).items())
    page = compile_site(plan, "hair salon", "req_x")[_page_file(plan, sid)]
    assert 'export const dynamic = "force-dynamic"' in page and "export default async function Page()" in page
    assert f'await siteRows("{site_lists(plan)[sid]}")' in page and "={asItems(rows_" in page
    assert "services" not in {f.key for f in owner_fields(plan)}       # one list, kept in Site data


def _page_file(plan, section_id: str) -> str:
    route = next(p.route for p in plan.pages if section_id in p.section_ids)
    return "app/page.tsx" if route == "/" else f"app{route}/page.tsx"


def test_no_social_links_are_made_up_and_the_footer_draws_none_it_was_not_given():     # D-277 (friend test)
    brief, plan, _ = _files()
    files = compile_site(plan, brief.business_type, "req-1")
    everything = "".join(c for p, c in files.items() if p.startswith("app/"))
    assert "instagram.com/" not in everything and "facebook.com/" not in everything and '"socials"' not in everything
    footer = Path(__file__).resolve().parents[1] / "components" / "Footer.tsx"
    assert not re.search(r"github\.com|linkedin\.com|twitter\.com", footer.read_text(encoding="utf-8"), re.I)


def test_only_the_networks_the_owner_gave_reach_the_site():                          # D-277
    brief, plan, _ = _files()
    mine = {"social_handles": {"instagram": "https://instagram.com/tot.food"}}
    files = compile_site(plan, brief.business_type, "req-1", details=mine)
    everything = "".join(c for p, c in files.items() if p.startswith("app/"))
    assert "https://instagram.com/tot.food" in everything and "facebook.com" not in everything


# ---------------------------------------------------------------- the order cart (D-283)
def restaurant_plan():
    """A menu in Site data and an order form on the orders recipe: the case that gets the cart."""
    from test_planning import (CHOSEN, DataDesign, RecipeChoice, SiteDesign, _live_brief, _sections, built_plan, page)
    brief = _live_brief("restaurant", [("menu-catalog", "must"), ("order-request", "must")], ["home", "menu", "order"],
                        ["menu-catalog", "order-request"])
    site = SiteDesign(direction=CHOSEN, pages=[page("home", "/", "Home"), page("menu", "/menu", "Menu"),
                                               page("order", "/order", "Order")],
                      sections=_sections(("menu", "menu-catalog", "menu-catalog-grid"),
                                         ("order", "order-request", "order-request-form")))
    data = DataDesign(recipes=[RecipeChoice(pattern="orders", feature_ids=["order-request", "menu-catalog"])], routes=[])
    return built_plan(brief, site, data)[1]


def test_a_menu_and_an_order_form_get_the_cart():
    plan = restaurant_plan()
    files = compile_site(plan, "restaurant", "req_x")
    assert '<CartPanel cartKey={"forge-cart-your-restaurant"} orderHref={"/order"} />' in files["app/layout.tsx"]
    assert '"cartKey": "forge-cart-your-restaurant"' in files["app/menu/page.tsx"]
    order = files["app/order/page.tsx"]
    assert '"cart": {' in order and '"menuHref": "/menu"' in order and '"table": "order_items"' in order   # same rows as before
    assert "lib/forms.json" not in files or '"cart"' not in files["lib/forms.json"]       # the stored spec is unchanged


def test_each_site_has_its_own_cart_key():
    from agents.frontend_generator.compiler import Site
    plan = restaurant_plan()
    mine = Site(plan, "restaurant", "r1", details={"business_name": "TOT Cafe"}).cart["key"]
    other = Site(plan, "restaurant", "r2", details={"business_name": "Bakery Two"}).cart["key"]
    assert mine == "forge-cart-tot-cafe" and other == "forge-cart-bakery-two" and mine != other


def test_no_cart_without_both_an_order_form_and_a_menu_list():
    from agents.frontend_generator.compiler import Site
    from test_backend_agent import bakery_plan, salon_plan
    for plan in (bakery_plan(), salon_plan()):                  # an order form with no list / a price list with no order
        files = compile_site(plan, "bakery", "req_x")
        assert Site(plan, "bakery", "req_x").cart is None and "CartPanel" not in files["app/layout.tsx"]
        assert not any('"cart"' in text or "cartKey" in text for text in files.values())


def test_the_cart_arithmetic_handles_empty_carts_and_unpriced_items(tmp_path):
    """lib/cart.ts's pure helpers, run by Node (types stripped): no total for an empty cart or an item without a price."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = tmp_path / "t.mts"
    script.write_text('''import { priceOf, totalOf, money } from "%s"
const a = { id: "1", name: "Burger", price: "Rs. 1,250", quantity: 2 }
const b = { id: "2", name: "Water", quantity: 1 }
console.log(JSON.stringify([priceOf("Rs. 1,250"), priceOf("$18.50"), priceOf(""), priceOf(undefined),
  totalOf([]), totalOf([a]), totalOf([a, b]), money(2500)]))''' % (Path(__file__).parent.parent / "site_template" / "lib" / "cart.ts").as_uri())
    run = subprocess.run([node, "--experimental-strip-types", "--no-warnings", str(script)], capture_output=True, text=True,
                         cwd=Path(__file__).parent.parent / "site_template")
    assert run.returncode == 0, run.stderr[-500:]
    assert json.loads(run.stdout.strip().splitlines()[-1]) == [1250, 18.5, None, None, None, 2500, None, "Rs. 2,500"]


# ---------------------------------------------------------------- a customised (patched) library section (D-284)
def _variant_site():
    from test_patcher import MENU_PATCH
    from agents.frontend_generator.custom_writer import variant_part
    from agents.state import Customise, ExtraProp
    plan = restaurant_plan()
    menu = next(c for c in plan.components if c.component_id == "menu-catalog-grid")
    menu.customise = Customise(change="sizes", extra_props=[ExtraProp(name="sizes", type="string[]", sample=["S", "M", "L"])])
    part, files, why = variant_part(menu, MENU_PATCH)
    assert not why
    return plan, menu, part, files


def test_variant_keeps_live_list_and_cart_key():
    plan, menu, part, files = _variant_site()
    written = {menu.section_id: {"module": part.module, "export_name": part.export_name, "variant": True}}
    page = compile_site(plan, "restaurant", "req_x", written)["app/menu/page.tsx"]
    assert part.export_name in page and "asItems(rows_" in page and '"cartKey": "forge-cart-your-restaurant"' in page
    other = {menu.section_id: {**written[menu.section_id], "variant": False}}           # a showcase or custom part
    assert "asItems(" not in compile_site(plan, "restaurant", "req_x", other)["app/menu/page.tsx"]


def test_variant_extra_props_passed():
    plan, menu, part, _ = _variant_site()
    written = {menu.section_id: {"module": part.module, "export_name": part.export_name, "variant": True}}
    import re
    assert re.search(r'"sizes": \[\s*"S",\s*"M",\s*"L"\s*\]', compile_site(plan, "restaurant", "req_x", written)["app/menu/page.tsx"])
    assert '"sizes"' not in compile_site(plan, "restaurant", "req_x")["app/menu/page.tsx"]    # the library part gets none


def test_variant_dropped_uses_library_part():
    plan, menu, _, _ = _variant_site()
    page = compile_site(plan, "restaurant", "req_x", {})["app/menu/page.tsx"]
    assert "<MenuCatalogGrid " in page and "asItems(rows_" in page


# ---------------------------------------------------------------- shown visitor reviews (agent-plumbing Day 2, D-295)
def _plan_with_reviews():
    from agents.planning import data_patterns as dp
    from agents.state import PlannedComponent
    from test_backend_agent import salon_plan
    plan = salon_plan()
    entities, _ = dp.expand([{"pattern": "reviews", "feature_ids": ["testimonials"]}])
    plan.data_entities += entities
    plan.components.append(PlannedComponent(section_id="home.testimonials", page="home", order=5,
                                            feature_id="testimonials", component_id="testimonials"))
    next(p for p in plan.pages if p.route == "/").section_ids.append("home.testimonials")
    return plan


def test_testimonials_show_the_approved_reviews_and_keep_the_typed_list_as_a_fallback():
    from agents.backend_generator.site_lists import column_map, owner_fields, site_lists
    plan = _plan_with_reviews()
    assert site_lists(plan)["home.testimonials"] == "reviews"
    assert column_map(plan, "home.testimonials") == {"quote": ["comment", "long_text"], "author": ["name", "text"],
                                                     "rating": ["rating", "number"]}      # the role has no column
    page = compile_site(plan, "hair salon", "req_x")["app/page.tsx"]
    assert 'await siteRows("reviews")' in page and "items={asItems(rows_reviews" in page
    assert "testimonials" in {f.key for f in owner_fields(plan)} or "photos" in {f.key for f in owner_fields(plan)}
    assert site_lists(plan)["services.services-price-list"] == "services"              # the price list is unchanged


def test_without_a_reviews_table_testimonials_stay_the_typed_list():
    from agents.backend_generator.site_lists import site_lists
    plan = _plan_with_reviews()
    plan.data_entities = [e for e in plan.data_entities if e.name != "reviews"]
    assert "home.testimonials" not in site_lists(plan)


# ---------------------------------------------------------------- the review form is plumbing by code (agent-plumbing Day 4, D-297)
def _plan_with_review_form():
    from agents.planning import assemble
    plan = _plan_with_reviews()
    assemble.ensure_review_form(plan)
    assemble.complete_data(plan)
    return plan


def test_code_adds_the_review_form_next_to_testimonials_and_draws_it():
    plan = _plan_with_review_form()
    spec = next(s for s in plan.custom_specs if s.spec_id == "custom-review-form")
    assert spec.sends == ["name", "rating", "comment", "email"]
    page = next(p for p in plan.pages if "home.testimonials" in p.section_ids)
    assert page.section_ids.index("home.review-form") == page.section_ids.index("home.testimonials") + 1
    route = next(r for r in plan.api_routes if r.entity == "reviews" and r.method == "POST")
    assert route.path == "/api/data/reviews" and "home.review-form" in route.used_by
    files = compile_site(plan, "hair salon", "req_x")
    text = files["app/page.tsx"]
    assert "<DataForm" in text and '"table": "reviews"' in text and "Leave a review" in text
    assert "will appear on the site once the owner has approved it" in text
    assert "items={asItems(rows_reviews" in text                       # Testimonials shows the approved ones
    form = json.loads(files["lib/forms.json"])["reviews"] if "lib/forms.json" in files else None
    if form:
        assert [f["name"] for f in form["fields"]] == ["name", "rating", "comment", "email"]


def test_no_model_writes_the_review_form():
    from agents.frontend_generator.custom_writer import parts_to_write
    from agents.frontend_generator.compiler import Site
    plan = _plan_with_review_form()
    assert all(p.section_id != "home.review-form" for p in parts_to_write(plan, Site(plan, "hair salon", "req_x")))


def test_a_review_form_the_planner_already_placed_is_left_alone():
    from agents.planning import assemble
    plan = _plan_with_review_form()
    before = len(plan.custom_specs)
    assemble.ensure_review_form(plan)
    assert len(plan.custom_specs) == before


def test_the_form_has_a_hidden_trap_for_bots_and_the_server_drops_what_it_catches():
    root = Path(__file__).resolve().parents[1] / "site_template"
    assert 'name="website"' in (root / "components" / "DataForm.tsx").read_text(encoding="utf-8")
    assert "a bot" in (root / "app" / "api" / "data" / "[table]" / "route.ts").read_text(encoding="utf-8")
