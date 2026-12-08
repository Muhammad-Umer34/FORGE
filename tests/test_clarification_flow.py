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


def test_vague_request_asks_then_confirms_then_freezes(graph, monkeypatch):
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: BAKERY_INTAKE, GeneratedTests: bakery_tests,
        BriefReview: BriefReview(),
    }))
    result, config = start(graph, "a website for my bakery with our menu")
    q = pending(result)
    assert q["type"] == "question" and q["kind"] == "B"                       # TC-02

    result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "option",
                                          "option_ids": ["order-request"]}), config)
    result, asked = data_questions(graph, result, config, answer=True)         # D-244: orders recipe questions
    assert [a["text"] for a in asked] == ["How do customers get their order?",
                                          "Should customers choose when they need the order?"]
    screen = pending(result)
    assert screen["type"] == "confirmation" and "send an order request" in screen["summary"]   # TC-03
    assert "How do customers get their order? They pick it up." in screen["summary"]

    themes = screen["themes"]
    assert len(themes) == 3 and sum(1 for th in themes if th["id"] == screen["theme_selected"]) == 1
    picked = next(th for th in themes if th["id"] != screen["theme_selected"])            # choose a non-default theme
    monkeypatch.setattr(planning_nodes, "call_structured", any_brief_planner(("Fresh bakery treats for your table",)))
    result = graph.invoke(Command(resume={"decision": "confirm", "theme_id": picked["id"]}), config)
    plan_screen = pending(result)                                              # D-204: planning runs next
    assert plan_screen["type"] == "plan_approval" and plan_screen["hero_headline"] == "Fresh bakery treats for your table"
    state = graph.get_state(config).values
    assert state["clarification"].status == "done"
    assert state["brief"].status == "ready" and state["brief"].test_cases                    # TC-11
    theme = state["brief"].theme
    assert theme["theme_id"] == picked["id"] and theme["contrast"]["standard"] == "WCAG 2.2 AA"   # D-159
    assert set(theme["tokens"]) == {"light", "dark"} and "primary-foreground" in theme["tokens"]["light"]
    assert state["control"].stage == Stage.PLANNING
    assert {c.feature_id for c in state["retrieval"].candidates} >= {"menu-catalog", "order-request"}

    store = file_store.MemoryFileStore()
    monkeypatch.setattr(file_store, "_active", store)
    events = [chunk for mode, chunk in graph.stream(Command(resume={"decision": "approve"}), config,
                                                    stream_mode=["custom"])]
    result = graph.get_state(config).values
    assert pending(result) is None and result["plan"].status == "approved"
    assert result["control"].stage == Stage.GENERATING and not result["control"].failed
    assert result["usage"].calls == 2 + 3                                      # intake + tests, then 3 planning calls
    # the build step: the frontend agent writes the site (D-240); progress events, files in the store, only the
    # manifest in the state. Preview and gate are off in tests (RunConfig defaults).
    # the data branch and the frontend run side by side (D-253): their lines interleave in any order
    data = [e for e in events if e.get("agent") == "database"]
    assert data[0]["message"].startswith("Database: designing")                               # D-243
    assert events[-1]["message"] == "Your site is ready" and events[-1]["agent"] == "integration"
    first = next(e for e in events if e["message"].startswith("Frontend agent received the plan"))
    assert first["input"]["pages"]
    rid = result["request"].request_id
    saved = store.read(rid)
    assert '"status": "approved"' in saved["forge/plan.json"] and "app/layout.tsx" in saved and "app/page.tsx" in saved
    paths = [f.path for f in result["artifacts"]["frontend"].files]
    assert "forge/plan.json" in paths and "app/page.tsx" in paths and result["artifacts"]["frontend"].status == "done"


def test_a_planning_failure_ends_the_run(graph, monkeypatch):
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: BAKERY_INTAKE, GeneratedTests: bakery_tests, BriefReview: BriefReview()}))
    monkeypatch.setattr(planning_nodes, "call_structured",
                        fake_model({SiteDesign: InvalidOutputError("not a site design")}))
    result, config = start(graph, "a website for my bakery with our menu")
    q = pending(result)
    result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "option",
                                          "option_ids": ["order-request"]}), config)
    result, _ = data_questions(graph, result, config)
    result = graph.invoke(Command(resume={"decision": "confirm"}), config)
    assert pending(result) is None and result["planning"].status == "failed"
    assert result["control"].stage == Stage.FAILED and result["control"].failure_reason.startswith("We could not finish")


