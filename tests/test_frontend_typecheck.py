"""Every catalogue component, given props by the frontend compiler, passes the TypeScript check (D-240). Slow: it
runs the real build worker, so it needs site_template/node_modules (`npm install` there once)."""
import re

import pytest

from agents import build_worker
from agents.frontend_generator import compile_site
from agents.planning.content_schema import derive_content_schema, load_needs, sample_content
from agents.state import BuildPlan, Customise, DesignDirection, PlannedComponent, PlannedPage

pytestmark = pytest.mark.skipif(not (build_worker.TEMPLATE / "node_modules" / "next").is_dir(),
                                reason="site_template packages not installed")
SITE_WIDE = {"navbar", "footer", "not-found-page", "whatsapp-button", "cookie-notice", "back-to-top",
             "announcement-bar", "lead-capture-popup"}


def every_component_plan() -> BuildPlan:
    """One page holding every catalogue component, the way the planner would place them."""
    ids = sorted(c for c, e in load_needs().items() if isinstance(e, dict) and e.get("in_catalogue", True))
    needs = load_needs()
    # Settings as the planner writes them: strings, even where the type is a number or boolean (found live: "3").
    settings = {c: {n["name"]: str(re.findall(r'"([^"]+)"|(\d+)', n["type"])[0][0] or
                                   re.findall(r'"([^"]+)"|(\d+)', n["type"])[0][1])
                    for n in needs[c]["needs"] if n["kind"] == "setting" and "|" in n.get("type", "")}
                for c in ids}
    comps = [PlannedComponent(section_id=f"{'all' if c in SITE_WIDE else 'home'}.{c}", component_id=c,
                              page="all" if c in SITE_WIDE else "home", order=i, settings=settings[c],
                              role="layout" if c in SITE_WIDE else "feature") for i, c in enumerate(ids)]
    schema = derive_content_schema(comps, {})
    page = PlannedPage(page_id="home", route="/", title="Home",
                       section_ids=[c.section_id for c in comps if c.page == "home"])
    contact = PlannedPage(page_id="contact", route="/contact", title="Contact", menu_order=1)
    return BuildPlan(pages=[page, contact], footer_links=["home", "contact"], components=comps,
                     content_schema=schema, sample_content=sample_content(schema, "bakery"),
                     direction=DesignDirection(chosen=True))


def test_every_component_type_checks_with_compiled_props():
    files = compile_site(every_component_plan(), "bakery", "typecheck")
    result = build_worker.build(files, build_id="test-every-component")
    typecheck = result.steps[0]
    assert typecheck.ok, "\n".join(f"{i.file}:{i.line} {i.message}" for i in typecheck.issues[:40]) or typecheck.output


def test_a_restaurant_with_the_order_cart_type_checks():                       # D-283
    from test_frontend_compiler import restaurant_plan
    files = compile_site(restaurant_plan(), "restaurant", "typecheck-cart")
    assert "CartPanel" in files["app/layout.tsx"]
    typecheck = build_worker.build(files, build_id="test-order-cart").steps[0]
    assert typecheck.ok, "\n".join(f"{i.file}:{i.line} {i.message}" for i in typecheck.issues[:40]) or typecheck.output


def test_a_customised_menu_type_checks_and_builds():                                                          # D-284
    from test_frontend_compiler import _variant_site
    plan, menu, part, part_files = _variant_site()
    written = {menu.section_id: {"module": part.module, "export_name": part.export_name, "variant": True}}
    files = {**compile_site(plan, "restaurant", "typecheck-variant", written), **part_files}
    result = build_worker.build(files, build_id="test-customised-menu")
    failed = next((s for s in result.steps if not s.ok), None)
    assert failed is None, "\n".join(f"{i.file}:{i.line} {i.message}" for i in failed.issues[:40]) or failed.output


def test_four_unplanned_requests_type_check_and_build_together():                                              # D-285
    from agents.frontend_generator.custom_writer import variant_part
    from test_variant_writer import UNPLANNED
    plan = every_component_plan()
    by_id = {c.component_id: c for c in plan.components}
    written, part_files = {}, {}
    for text, (component, extra, reply) in UNPLANNED.items():
        c = by_id[component]
        c.customise = Customise(change=text, extra_props=extra)
        part, files, why = variant_part(c, reply)
        assert part, why
        written[c.section_id] = {"module": part.module, "export_name": part.export_name, "variant": True}
        part_files.update(files)
    files = {**compile_site(plan, "bakery", "typecheck-four", written), **part_files}
    result = build_worker.build(files, build_id="test-four-unplanned")
    failed = next((s for s in result.steps if not s.ok), None)
    assert failed is None, "\n".join(f"{i.file}:{i.line} {i.message}" for i in failed.issues[:40]) or failed.output


def test_a_site_with_shown_reviews_and_the_review_form_type_checks_and_builds():          # agent-plumbing Day 4
    from test_frontend_compiler import _plan_with_review_form
    plan = _plan_with_review_form()
    files = compile_site(plan, "hair salon", "typecheck-reviews")
    assert "Leave a review" in files["app/page.tsx"] and "DataForm" in files["app/page.tsx"]
    result = build_worker.build(files, build_id="test-reviews")
    failed = next((s for s in result.steps if not s.ok), None)
    assert failed is None, f"{failed.name}: " + "\n".join(f"{i.file}:{i.line} {i.message}" for i in failed.issues[:40])
