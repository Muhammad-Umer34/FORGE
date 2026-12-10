"""
Conversational-fit plan, Day 1 (D-306): the model sees the owner's business, what each feature does and why FORGE
cannot build some things; the state can hold a talk about one wish. Nothing changes for existing flows.
Day 2 (D-307): the first message can open a talk about a wish (kind M question); code checks the model's judgement.
Offline: the model is replaced by fixed outputs.
"""
import logging
from datetime import datetime, timezone

import pytest

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.types import Command

from agents.catalogue import load_catalogue
from agents.clarification import grounding, nodes, prompts, slots
from agents.clarification.schemas import GeneratedTests
from agents.state import BusinessFact, ClarificationState, Limits, WishTalk, WishTurn, msgpack_allowlist
from test_clarification_flow import (  # noqa: F401  (graph is a fixture)
    bakery_tests, clarification_now, fake_model, graph, pending, start,
)

CAT = load_catalogue()


# ---------------------------------------------------------------- 1.1 what the model is given
def test_unsupported_lines_carry_the_reason():
    for cap in CAT.capabilities.values():
        line = next(l for l in CAT.unsupported_summary().splitlines() if l.startswith(f"- {cap.capability_id}:"))
        assert line.endswith(f"Why not: {cap.reason}")


# ---------------------------------------------------------------- 1.3 core feature from the model (W-02b)
def site(c) -> dict[str, str]:
    return dict(grounding.site_feature_ids(c, CAT))


def test_w02b_spare_parts_shop_uses_the_models_core_feature(caplog):
    c = ClarificationState(slots=slots.init_slots(), baseline_hint="catalog", business_type="spare parts shop",
                           core_feature_id="product-grid")
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        assert site(c)["product-grid"] == "baseline_default" and "services-price-list" not in site(c)
    assert "[core_feature]" not in caplog.text


def test_w02b_without_the_models_core_the_old_label_match_decides_and_is_logged(caplog):
    c = ClarificationState(slots=slots.init_slots(), baseline_hint="catalog", business_type="spare parts shop")
    with caplog.at_level(logging.WARNING, logger="forge.fallback"):
        assert "services-price-list" in site(c)               # today's result: "spa" inside "spare"
    assert "fallback decided [core_feature]" in caplog.text


def test_a_core_feature_the_baseline_does_not_offer_is_ignored():
    c = ClarificationState(slots=slots.init_slots(), baseline_hint="catalog", business_type="bakery",
                           core_feature_id="contact-form")
    assert "menu-catalog" in site(c)


# ---------------------------------------------------------------- 1.4 state for a wish talk
def a_talk() -> WishTalk:
    return WishTalk(item_id="i1", owner_words="a menu", follow_ups_used=1, turns=[
        WishTurn(who="forge", text="Do you mean your services and prices?", decision="ask_what_you_mean",
                 at=datetime.now(timezone.utc)),
        WishTurn(who="owner", text="no, I serve tea to waiting clients")])


def test_wish_talk_defaults_and_limits():
    talk = WishTalk(item_id="i1", owner_words="menu")
    assert talk.status == "open" and talk.build == "library" and talk.turns == [] and talk.outcome is None
    assert ClarificationState().wish_talks == []
    assert Limits().max_wish_followups == 2 and Limits().wish_talk is True
    allowed = msgpack_allowlist()
    assert ("agents.state", "WishTalk") in allowed and ("agents.state", "WishTurn") in allowed


def test_wish_talk_survives_strict_checkpoint_serialisation():
    serde = JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())
    c = ClarificationState(wish_talks=[a_talk()])
    back = serde.loads_typed(serde.dumps_typed(c))
    assert back == c


# ================================================================ Day 2 (D-307): the first message can open a talk
from agents.clarification import brief as briefs, profile, wish  # noqa: E402
from agents.clarification.schemas import IntakeFact
from test_clarification_flow import generated_tests_for_every_feature  # noqa: E402