def not_a_request(kind: str) -> IntakeOutput:
    return IntakeOutput(message_kind=kind, detected_language="en", romanized=False, purpose_known=False, is_business=False)


@pytest.mark.parametrize("prompt, kind, words", [
    ("write my CV text", "off_topic", "only help with building websites"),             # TC-06
    ("what is the derivative of x squared", "off_topic", "can't answer that"),         # TC-13
    ("what can you build? can you take payments?", "about_forge", "can't take online payments"),  # TC-14
    ("asdf qwer zxcv", "unclear", "couldn't tell what you need"),
])
def test_messages_that_are_not_requests_get_a_reply(graph, monkeypatch, prompt, kind, words):
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: not_a_request(kind)}))
    result, _ = start(graph, prompt)
    c = result["clarification"]
    assert pending(result) is None and not c.questions
    assert c.status == "replied" and c.reply.kind == kind and words in c.reply.message
    assert result["control"].stage == Stage.REPLIED and not result["control"].failed


def test_greeting_is_answered_without_a_model_call(graph, monkeypatch):          # TC-12, D-151
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: ModelCallError("must not be called")}))
    result, _ = start(graph, "Hi how are you ?")
    c = result["clarification"]
    assert c.status == "replied" and c.reply.kind == "greeting"
    assert c.reply.message.startswith("I'm doing well")
    assert c.calls_used == 0 and result["usage"].calls == 0


def test_greeting_with_a_request_starts_the_workflow(graph, monkeypatch):          # TC-15
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: BAKERY_INTAKE, BriefReview: BriefReview()}))
    result, _ = start(graph, "Hi! I need a website for my bakery with our menu")
    assert pending(result)["type"] == "question"
    assert result.get("clarification") is None or result["clarification"].status != "replied"


def test_provider_failure_pauses_the_run_and_it_continues_later(graph, monkeypatch):     # TC-08, persistence
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: ModelCallError("503 UNAVAILABLE")}))
    rid = f"req_{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": rid}}
    state = initial_state(RequestInfo(request_id=rid, user_id="test", project_id="test", prompt="a bakery website",
                                      created_at=datetime.now(timezone.utc)))
    with pytest.raises(ModelCallError):
        graph.invoke(state, config)
    paused = graph.get_state(config)
    assert paused.values and paused.next and not paused.interrupts       # stopped mid-way, progress kept
    assert paused.values["clarification"].failure is None                 # not ended as "failed"

    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: BAKERY_INTAKE, BriefReview: BriefReview()}))
    assert pending(graph.invoke(None, config))["type"] == "question"      # the same run continues


def test_declining_the_alternative_ends_out_of_scope(graph, monkeypatch):
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: IntakeOutput(
        message_kind="website_request", detected_language="en", romanized=False, purpose_known=True, is_business=True,
        business_type="clothing shop", items=[IntakeItem(fit_decision="fits", 
            text="online store with card payments", kind="feature", evidence="online store with card payments",
            candidate_capability_id="online-payments", is_core=True)])}))
    result, config = start(graph, "an online store with card payments for my clothing shop")
    q = pending(result)
    assert q["kind"] == "D"
    result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "option", "option_ids": ["no"]}), config)
    assert result["clarification"].status == "out_of_scope"                   # TC-04


def test_unhelpful_answers_fail_with_missing_info(graph, monkeypatch):
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: IntakeOutput(message_kind="website_request", detected_language="en", romanized=False,
                                   purpose_known=False, is_business=True),
        AnswerInterpretation: AnswerInterpretation(understood=False),
    }))
    result, config = start(graph, "build me a website")
    reasks = []
    for _ in range(3):
        q = pending(result)
        if q is None:
            break
        reasks.append(q["reask"])
        result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "other", "text": "dunno"}), config)
    assert reasks == [False, True]                                                # D-153 notice on the second ask
    failure = result["clarification"].failure
    assert failure.category == "missing_info" and "what the website is for" in failure.missing   # TC-05


