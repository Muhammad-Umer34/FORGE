"""The build runs its agents side by side (D-253, FR-05): the data branch and the frontend overlap in time, the
Integration Agent waits for both, and a database failure lets the frontend finish while integration reports it."""
import threading
import time
from datetime import datetime, timezone

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from agents import file_store
from agents.database_generator import agent as database_agent
from agents.frontend_generator import agent as frontend_agent
from agents.orchestrator import build_forge_graph
from agents.state import AgentArtifacts, RequestInfo, Stage, UsageSummary, initial_state
from test_backend_agent import salon_plan


@pytest.fixture
def build(monkeypatch):
    monkeypatch.setattr(file_store, "_active", file_store.MemoryFileStore())
    graph = build_forge_graph().compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "parallel-test"}}
    state = initial_state(RequestInfo(request_id="req_parallel", user_id="u", project_id="not-a-uuid", prompt="x",
                                      created_at=datetime.now(timezone.utc)))
    state["plan"] = salon_plan()
    state["control"].stage = Stage.GENERATING
    graph.update_state(config, state, as_node="after_planning")

    def run():
        events = [chunk for _, chunk in graph.stream(None, config, stream_mode=["custom"])]
        return graph.get_state(config).values, events
    return run


def _timed(real, spans, name, seconds=0.6):
    def run(*args, **kwargs):
        start = time.monotonic()
        time.sleep(seconds)                                  # stands in for the slow part of each agent
        out = real(*args, **kwargs)
        spans[name] = (start, time.monotonic(), threading.get_ident())
        return out
    return run


def test_the_data_branch_and_the_frontend_run_side_by_side(build, monkeypatch):
    spans = {}
    monkeypatch.setattr(database_agent, "run", _timed(database_agent.run, spans, "database"))
    monkeypatch.setattr(frontend_agent, "run", _timed(frontend_agent.run, spans, "frontend"))
    values, events = build()
    (d0, d1, dt), (f0, f1, ft) = spans["database"], spans["frontend"]
    assert d0 < f1 and f0 < d1 and dt != ft                  # the two spans overlap, on two threads
    arts = values["artifacts"]
    assert {a: arts[a].status for a in arts} == {"database": "done", "backend": "done", "frontend": "done",
                                                 "integration": "done"}
    lines = [e["message"] for e in events if e.get("message")]
    assert lines[-1] == "Your site is ready"                 # said once, after integration
    assert any(m.startswith("Integration: 3 parts joined") for m in lines)


def test_a_database_failure_lets_the_frontend_finish_and_integration_reports_it(build, monkeypatch):
    def broken(*args, **kwargs):
        raise database_agent.DatabaseBuildError("rule test failed")
    monkeypatch.setattr(database_agent, "run", broken)
    values, events = build()
    arts = values["artifacts"]
    assert arts["frontend"].status == "done" and arts["database"].status == "failed"
    assert arts["integration"].status == "failed" and "backend" not in arts
    lines = [e["message"] for e in events if e.get("message")]
    assert any("database part did not finish" in m for m in lines) and "Your site is ready" not in lines


def test_the_usage_of_both_branches_adds_up(build, monkeypatch):
    real = frontend_agent.run

    def costly(*args, **kwargs):
        arts, usage = real(*args, **kwargs)
        return arts, UsageSummary(calls=usage.calls + 2, estimated_cost_usd=usage.estimated_cost_usd + 0.01)
    monkeypatch.setattr(frontend_agent, "run", costly)
    values, _ = build()
    assert values["usage"].calls == 2 and isinstance(values["artifacts"]["frontend"], AgentArtifacts)


def test_a_failed_build_is_reported_as_failed_and_can_be_tried_again(monkeypatch):
    """Friend test A2, A3 (D-298): the saved run says the build failed, in plain words, and a second try starts the
    build again from the saved plan and ends well once the cause is gone."""
    from backend.routes.requests import build_outcome

    monkeypatch.setattr(file_store, "_active", file_store.MemoryFileStore())
    graph = build_forge_graph().compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "retry-test"}}
    state = initial_state(RequestInfo(request_id="req_retry", user_id="u", project_id="not-a-uuid", prompt="x",
                                      created_at=datetime.now(timezone.utc)))
    state["plan"] = salon_plan()
    state["control"].stage = Stage.GENERATING
    graph.update_state(config, state, as_node="after_planning")
    assert build_outcome(graph.get_state(config).values) is None            # nothing has been built yet

    real = database_agent.run

    def broken(*args, **kwargs):
        raise database_agent.DatabaseBuildError("sample rows refused")
    monkeypatch.setattr(database_agent, "run", broken)
    list(graph.stream(None, config, stream_mode=["custom"]))
    outcome = build_outcome(graph.get_state(config).values)
    assert outcome["status"] == "failed"
    assert "keeps its orders" in outcome["reason"] and "FORGE bug" not in outcome["reason"]
    assert ".tsx" not in outcome["reason"] and "FORGE_RULE" not in outcome["reason"]

    monkeypatch.setattr(database_agent, "run", real)                         # the cause is gone
    fresh = {a: AgentArtifacts(agent=a, status="pending") for a in ("database", "backend", "frontend", "integration")}
    graph.update_state(config, {"artifacts": fresh}, as_node="after_planning")   # what the retry route does
    list(graph.stream(None, config, stream_mode=["custom"]))
    assert build_outcome(graph.get_state(config).values) == {"status": "done", "reason": ""}


def test_a_failed_planning_is_planned_again_from_the_saved_summary_without_the_chat(monkeypatch):
    """D-327: "Try again" after a planning failure goes back to the planning step with the confirmed brief; it does not
    start a new request from the first chat message."""
    from agents.state import ControlState, FailureInfo, PlanningState
    from backend.routes.requests import _envelope
    from test_planning import salon_brief

    graph = build_forge_graph().compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "retry-plan-test"}}
    state = initial_state(RequestInfo(request_id="req_rp", user_id="u", project_id="not-a-uuid", prompt="hi",
                                      created_at=datetime.now(timezone.utc)))
    state["clarification"].status = "done"
    state["brief"] = salon_brief()
    state["planning"] = PlanningState(status="failed", failure=FailureInfo(
        node="design_site", category="system", message="We could not finish planning your site.", at=datetime.now(timezone.utc)))
    state["control"].stage, state["control"].failed = Stage.FAILED, True
    graph.update_state(config, state, as_node="after_planning")
    values = graph.get_state(config).values
    envelope = _envelope("req_rp", values, [])
    assert envelope.status == "failed" and envelope.data["can_retry_plan"] is True

    control = values["control"].model_copy(deep=True)
    control.stage, control.failed, control.failure_reason = Stage.RETRIEVING, False, ""
    graph.update_state(config, {"planning": PlanningState(), "control": control}, as_node="after_clarification")
    assert graph.get_state(config).next == ("retrieval",)                      # the next step is planning, not the chat
    assert graph.get_state(config).values["clarification"].status == "done"    # the chat is kept