SALON = "a website for my ladies salon in Johar Town with online booking. I also want a menu"
MENU_QUESTION = "Do you mean a list of your services and prices, or something else, like drinks for waiting clients?"
def item(c: ClarificationState, text: str):
    return next(i for i in c.requested_items if i.text == text)


def never_called(_user):
    raise AssertionError("the model must not be called for a pressed button")


# ---------------------------------------------------------------- 2.2 the checks in wish.py
# ---------------------------------------------------------------- 2.3 kind M through the graph
# ================================================================ Day 3 (D-308): later turns, the real conversation
from agents import gateway  # noqa: E402
from agents.gateway import InvalidOutputError  # noqa: E402

# ---------------------------------------------------------------- 3.2 the turns (W-01 .. W-11, W-20)
# ---------------------------------------------------------------- 3.4 - 3.6 the summary
# ================================================================ Day 4 (D-309): edits, plan stage, build result

# ---------------------------------------------------------------- KI-67 rough edges
# ---------------------------------------------------------------- 4.2 a plan change that does not fit the business
def test_fix_prompt_refuses_a_change_that_does_not_fit_and_says_so_in_unsure():
    from agents.planning import prompts as plan_prompts
    assert "does not fit the business in BUSINESS" in plan_prompts.FIX_SYSTEM and "unsure" in plan_prompts.FIX_SYSTEM
    user = plan_prompts.fix_user({"site": {}}, [], "add home delivery of food", None,
                                 {"business_type": "hair salon", "goal": "Bookings"})
    assert user.startswith("BUSINESS:") and "hair salon" in user
    assert not plan_prompts.fix_user({"site": {}}, ["1: x"]).startswith("BUSINESS")   # fix rounds as before


def test_a_patchs_unsure_note_reaches_the_plan_screen_notes():
    from agents.planning import assemble
    from agents.planning.schemas import PlanPatch
    from test_planning import salon_data, salon_site
    site = salon_site().model_dump(mode="json")
    note = "Home delivery of food was not added: this is a hair salon."
    s, _ = assemble.apply_patch(site, salon_data().model_dump(mode="json"), PlanPatch(unsure=[note, note]))
    assert s.unsure.count(note) == 1 and s.sections == assemble.tidy(salon_site()).sections


# ---------------------------------------------------------------- 4.4 adapt_note through the planner
def test_site_prompt_tells_the_planner_to_use_the_agreed_change():
    from agents.planning import prompts as plan_prompts
    assert "adapt_note" in plan_prompts.SITE_SYSTEM and "customise" in plan_prompts.SITE_SYSTEM


def test_an_agreed_change_the_plan_left_out_gets_a_note_and_a_planned_one_does_not():
    from agents.planning.schemas import CustomiseOut
    from test_planning import built_plan, salon_brief, salon_site
    brief = salon_brief()
    prices = next(f for f in brief.features if f.id == "services-price-list")
    prices.adapt_note = "Show how long each service takes next to its price."
    _, plan = built_plan(brief)
    notes = [a.text for a in plan.assumptions if a.reason == "Planned without the agreed change"]
    assert len(notes) == 1 and "Show how long each service takes next to its price" in notes[0]
    site = salon_site()
    next(s for s in site.sections if s.feature_id == "services-price-list").customise = CustomiseOut(
        change="Show how long each service takes next to its price.")
    _, plan = built_plan(brief, site)
    assert not any(a.reason == "Planned without the agreed change" for a in plan.assumptions)
    _, plan = built_plan()                                                      # no adapt_note: nothing new
    assert not any(a.reason == "Planned without the agreed change" for a in plan.assumptions)


# ---------------------------------------------------------------- W-28 the build result per custom part
def _gate(ok=True, written=(), fallbacks=()):
    from agents.frontend_generator.gate import GateResult
    return GateResult(ok=ok, files={}, written={sid: object() for sid in written}, fallbacks=list(fallbacks))