def test_review_never_flags_what_the_user_delegated(graph, monkeypatch):     # D-148, D-149
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: IntakeOutput(message_kind="website_request", detected_language="en", romanized=False,
                                   purpose_known=False, is_business=True),
        # The model wrongly reports the delegated order form and the default product grid as invented.
        BriefReview: BriefReview(invented_feature_ids=["order-request", "product-grid"]),
        AnswerInterpretation: AnswerInterpretation(understood=True, business_type="gift shop"),
    }))
    result, config = start(graph, "a website for my shop")
    q = pending(result)
    result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "option", "option_ids": ["catalog"]}), config)
    q = pending(result)
    assert q["kind"] == "G"                 # D-261: the purpose did not say what the business is
    result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "other", "text": "gift shop"}), config)
    result, _ = data_questions(graph, result, config)
    q = pending(result)
    assert q["kind"] == "B"
    result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "you_decide"}), config)
    result, _ = data_questions(graph, result, config)
    screen = pending(result)
    assert screen["type"] == "confirmation"
    assert screen["please_check"] == []
    features = {f["id"]: f["source"] for f in screen["features"]}
    assert features["order-request"] == "user_delegated"
    assert features["product-grid"] == "baseline_default"


def test_hex_in_the_request_preselects_the_brand_theme(graph, monkeypatch):     # D-157, D-158
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: BAKERY_INTAKE.model_copy(
        update={"no_visitor_actions": True})}))                     # the model misses the colour; code reads it
    result, _ = start(graph, "a website for my bakery with our menu, brand colour #1A7F5A")
    screen = pending(result)
    selected = next(th for th in screen["themes"] if th["id"] == screen["theme_selected"])
    assert selected["kind"] == "brand" and selected["label"] == "Your colour #1a7f5a"


def _to_confirmation(graph, monkeypatch, prompt="a website for my bakery with our menu", reader=None):
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: BAKERY_INTAKE.model_copy(
        update={"no_visitor_actions": True})}))
    if reader:
        monkeypatch.setattr(nodes.reference_style, "read_reference", reader)
    result, config = start(graph, prompt)
    assert pending(result)["type"] == "confirmation"
    return result, config


def test_logo_colour_becomes_the_selected_theme(graph, monkeypatch):                # D-163
    result, config = _to_confirmation(graph, monkeypatch)
    assert "theme_source" in pending(result)["actions"]
    result = graph.invoke(Command(resume={"decision": "theme_source",
                                          "theme_source": {"kind": "logo", "colour": "#2156AA"}}), config)
    screen = pending(result)
    chosen = next(th for th in screen["themes"] if th["id"] == screen["theme_selected"])
    assert chosen["kind"] == "logo" and chosen["label"] == "Your logo colour"
    assert screen["theme_sources_left"]["logo"] == 2                                   # D-169: 3 tries per source


def test_website_in_the_request_is_read_once_and_not_built(graph, monkeypatch):      # D-165
    calls = []
    def reader(url):
        calls.append(url)
        return {"url": "https://www.example.com", "host": "example.com", "primary": "#ff385c", "is_dark": True,
                "radius": "1rem", "font_pair_id": "inter", "personality": "playful", "notes": []}
    result, _ = _to_confirmation(graph, monkeypatch, "a website for my bakery with our menu, make it look like www.example.com", reader)
    screen = pending(result)
    chosen = next(th for th in screen["themes"] if th["id"] == screen["theme_selected"])
    assert calls == ["www.example.com"] and chosen["label"] == "Inspired by example.com" and chosen["default_mode"] == "dark"
    assert all("example" not in f["name"].lower() for f in screen["features"])          # the link is not a feature


def test_unreadable_website_gives_a_notice_not_a_failure(graph, monkeypatch):
    def reader(url):
        raise nodes.reference_style.ReferenceSiteError("We couldn't open that website.")
    result, config = _to_confirmation(graph, monkeypatch, reader=reader)
    result = graph.invoke(Command(resume={"decision": "theme_source",
                                          "theme_source": {"kind": "website", "url": "blocked-site.com"}}), config)
    screen = pending(result)
    assert screen["type"] == "confirmation" and "upload a screenshot" in screen["theme_notice"]


def test_cancel_at_confirmation(graph, monkeypatch):
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: BAKERY_INTAKE.model_copy(
        update={"no_visitor_actions": True})}))
    result, config = start(graph, "a website for my bakery with our menu")
    assert pending(result)["type"] == "confirmation"                          # TC-01: no question asked
    result = graph.invoke(Command(resume={"decision": "cancel"}), config)
    assert result["control"].stage == Stage.CANCELLED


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


