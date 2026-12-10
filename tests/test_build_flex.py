"""Plan A Phase 2 (D-402): fix rounds as patches, the unnamed-error search, model tiers, part size, the part cache,
and the planner's freedom (custom with a reason, any page, Home without a hero, impossible-only refusals)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_gate import GOOD, PART, _err, _result, _run, fake_fixes  # noqa: E402

from agents import file_store  # noqa: E402
from agents.build_worker import BuildResult, Step  # noqa: E402
from agents.frontend_generator import agent as fe_agent, gate  # noqa: E402
from agents.frontend_generator.custom_writer import MAX_PART_FILES, Part, accept, cache_key, cached, keep_in_cache  # noqa: E402
from agents.gateway import CallUsage  # noqa: E402
from agents.planning.checks import forbidden_capability  # noqa: E402


# ---------------------------------------------------------------- fixes as patches
def test_a_fix_is_a_patch_against_the_named_file():
    files = {PART.file: "export function Card() { return <p>{stmps}</p> }\n"}
    out, why = gate.apply_fix(PART, files, f"FILE: {PART.file}\n<<<<<<< SEARCH\n"
                                           "export function Card() { return <p>{stmps}</p> }\n=======\n"
                                           "export function Card() { return <p>ok</p> }\n>>>>>>> REPLACE\n")
    assert why == "" and "ok" in out[PART.file]


def test_a_fix_naming_another_file_or_saying_cannot_is_refused():
    files = {PART.file: "x\n"}
    assert gate.apply_fix(PART, files, "FILE: app/page.tsx\n<<<<<<< SEARCH\nx\n=======\ny\n>>>>>>> REPLACE\n")[0] is None
    out, why = gate.apply_fix(PART, files, "CANNOT: needs a server")
    assert out is None and "server" in why


def test_a_fix_round_only_sends_the_parts_own_errors(monkeypatch):
    sent = []
    build_calls = []

    def build(files, build_id=None):
        build_calls.append(1)
        part = files.get(PART.file, "")
        return _result(_err(), _err("components/custom/other/other.tsx", "elsewhere")) if "stmps" in part else _result()
    fake_fixes(monkeypatch, [GOOD], sent)
    res = gate.run_gate(lambda w: {}, {PART.section_id: PART},
                        {PART.section_id: {PART.file: "export function Card() { return <p>{stmps}</p> }\n"}},
                        1.0, lambda m: None, build=build)
    assert res.ok and "stmps" in sent[0] and "elsewhere" not in sent[0]


# ---------------------------------------------------------------- tiers
def test_tiers_say_which_parts_needed_the_strong_model(monkeypatch):
    res, _, _ = _run(monkeypatch, GOOD, [])
    assert res.tiers == {PART.name: "cheap"}
    res, _, _ = _run(monkeypatch, GOOD.replace("ok", "{stmps}"), [GOOD])
    assert res.tiers == {PART.name: "strong"}


# ---------------------------------------------------------------- unnamed errors
OTHER = Part("home.map", "custom", "Branch map", "components/custom/map/map.tsx", "Map", "export interface MapProps {}")


def test_an_error_naming_no_file_drops_only_the_part_that_causes_it(monkeypatch):
    fake_fixes(monkeypatch, [])
    quick = []

    def build(files, build_id=None, typecheck_only=False):
        quick.append(typecheck_only)
        if "poison" in files.get(OTHER.file, ""):
            return BuildResult(False, [Step("typecheck", False, 1.0, [gate.build_worker.Issue("", 0, 0, "out of memory", "")])], 1.0)
        return _result()
    res = gate.run_gate(lambda w: {}, {PART.section_id: PART, OTHER.section_id: OTHER},
                        {PART.section_id: {PART.file: GOOD},
                         OTHER.section_id: {OTHER.file: "export function Map() { return null } // poison\n"}},
                        1.0, lambda m: None, build=build)
    assert res.ok and PART.section_id in res.written and OTHER.section_id not in res.written
    assert True in quick                                  # the search used the type checker alone


# ---------------------------------------------------------------- part size
def test_a_part_may_have_two_helpers_but_not_more():
    main = {PART.file: "export function Card() { return null }"}
    helpers = {f"{PART.folder}h{i}.ts": "export const x = 1" for i in range(MAX_PART_FILES)}
    two = dict(list(helpers.items())[:MAX_PART_FILES - 1])
    assert accept(PART, {**main, **two})[0] is not None
    assert accept(PART, {**main, **helpers})[0] is None


# ---------------------------------------------------------------- the part cache
def test_the_cache_key_changes_with_any_piece():
    assert cache_key("a", "b") == cache_key("a", "b") != cache_key("a", "c")


def test_a_kept_part_comes_back_in_another_folder(monkeypatch):
    store = file_store.MemoryFileStore()
    monkeypatch.setattr(file_store, "_active", store)
    one = Part("home.card", "custom", "Card", "components/custom/card/card.tsx", "Card", "", cache_key="k")
    keep_in_cache(one, {one.file: "A", one.folder + "help.ts": "B", "app/page.tsx": "not mine"})
    assert store.cache["k"] == {"card.tsx": "A", "help.ts": "B"}
    two = Part("about.card", "custom", "Card", "components/custom/card2/card.tsx", "Card", "", cache_key="k")
    assert cached(two) == {"components/custom/card2/card.tsx": "A", "components/custom/card2/help.ts": "B"}
    other_name = Part("x", "custom", "Card", "components/custom/c/other.tsx", "Card", "", cache_key="k")
    assert cached(other_name) is None


def test_the_same_request_twice_writes_no_part_the_second_time(monkeypatch):
    from test_planning import built_plan
    from agents.state import RunConfig
    store = file_store.MemoryFileStore()
    monkeypatch.setattr(file_store, "_active", store)
    brief, plan = built_plan()
    writes = []

    def write_parts(parts, budget):
        writes.extend(parts)
        return [(p, {p.file: f"export function {p.export_name}() {{ return null }}\n"}, "", CallUsage()) for p in parts]

    def run_gate(compile_with, written, part_files, budget, say, build_id="gate", cache=None):
        files = compile_with(written)
        for f in part_files.values():
            files.update(f)
        return gate.GateResult(True, files, dict(written))
    monkeypatch.setattr(fe_agent, "write_parts", write_parts)
    monkeypatch.setattr(fe_agent, "run_gate", run_gate)
    config = RunConfig(build_gate=True)
    first = {}
    fe_agent.run(plan, brief.business_type, "req-one-000000", config, lambda e: None, report=first)
    assert writes and first["cache_hits"] == 0
    count, second = len(writes), {}
    fe_agent.run(plan, brief.business_type, "req-two-000000", config, lambda e: None, report=second)
    assert len(writes) == count and second["cache_hits"] == first["parts"]


# ---------------------------------------------------------------- planner freedom
def test_only_impossible_capabilities_are_refused():
    assert forbidden_capability("a countdown timer to our opening day") is None
    assert forbidden_capability("take online card payments at checkout") is not None


def _planning():
    from test_planning import _issues, built_plan, salon_site
    return _issues, built_plan, salon_site


def test_a_countdown_part_is_no_longer_refused_by_check_5():
    _issues, built_plan, _ = _planning()
    brief, plan = built_plan()
    plan.custom_specs[0].purpose = "A countdown timer to our grand opening day."
    assert not any(i.startswith("5:") for i in _issues(brief, plan))


def test_a_library_feature_gone_custom_needs_a_rationale():
    _issues, built_plan, _ = _planning()
    brief, plan = built_plan()
    gallery = next(c for c in plan.components if c.feature_id == "gallery")
    gallery.custom, gallery.custom_spec_id, gallery.rationale = True, plan.custom_specs[0].spec_id, ""
    assert any(i.startswith("4:") and "rationale" in i for i in _issues(brief, plan))
    gallery.rationale = "The owner wants a before-and-after slider, which no gallery component does."
    assert not any("rationale" in i for i in _issues(brief, plan))


def test_home_may_start_with_a_plain_title_when_the_brief_asks():
    _issues, built_plan, salon_site = _planning()
    site = salon_site()
    site.no_hero_reason = "The owner said: no big banner, just our name and the price list."
    brief, plan = built_plan(site=site)
    home = next(p for p in plan.pages if p.page_id == "home")
    assert home.section_ids[0] == "home.header"
    assert any(a.text.startswith("Home starts with a plain title") for a in plan.assumptions)
    assert not any(i.startswith("2:") for i in _issues(brief, plan))
    plan.assumptions = [a for a in plan.assumptions if not a.text.startswith("Home starts")]
    assert any("no_hero_reason" in i for i in _issues(brief, plan))


def test_home_with_only_its_banner_is_refused():
    _issues, built_plan, salon_site = _planning()
    site = salon_site()
    site.sections = [s for s in site.sections if s.page_id != "home"]
    site.custom_specs = []
    brief, plan = built_plan(site=site)
    assert any("Home has no section besides" in i for i in _issues(brief, plan))


# ---------------------------------------------------------------- per-item pages (SL-08)
def test_each_row_of_an_owners_list_gets_its_own_page():
    from test_backend_agent import salon_plan
    from agents.backend_generator.site_lists import site_lists
    from agents.frontend_generator.compiler import compile_site
    plan = salon_plan()
    table = next(iter(site_lists(plan).values()))
    files = compile_site(plan, "hair salon", "req_x")
    route = "/" + table.replace("_", "-")
    page = files[f"app{route}/[slug]/page.tsx"]
    assert f'siteRows("{table}")' in page and "notFound()" in page and 'dynamic = "force-dynamic"' in page
    assert "params: Promise<{ slug: string }>" in page


def test_a_blog_post_page_takes_its_slugs_from_the_sample_links():
    from agents.frontend_generator.compiler import Site
    from test_frontend_compiler import _files
    brief, plan, _ = _files()
    site = Site(plan, brief.business_type, "x")
    assert site.sample_slugs("/nothing-here/") == []


# ---------------------------------------------------------------- Phase 4: the gate's speed (D-404)
def test_a_site_with_no_model_code_gets_the_type_check_only():
    calls = []

    def build(files, build_id=None, typecheck_only=False, cache=None):
        calls.append((typecheck_only, cache))
        return _result()
    res = gate.run_gate(lambda w: {"app/page.tsx": "x"}, {}, {}, 1.0, lambda m: None, build=build, cache="req-1")
    assert res.ok and calls == [(True, "req-1")]


def test_a_site_with_model_code_still_gets_the_production_build(monkeypatch):
    calls = []
    fake_fixes(monkeypatch, [])

    def build(files, build_id=None, typecheck_only=False, cache=None):
        calls.append(typecheck_only)
        return _result()
    gate.run_gate(lambda w: {}, {PART.section_id: PART}, {PART.section_id: {PART.file: GOOD}}, 1.0, lambda m: None,
                  build=build)
    assert calls == [False]


def test_the_build_cache_is_kept_and_restored(tmp_path, monkeypatch):
    from agents import build_worker
    monkeypatch.setattr(build_worker, "CACHES", tmp_path / "cache")
    site = tmp_path / "one"
    (site / ".next" / "cache").mkdir(parents=True)
    (site / ".next" / "cache" / "x").write_text("cached")
    (site / "tsconfig.tsbuildinfo").write_text("info")
    build_worker._keep_cache(site, "req/1")
    fresh = tmp_path / "two"
    fresh.mkdir()
    build_worker._restore(fresh, "req/1")
    assert (fresh / ".next" / "cache" / "x").read_text() == "cached" and (fresh / "tsconfig.tsbuildinfo").read_text() == "info"


def test_plain_wordings_of_impossible_things_match_their_capability():
    """Plan B's chat (2026-12-11): these wordings matched no phrase, so they were not refused."""
    import re

    from agents.catalogue import impossible_capabilities

    def hit(text):
        return next((cid for cid, cap in impossible_capabilities().items()
                     if any(re.search(rf"(?<!\w){re.escape(p.lower())}(?!\w)", text.lower()) for p in cap.phrases)), None)

    assert hit("customers should pay by card on the site") == "online-payments"
    assert hit("send WhatsApp messages automatically when an order comes") == "messaging-sms-whatsapp-api"
    assert hit("pull reviews from Google onto the home page") == "review-platform-sync"
    assert hit("a countdown to our opening day") is None
