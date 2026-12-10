"""
End-to-end runs of the Clarification Agent through the Orchestrator graph, including the pauses.

Offline tests (default) replace the model with fixed answers, so they cost nothing and show the
graph wiring, interrupts and end states work. Live tests call Gemini through the real gateway and
run only when FORGE_LIVE_TESTS=1 is set (they use API credits):

    FORGE_LIVE_TESTS=1 .venv/Scripts/python.exe -m pytest tests/test_clarification_flow.py -k live -s
"""
import os
import uuid
from datetime import datetime, timezone

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.types import Command

from agents import file_store
from agents.clarification import nodes
from agents.clarification.schemas import (
    AnswerInterpretation, BriefReview, GeneratedTest, GeneratedTests, IntakeItem, IntakeOutput, WishTurnDecision,
)
from agents.gateway import CallUsage, InvalidOutputError, ModelCallError
from agents.orchestrator import build_forge_graph
from agents.planning import nodes as planning_nodes
from agents.planning.schemas import SiteDesign
from agents.state import Limits, RequestInfo, RunConfig, Stage, initial_state, msgpack_allowlist
from test_planning import any_brief_planner


def start(graph, prompt: str, limits: Limits | None = None):
    rid = f"req_{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": rid}}
    state = initial_state(RequestInfo(request_id=rid, user_id="test", project_id="test", prompt=prompt,
                                      created_at=datetime.now(timezone.utc)),
                          RunConfig(limits=limits) if limits else None)
    return graph.invoke(state, config), config


def pending(result) -> dict | None:
    interrupts = result.get("__interrupt__") or []
    return interrupts[0].value if interrupts else None


def data_questions(graph, result, config, answer=None):
    """Answer the owner's data questions (kind F, D-244): "Let FORGE decide", or the first option if `answer`."""
    seen = []
    while (q := pending(result)) and q.get("type") == "question" and q.get("kind") == "F":
        seen.append(q)
        resume = ({"question_id": q["question_id"], "kind": "option", "option_ids": [q["options"][0]["option_id"]]}
                  if answer else {"question_id": q["question_id"], "kind": "you_decide"})
        result = graph.invoke(Command(resume=resume), config)
    return result, seen


# ---------------------------------------------------------------- offline (fake model)
def fake_model(responses: dict):
    def call(task, schema, system, user, budget_usd=None):
        value = responses[schema]
        if isinstance(value, Exception):
            raise value
        return (value(user) if callable(value) else value), CallUsage(calls=1, prompt_tokens=10, completion_tokens=5)
    return call


def bakery_tests(_user):
    return GeneratedTests(tests=[
        GeneratedTest(requirement_ref=ref, kind=kind, ears="WHEN a visitor uses it THE SYSTEM SHALL work",
                      given="g", when="w", then="t", check="element_present", description=f"{ref} {kind}",
                      expected_result="ok")
        for ref, kind in [("menu-catalog", "happy_path"), ("order-request", "happy_path"),
                          ("order-request", "negative"), ("contact-info", "happy_path")]
    ])


BAKERY_INTAKE = IntakeOutput(
    message_kind="website_request", detected_language="en", romanized=False, purpose_known=True, is_business=True,
    business_type="bakery", goal="Show the menu", items=[
        IntakeItem(fit_decision="fits", text="our menu", kind="feature", evidence="our menu", candidate_feature_id="menu-catalog")],
)


@pytest.fixture
def graph():
    # Same serializer settings as the API, so unregistered state types would show up here.
    serde = JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())
    return build_forge_graph().compile(checkpointer=InMemorySaver(serde=serde))


def not_a_request(kind: str) -> IntakeOutput:
    return IntakeOutput(message_kind=kind, detected_language="en", romanized=False, purpose_known=False, is_business=False)


def _to_confirmation(graph, monkeypatch, prompt="a website for my bakery with our menu", reader=None):
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: BAKERY_INTAKE.model_copy(
        update={"no_visitor_actions": True})}))
    if reader:
        monkeypatch.setattr(nodes.reference_style, "read_reference", reader)
    result, config = start(graph, prompt)
    assert pending(result)["type"] == "confirmation"
    return result, config


# ---------------------------------------------------------------- live (real Gemini, costs credits)
live = pytest.mark.skipif(os.getenv("FORGE_LIVE_TESTS") != "1", reason="set FORGE_LIVE_TESTS=1 to call Gemini")


@live
def test_live_clear_request_goes_to_confirmation(graph):
    result, config = start(graph, "Bakery website: show our cake menu, let customers send pre-order requests, "
                                  "show opening hours and a map to the shop.")
    screen = pending(result)
    print("\n", screen)
    assert screen and screen["type"] == "confirmation"                        # TC-01
    result = graph.invoke(Command(resume={"decision": "confirm"}), config)
    c, brief = result["clarification"], result.get("brief")
    print(c.status, c.calls_used, [(t.requirement_ref, t.kind) for t in (brief.test_cases if brief else [])])
    assert c.status == "done" and brief.test_cases


@live
def test_live_vague_request_asks(graph):
    result, _ = start(graph, "a website for my shop")
    q = pending(result)
    print("\n", q)
    assert q and q["type"] == "question"                                      # TC-02


@live
def test_live_card_payments_store(graph):
    result, _ = start(graph, "I want an online store for my clothes where customers pay by card.")
    q = pending(result)
    print("\n", q)
    assert q and q["kind"] == "D"                                             # TC-04


@live
def test_live_not_a_website(graph):
    result, _ = start(graph, "Write a cover letter for a junior accountant job.")
    assert result["clarification"].status == "replied"                        # TC-06
    assert result["clarification"].reply.kind == "off_topic"