def test_the_model_can_refuse_what_the_code_guard_misses(graph, monkeypatch):               # D-255, layer 2
    refused = IntakeOutput(message_kind="prohibited", prohibited_category="scam", detected_language="en",
                           romanized=False, purpose_known=True, is_business=False)
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: refused}))
    result, _ = start(graph, "a lottery site where people pay to claim a prize they already won")
    assert result["clarification"].reply.kind == "prohibited"
    assert "trick people out of their money" in result["clarification"].reply.message


def clarification_now(graph, config):
    """The clarification state inside the paused sub-graph (the parent copy updates only when it ends)."""
    snap = graph.get_state(config, subgraphs=True)
    return next((t.state.values["clarification"] for t in snap.tasks if t.state), snap.values["clarification"])


def test_the_business_is_asked_before_the_other_questions(graph, monkeypatch):     # D-261
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: IntakeOutput(message_kind="website_request", detected_language="en", romanized=False,
                                   purpose_known=True, is_business=True, goal="Show my work and take bookings"),
        AnswerInterpretation: AnswerInterpretation(understood=True, business_type="event decorators"),
    }))
    result, config = start(graph, "show my work and tell people about my business and take bookings")
    q = pending(result)
    assert q["kind"] == "G" and q["number"] == 1 and q["allow_other_text"]
    result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "other",
                                          "text": "we decorate weddings and events"}), config)
    q = pending(result)
    assert not q or q.get("kind") != "G"    # asked once
    assert clarification_now(graph, config).business_type == "event decorators"


def test_not_a_business_is_not_asked_again(graph, monkeypatch):     # D-261
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: IntakeOutput(message_kind="website_request", detected_language="en", romanized=False,
                                   purpose_known=True, is_business=True, goal="Show my photos"),
    }))
    result, config = start(graph, "a website to show my photos")
    q = pending(result)
    assert q["kind"] == "G"
    result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "option",
                                          "option_ids": ["not-a-business"]}), config)
    assert clarification_now(graph, config).is_business is False
    q = pending(result)
    assert not q or q.get("kind") != "G"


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


@pytest.mark.parametrize("request_id", [r["id"] for r in OWNER_REQUESTS])
def test_each_owner_request_ends_as_expected(graph, monkeypatch, request_id):
    request = next(r for r in OWNER_REQUESTS if r["id"] == request_id)
    report, _, _ = run_owner_request(graph, monkeypatch, request)
    assert report["reached_summary"], report
    assert report["redundant"] == [], report                     # no question the owner's words already answer
    assert report["missing_lines"] == [] and report["missing_features"] == [] and report["not_asked"] == [], report
    assert report["missing_suggestions"] == [], report
    assert report["internal_notes"] == [], report                # nothing meant for developers is shown


def test_the_whole_set_scores_zero_redundant_questions_and_every_request_accounted_for(graph, monkeypatch):
    reports = [run_owner_request(graph, monkeypatch, r)[0] for r in OWNER_REQUESTS]
    assert len(reports) >= 12 and all(metrics.clean(r) for r in reports), [r for r in reports if not metrics.clean(r)]
    wanted = sum(len(r["expect"]["lines"]) for r in OWNER_REQUESTS)
    found = sum(int(r["accounted"].split("/")[0]) for r in reports)
    assert found == wanted                                       # 100% of the requests accounted for
    assert sum(len(r["redundant"]) for r in reports) == 0


def test_an_unlisted_internal_note_is_caught_by_the_measure():
    texts = ["Confirm how the component handles this.", "Fine words.", "see location-map", "turn off listings.visible"]
    assert metrics.internal_notes(texts) == [texts[0], texts[2], texts[3]]


def test_the_restaurant_request_is_summed_up_without_contradictions(graph, monkeypatch):
    """What the live run showed (fix round 1): nothing asked that the owner said, the hide wish covered by the existing
    field, no "Please check" note that repeats an Included line, no review choice the plan cannot build."""
    report, asked, screen = run_owner_request(graph, monkeypatch, next(r for r in OWNER_REQUESTS if r["id"] == "R1"))
    assert asked == []                                                   # not "how do visitors order", not "pick a time"
    assert [c["asked"] for c in screen["covered_notice"]] == ["make a menu item unavailable so it is hidden"]
    assert screen["please_check"] == []
    line = next(h for h in screen["heard"] if h["asked"] == "a form where customers add their reviews")
    assert line["status"] == "Not possible" and "planned for later" in line["detail"]
    assert [h["asked"] for h in screen["heard"]].count("Delivery and takeaway") == 1            # one line for it, not two
    assert not any("Delivery within 5 km" in a for a in screen["assumptions"])                  # the owner's own fact
    ids = {f["id"] for f in screen["features"]}
    assert "order-request" in ids and "contact-form" not in ids and "location-map" in ids       # no invented contact form
    assert not {"social-links"} & {e["id"] for e in screen["extras"]}


