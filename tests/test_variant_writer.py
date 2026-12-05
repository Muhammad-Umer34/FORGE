"""The model step of a customised component (D-285) with fake model answers: no model call, no cost. Covers a good
patch, a refused patch that is corrected, anchors that are missing or repeated, a patch that is too big, forbidden code,
the model giving up, the spending limit, a build error fixed by a patch-style fix round, the fall back to the library
component, and four requests nobody planned (dark-mode switch, sold-out ribbon, sale countdown, WhatsApp per product)."""
import pytest

from agents.build_worker import BuildResult, Issue, Step
from agents.frontend_generator import gate, patcher, variant_writer
from agents.frontend_generator.custom_writer import Part, variant_job, variant_part
from agents.frontend_generator.variant_writer import write_variant
from agents.gateway import BudgetExceededError, CallUsage
from agents.state import BuildPlan, Customise, DesignDirection, ExtraProp, PlannedComponent
from test_patcher import MENU_PATCH, menu_section

PLAN = BuildPlan(direction=DesignDirection(chosen=True))


class FakeModel:
    """Answers in turn; remembers what it was asked."""
    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    def __call__(self, task, system, user, budget=None):
        self.asked.append((task, system, user))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply, CallUsage(calls=1, cost_usd=0.01)


def write(section, *replies):
    model = FakeModel(*replies)
    out = write_variant(section, PLAN, {}, 1.0, call=model)
    return out, model


def test_a_good_patch_is_applied_with_one_call():
    (part, files, why, usages), model = write(menu_section(), MENU_PATCH)
    assert part and why == "" and len(model.asked) == 1 and len(usages) == 1
    assert model.asked[0][0] == "frontend_variant"
    assert "show sizes next to the price" in model.asked[0][2] and "export function VariantMenuMenuCatalog" in model.asked[0][2]
    assert "sizes.join" in files[part.file]


def test_a_refused_patch_is_corrected_on_the_next_call():
    bad = MENU_PATCH.replace("{item.price}", "{item.cost}")
    (part, _, _, usages), model = write(menu_section(), bad, MENU_PATCH)
    assert part and len(model.asked) == 2
    assert "Your last patch was refused" in model.asked[1][2] and "was not found" in model.asked[1][2]


def test_an_anchor_that_appears_twice_is_refused_then_gives_up_after_three_tries():
    prepared = variant_job(menu_section())[0]
    twice = next(ln for ln in prepared.split("\n") if len(ln.strip()) > 15 and prepared.count(ln) > 1)
    reply = f"<<<<<<< INSERT_AFTER\n{twice}\n=======\n// x\n>>>>>>> END"
    (part, _, why, usages), model = write(menu_section(), reply, reply, reply)
    assert part is None and "more than once" in why and len(model.asked) == 3 and len(usages) == 3


def test_a_patch_that_is_too_big_is_refused():
    many = "\n".join(f"      <p>line {i}</p>" for i in range(200))
    reply = f"<<<<<<< INSERT_AFTER\n                        {{item.price}}\n=======\n{many}\n>>>>>>> END"
    (part, _, why, _), _ = write(menu_section(), reply, reply, reply)
    assert part is None and why.startswith("too_big")


def test_forbidden_code_in_added_lines_is_refused():
    evil = MENU_PATCH.replace("{sizes.join(\" / \")}", "{eval(sizes.join(\"\"))}")
    (part, _, why, _), _ = write(menu_section(), evil, evil, evil)
    assert part is None and "eval" in why


def test_the_model_can_say_it_cannot_and_the_library_part_stays():
    (part, _, why, usages), model = write(menu_section(), "CANNOT: this needs a new table")
    assert part is None and why.startswith("CANNOT:") and len(model.asked) == 1 and len(usages) == 1


def test_the_spending_limit_and_a_failed_call_keep_the_library_part():
    (part, _, why, _), _ = write(menu_section(), BudgetExceededError("cap"))
    assert part is None and "spending limit" in why
    (part, _, why, _), _ = write(menu_section(), RuntimeError("boom"))
    assert part is None and "the model call failed" in why


def test_a_section_without_a_library_component_is_not_customised():
    plain = PlannedComponent(section_id="x.y", page="x", custom=True, customise=Customise(change="c"))
    assert write_variant(plain, PLAN, {}, 1.0, call=FakeModel())[2].startswith("a customised section needs")


# ---------------------------------------------------------------- a build error fixed by a patch-style fix round
BASE = ("export function Card() {\n  return (\n    <section className=\"bg-muted\">\n"
        + "".join(f"      <p>row {i}</p>\n" for i in range(30)) + "      {stmps}\n    </section>\n  )\n}\n")