@live
def test_live_maths_question_is_declined(graph):
    result, _ = start(graph, "What is 15% of 240?")
    c = result["clarification"]
    assert c.status == "replied" and c.reply.kind == "off_topic"             # TC-13


def test_a_plainly_harmful_request_is_refused_without_a_model_call(graph, monkeypatch):     # D-255
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: ModelCallError("must not be called")}))
    result, _ = start(graph, "a website to spread hate against a religious group")
    c = result["clarification"]
    assert c.status == "replied" and c.reply.kind == "prohibited" and not c.questions
    assert c.reply.message.startswith("FORGE can't build sites that spread hate")
    assert result["control"].stage == Stage.REPLIED


def clarification_now(graph, config):
    """The clarification state inside the paused sub-graph (the parent copy updates only when it ends)."""
    snap = graph.get_state(config, subgraphs=True)
    return next((t.state.values["clarification"] for t in snap.tasks if t.state), snap.values["clarification"])


def test_just_show_information_stands_alone():
    from agents.clarification.schemas import UserAnswer
    from agents.clarification.slots import validate_answer
    from agents.state import Question, QuestionOption
    q = Question(question_id="q2", number=2, kind="B", slot="visitor_actions", text="How?", multi_select=True,
                 options=[QuestionOption(option_id=o, label=o) for o in ("booking", "contact-form", "none")])
    both = UserAnswer(question_id="q2", kind="option", option_ids=["booking", "none"])
    assert validate_answer(q, both) == '"Just show information" cannot be chosen with other options'
    assert validate_answer(q, both.model_copy(update={"option_ids": ["none"]})) is None
    assert validate_answer(q, both.model_copy(update={"option_ids": ["booking", "contact-form"]})) is None


# ---------------------------------------------------------------- the owner test set (quality plan, Day 5)
import re as _re
import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1] / "scripts"))
import clarification_metrics as metrics  # noqa: E402
from agents.clarification.schemas import IntakeFact  # noqa: E402

OWNER_REQUESTS = metrics.load_requests()


def recorded_intake(request: dict) -> IntakeOutput:
    """The correct reading of one owner request, as the model should have returned it (scripts/owner_requests.json)."""
    spec = request["intake"]
    return IntakeOutput(
        message_kind="website_request", detected_language=spec.get("language", "en"), romanized=spec.get("romanized", False),
        purpose_known=True, is_business=True, business_type=spec["business_type"], goal=spec["goal"],
        service_areas=spec.get("service_areas", []),
        items=[IntakeItem(fit_decision="fits", text=i["text"], kind="feature", evidence=i["evidence"], candidate_feature_id=i.get("feature"),
                          alternative_feature_id=i.get("alternative"), candidate_capability_id=i.get("capability"),
                          covered_by=i.get("covered_by")) for i in spec["items"]],
        facts=[IntakeFact(key=f["key"], value=f["value"], evidence=f["evidence"]) for f in spec["facts"]],
    )


def generated_tests_for_every_feature(user: str) -> GeneratedTests:
    ids = list(dict.fromkeys(_re.findall(r'"id": "([a-z0-9-]+)"', user)))
    return GeneratedTests(tests=[
        GeneratedTest(requirement_ref=i, kind=kind, ears="WHEN a visitor uses it THE SYSTEM SHALL work", given="g",
                      when="w", then="t", check="element_present", description=f"{i} {kind}", expected_result="ok")
        for i in ids for kind in ("happy_path", "negative")])


# D-310: a wish read as "fits" while two features are equally likely (R12) is looked at again by the wish call; this
# fake model asks in its own words and leaves the buttons to code (the two features it first named).
OWN_WORDS_ASK = WishTurnDecision(fit_decision="ask_what_you_mean", reason="Two parts could show this.",
                                 question="Should this be a page about your team, or answers to the questions you get?")


def run_owner_request(graph, monkeypatch, request: dict):
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: recorded_intake(request), GeneratedTests: generated_tests_for_every_feature, BriefReview: BriefReview(),
        WishTurnDecision: OWN_WORDS_ASK}))
    result, config = start(graph, request["text"])
    asked, screen = metrics.drive(graph, config, result)
    return metrics.measure(request, asked, screen), asked, screen


def test_an_unlisted_internal_note_is_caught_by_the_measure():
    texts = ["Confirm how the component handles this.", "Fine words.", "see location-map", "turn off listings.visible"]
    assert metrics.internal_notes(texts) == [texts[0], texts[2], texts[3]]


def test_a_salons_location_is_a_fact_not_a_delivery_area():
    """Friend test B7 (D-301): the intake reading has a place for where a business is, and says delivery areas are
    only for places the owner delivers to; nothing in code guesses which is which."""
    from agents.clarification import profile
    from agents.clarification.schemas import EditInterpretation, IntakeFact, IntakeOutput
    text = "Ladies salon in Johar Town, Lahore. Haircuts and facials."
    kept, _ = profile.facts_from_model([IntakeFact(key="location", value="Johar Town, Lahore", evidence="in Johar Town, Lahore")], text)
    assert [(f.key, f.value) for f in kept] == [("location", "Johar Town, Lahore")]
    for model in (IntakeOutput, EditInterpretation):
        words = model.model_fields["service_areas"].description
        assert "DELIVER" in words and "not a delivery area" in words
    assert "location" in profile.key_help()


def test_notes_do_not_send_the_owner_to_a_button_that_is_gone():
    """Friend test B5 (D-301), D-304: notes carry no screen instructions, so none sends the owner to "Change something";
    the screen adds that hint itself while the button is there."""
    import inspect
    from agents.clarification import brief, nodes
    assert "Change something" not in inspect.getsource(nodes.check_brief)
    assert "Change something" not in inspect.getsource(brief.heard_lines)
    assert not hasattr(brief, "_without_change_asks")