def test_a_choice_is_shown_in_the_owners_chosen_words(graph, monkeypatch):
    report, _, screen = run_owner_request(graph, monkeypatch, next(r for r in OWNER_REQUESTS if r["id"] == "R6"))
    line = next(h for h in screen["heard"] if h["asked"] == "Delivery and takeaway")
    assert line["status"] == "Your choice" and line["detail"] == "Customers choose pickup or delivery on the order form."


def test_a_change_keeps_the_theme_and_ticked_extras_the_owner_picked(graph, monkeypatch):
    """Friend test B3 (D-301): the owner picks a look, then uses "Change something": the look must not go back."""
    from agents.clarification.schemas import EditInterpretation
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: BAKERY_INTAKE, GeneratedTests: bakery_tests, BriefReview: BriefReview(),
        EditInterpretation: EditInterpretation(understood=True, style_hint="warmer"),
    }))
    result, config = start(graph, "a website for my bakery with our menu")
    q = pending(result)
    result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "option",
                                          "option_ids": ["order-request"]}), config)
    result, _ = data_questions(graph, result, config, answer=True)
    screen = pending(result)
    picked = next(th for th in screen["themes"] if th["id"] != screen["theme_selected"])
    extra = [e["id"] for e in screen["extras"][:1]]
    result = graph.invoke(Command(resume={"decision": "edit", "edit_text": "make it warmer",
                                          "theme_id": picked["id"], "ticked_extra_ids": extra}), config)
    again = pending(result)
    assert again["type"] == "confirmation"
    assert again["theme_selected"] == picked["id"]                      # not back to the default
    kept = {f["id"] for f in again.get("features", [])} if isinstance(again.get("features"), list) else set()
    assert not extra or extra[0] in kept or extra[0] not in {e["id"] for e in again["extras"]}   # an extra stays in the site


def test_a_typed_answer_to_which_did_you_mean_ends_the_question(graph, monkeypatch):
    """Friend test B6 (D-301): "None of these fit, I'll type my own" must not start the same question again."""
    two_ways = IntakeOutput(
        message_kind="website_request", detected_language="en", romanized=False, purpose_known=True, is_business=True,
        business_type="academy", goal="Show subjects and fees", items=[
            IntakeItem(fit_decision="fits", text="a table of subjects with monthly fees", kind="feature",
                       evidence="a table of subjects with monthly fees", candidate_feature_id="menu-catalog",
                       alternative_feature_id="services-price-list")])
    typed = AnswerInterpretation(understood=True, new_items=[
        IntakeItem(fit_decision="fits", text="A table of subjects with monthly fees", kind="feature",
                   evidence="subjects with monthly fees", candidate_feature_id="menu-catalog",
                   alternative_feature_id="services-price-list")])
    monkeypatch.setattr(nodes, "call_structured", fake_model({
        IntakeOutput: two_ways, AnswerInterpretation: typed, GeneratedTests: bakery_tests, BriefReview: BriefReview()}))
    # the old fixed question only asks with the wish talk off (D-310)
    result, config = start(graph, "a website for my academy with a table of subjects with monthly fees",
                           Limits(wish_talk=False))
    q = pending(result)
    if q["kind"] == "B":                                              # how visitors contact: not the point of this test
        from agents.clarification.slots import NO_VISITOR_ACTION
        result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "option",
                                              "option_ids": [NO_VISITOR_ACTION]}), config)
        q = pending(result)
    assert q["kind"] == "C"
    result = graph.invoke(Command(resume={"question_id": q["question_id"], "kind": "other",
                                          "text": "a table of subjects with monthly fees"}), config)
    q = pending(result)
    assert not q or q.get("kind") != "C"                              # asked once, not again
    items = clarification_now(graph, config).requested_items
    assert len(items) == 1 and items[0].resolution == "custom"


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