VARIANT = Part("home.card", "variant", "Card (customised)", "components/custom/card/card.tsx", "Card", "",
               brief="show the stamps", max_rounds=2, base=BASE)


def _build(files, build_id=None):
    code = files.get(VARIANT.file, "")
    if "stmps" in code:
        return BuildResult(False, [Step("typecheck", False, 1.0, [Issue(VARIANT.file, 1, 1, "Cannot find name 'stmps'.", "TS2304")])], 1.0)
    return BuildResult(True, [Step("typecheck", True, 1.0), Step("build", True, 1.0)], 2.0)


def test_variant_fix_round_is_patch(monkeypatch):
    asked = []

    def fake(task, system, user, budget=None):
        asked.append((task, system, user))
        return "<<<<<<< SEARCH\n{stmps}\n=======\n{3}\n>>>>>>> REPLACE", CallUsage(calls=1)
    monkeypatch.setattr(gate, "call_text", fake)
    monkeypatch.setattr(gate, "call_files", lambda *a, **k: pytest.fail("a variant fix must not ask for whole files"))
    res = gate.run_gate(lambda written: {"app/page.tsx": "x"}, {VARIANT.section_id: VARIANT},
                        {VARIANT.section_id: {VARIANT.file: BASE}}, 1.0, lambda m: None, build=_build)
    assert res.ok and res.rounds == 1 and "{3}" in res.files[VARIANT.file]
    task, system, user = asked[0]
    assert task == "frontend_fix" and "PATCH BLOCKS ONLY" in system and "Cannot find name 'stmps'" in user
    assert "Return every file" not in user


def test_a_variant_fix_that_is_not_a_patch_is_thrown_away_and_the_library_part_returns(monkeypatch):
    monkeypatch.setattr(gate, "call_text", lambda *a, **k: ("export function Card() { return <p/> }", CallUsage(calls=1)))
    lines = []
    res = gate.run_gate(lambda written: {"app/page.tsx": "x"}, {VARIANT.section_id: VARIANT},
                        {VARIANT.section_id: {VARIANT.file: BASE}}, 1.0, lines.append, build=_build)
    assert res.ok and VARIANT.section_id not in res.written and res.rounds == 2      # 2 rounds, then the standard part
    assert any("the standard part" in ln for ln in lines)


# ---------------------------------------------------------------- four requests nobody planned (recorded answers)
DARK_MODE = """<<<<<<< INSERT_AFTER
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false)
=======
  const [dark, setDark] = useState(false)
  const toggleDark = () => {
    const next = !dark
    setDark(next)
    document.documentElement.classList.toggle("dark", next)
  }
>>>>>>> END
<<<<<<< INSERT_AFTER
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
=======
        <button type="button" onClick={toggleDark} aria-pressed={dark}
          className="rounded-md border border-border px-3 py-1 text-sm text-foreground">
          {dark ? "Light mode" : "Dark mode"}
        </button>
>>>>>>> END"""

SOLD_OUT = """<<<<<<< SEARCH
  className,
}: ProductCardGridProps) {
=======
  className,
  soldOut = [],
}: ProductCardGridProps) {
>>>>>>> REPLACE
<<<<<<< SEARCH
                    {product.badge && (
=======
                    {soldOut.includes(product.name) && (
                      <div className="absolute right-0 top-4 bg-foreground px-3 py-1 text-xs font-semibold text-background">
                        Sold out
                      </div>
                    )}
                    {product.badge && (
>>>>>>> REPLACE"""

COUNTDOWN = """<<<<<<< SEARCH
import React from "react"
=======
import React, { useEffect, useState } from "react"
>>>>>>> REPLACE
<<<<<<< SEARCH
  className,
}: CtaBannerProps) {
  const band = variant === "band"
=======
  className,
  saleEnds = "",
}: CtaBannerProps) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const left = saleEnds ? Math.max(0, new Date(saleEnds).getTime() - now) : 0
  const band = variant === "band"
>>>>>>> REPLACE
<<<<<<< INSERT_AFTER
              {headline}
            </h2>
=======
            {left > 0 && (
              <p className="text-lg font-semibold text-primary">
                Sale ends in {Math.floor(left / 3600000)}h {Math.floor(left / 60000) % 60}m {Math.floor(left / 1000) % 60}s
              </p>
            )}
>>>>>>> END"""