def test_w28_a_custom_part_the_gate_dropped_is_could_not_be_finished_and_the_rest_built():
    from agents.frontend_generator.agent import part_outcomes
    from agents.state import Customise
    from test_planning import built_plan
    _, plan = built_plan()
    custom = next(c for c in plan.components if c.custom)
    library = next(c for c in plan.components if c.feature_id == "services-price-list")
    library.customise = Customise(change="Show the time next to each price.")
    both = {custom.section_id, library.section_id}

    dropped = part_outcomes(plan, both, set(), _gate(written=[library.section_id],
                                                     fallbacks=[("Loyalty stamp card", "still failing after 4 fix rounds")]))
    by = {o.kind: o for o in dropped}
    assert not by["custom"].built and by["custom"].name == "Loyalty stamp card"
    assert by["custom"].reason == "Its code did not pass our checks. A plain section shows instead."
    assert by["adapted"].built and by["adapted"].reason == ""
    assert "rounds" not in by["custom"].reason and ".tsx" not in by["custom"].reason       # plain words only

    spent = part_outcomes(plan, both, set(), _gate(written=[custom.section_id], fallbacks=[
        (f"{by['adapted'].name} (customised)", "the spending limit was reached")]))
    assert {o.kind: o.reason for o in spent}["adapted"].startswith("The spending limit for this site was reached.")
    unwritten = part_outcomes(plan, both, {custom.section_id}, _gate(written=[library.section_id]))
    assert {o.kind: o.reason for o in unwritten}["custom"].startswith("It could not be written.")
    assert all(o.built for o in part_outcomes(plan, both, set(), _gate(written=list(both))))
    assert not any(o.built for o in part_outcomes(plan, both, set(), _gate(ok=False, written=list(both))))
    assert part_outcomes(plan, set(), set(), _gate())[0].built                   # drawn by code: built


def test_w28_the_build_result_lists_the_parts_only_when_there_are_some():
    from backend.routes.requests import build_outcome
    from agents.state import AgentArtifacts, PartOutcome
    done = {"integration": AgentArtifacts(agent="integration", status="done")}
    assert build_outcome({"artifacts": {**done, "frontend": AgentArtifacts(agent="frontend", status="done")}}) == \
        {"status": "done", "reason": ""}
    part = PartOutcome(name="Loyalty stamp card", kind="custom", built=False, reason="Its code did not pass our checks.")
    out = build_outcome({"artifacts": {**done, "frontend": AgentArtifacts(agent="frontend", status="done", parts=[part])}})
    assert out["status"] == "done" and out["parts"] == [part.model_dump()]


def test_part_outcomes_survive_strict_checkpoint_serialisation():
    from agents.state import AgentArtifacts, PartOutcome
    serde = JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())
    art = AgentArtifacts(agent="frontend", parts=[PartOutcome(name="x", kind="adapted", built=True)])
    assert serde.loads_typed(serde.dumps_typed(art)) == art


# ---------------------------------------------------------------- 4.3 the owner set R1-R12 with the wish talk on
from test_clarification_flow import metrics  # noqa: E402


UNCLEAR = " I also want something special for my regular customers."


# ================================================================ D-310: the fit judgement is required and always used
# Paid runs P1-P4 gave three paths for the same first message: the model's "fits" with two features equally likely went
# to the old fixed question (P1, P2), a missing or "fits" judgement added the menu silently (P3), only "ask" reached the
# talk (P4). These tests replay those model outputs offline.

P1_TEXT = "Ladies hair salon in Johar Town. Clients book haircuts and facials. I want a menu on the site."
OWN_QUESTION = "When you say menu, do you mean a list of your services and their prices, or something else?"
def logged(caplog, tag: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "forge.fallback" and f"[{tag}]" in r.getMessage()]


def test_d310_with_the_talk_off_the_review_filter_is_as_before():
    c = ClarificationState(slots=slots.init_slots(), business_words=["ladies salon in Johar Town"])
    assert not profile.covered(c, "ladies salon in Johar Town")
    assert profile.covered(c, "ladies salon in Johar Town", told=True)