WHATSAPP = """<<<<<<< SEARCH
  cartKey,
  className,
}: MenuCatalogGridProps) {
=======
  cartKey,
  className,
  whatsapp = "",
}: MenuCatalogGridProps) {
>>>>>>> REPLACE
<<<<<<< INSERT_AFTER
                        {item.price}
                      </span>
=======
                      {whatsapp && (
                        <a href={`https://wa.me/${whatsapp}?text=${encodeURIComponent(item.name)}`}
                           className="text-xs font-medium text-primary hover:underline">
                          Ask on WhatsApp
                        </a>
                      )}
>>>>>>> END"""

UNPLANNED = {                         # request -> (library component, extra props, the recorded answer)
    "a dark-mode switch in the header": ("navbar", [], DARK_MODE),
    "a sold-out ribbon on products": ("product-card-grid", [ExtraProp(name="soldOut", type="string[]", sample=["Tea"])], SOLD_OUT),
    "a countdown to the end of a sale": ("cta-banner", [ExtraProp(name="saleEnds", type="string", sample="2027-01-01T00:00:00Z")], COUNTDOWN),
    "a WhatsApp button on each menu item": ("menu-catalog-grid", [ExtraProp(name="whatsapp", type="string", sample="923001234567")], WHATSAPP),
}


@pytest.mark.parametrize("request_text", list(UNPLANNED))
def test_unplanned_requests_with_recorded_answers_become_checked_parts(request_text):
    component, extra, reply = UNPLANNED[request_text]
    section = PlannedComponent(section_id=f"home.{component}", page="home", component_id=component,
                               customise=Customise(change=request_text, extra_props=extra))
    (part, files, why, usages), model = write(section, reply)
    assert part and why == "" and len(model.asked) == 1, why
    assert part.export_name in files[part.file] and part.kind == "variant"
    assert all(p.name in files[part.file] for p in extra)


def test_the_share_of_unplanned_requests_that_pass_unchanged():
    passed = 0
    for text, (component, extra, reply) in UNPLANNED.items():
        section = PlannedComponent(section_id=f"home.{component}", page="home", component_id=component,
                                   customise=Customise(change=text, extra_props=extra))
        passed += variant_part(section, reply)[0] is not None
    assert passed == len(UNPLANNED)                       # the number the report quotes (live runs give the real one)


def test_the_planner_customise_choice_reaches_the_plan_and_the_gateway_knows_the_task():
    from agents.gateway import CLAUDE_TASKS, OPENROUTER_TASKS, AGENT_OF_TASK, _TASK_FALLBACK
    from agents.planning import assemble
    from agents.planning.schemas import CustomiseOut, ExtraPropOut
    out = assemble._customise(CustomiseOut(change=" show sold out ", extra_props=[
        ExtraPropOut(name="soldOut", type="string[]", sample_text="Tea, Cake")]))
    assert out.change == "show sold out" and out.extra_props[0].sample == ["Tea", "Cake"]
    assert assemble._customise(CustomiseOut(change="  ", extra_props=[])) is None
    assert "frontend_variant" in CLAUDE_TASKS and "frontend_variant" in OPENROUTER_TASKS
    assert "frontend_variant" in AGENT_OF_TASK and _TASK_FALLBACK["frontend_variant"] == "frontend_custom"


def test_the_writer_prompt_forbids_unrelated_changes():
    assert "Do not remove imports or change anything unrelated" in variant_writer.system_prompt()


# ---------------------------------------------------------------- the owner's answers for extra props (D-287)
def test_extra_props_become_optional_owner_form_fields_and_the_owner_answer_reaches_the_page():
    from agents.frontend_generator.compiler import Site
    from agents.planning.content_schema import derive_content_schema, load_needs
    section = PlannedComponent(section_id="home.cta-banner", page="home", component_id="cta-banner",
                               customise=Customise(change="countdown", extra_props=[
                                   ExtraProp(name="saleEnds", type="string", sample="2026-01-01T00:00"),
                                   ExtraProp(name="soldOut", type="string[]", sample=["Tea"])]))
    fields = {f.key: f for f in derive_content_schema([section], {})}
    assert fields["sale_ends"].type == "datetime" and not fields["sale_ends"].required
    assert fields["sold_out"].type == "text" and fields["sale_ends"].needed_by == ["home.cta-banner"]
    plan = BuildPlan(components=[section], direction=DesignDirection(chosen=True))
    wr = {"module": "components/custom/x/x", "export_name": "VariantX", "variant": True}
    for owner, want in (({}, "2026-01-01T00:00"), ({"sale_ends": "2027-03-04T10:00", "sold_out": "Tea, Cake"}, "2027-03-04T10:00")):
        site = Site(plan, "restaurant", "s", {"home.cta-banner": wr}, owner)
        tag = site.render(section)[1] if isinstance(site.render(section), tuple) else site.render(section)
        assert want in str(tag)
    assert "Cake" in str(tag)
