"""Phase 4 (D-404): spend a paused run did not save, fix calls that read only what they fix, progress events."""
from types import SimpleNamespace

from agents.state import UsageSummary
from backend.services import call_records


def _snap(total, inner=None):
    tasks = [SimpleNamespace(state=SimpleNamespace(values={"usage": UsageSummary(estimated_cost_usd=inner)}))] \
        if inner is not None else []
    return SimpleNamespace(values={"usage": UsageSummary(estimated_cost_usd=total)}, tasks=tasks)


def test_saved_spend_adds_a_paused_subgraph_to_the_run_total():
    assert call_records.saved_spend(_snap(0.25)) == 0.25
    assert call_records.saved_spend(_snap(0.25, 0.1)) == 0.35
    assert call_records.saved_spend(SimpleNamespace(values={}, tasks=())) == 0.0


def test_a_fix_round_reads_only_the_half_its_problems_are_about():
    from agents.planning.nodes import _design
    from agents.state import PlanningState
    p = PlanningState(site_design={"pages": []}, data_design={"entities": []})
    assert _design(p, ["1: two pages share /menu"]) == {"site": {"pages": []}}
    assert _design(p, ["27: the rule names a field that is not there"]) == {"data": {"entities": []}}
    both = {"site": {"pages": []}, "data": {"entities": []}}
    assert _design(p, ["1: x", "27: y"]) == both
    assert _design(p, ["8: a form is not connected"]) == both                 # forms touch both halves
    assert _design(p, ["9b: a part reads a private table"]) == both
    assert _design(p, ["without a number"]) == both
    assert _design(p) == both                                                 # a user's change sees everything


# ---------------------------------------------------------------- progress lines and background steps
import asyncio  # noqa: E402

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import backend.routes.requests as routes  # noqa: E402
from backend.services import progress_log  # noqa: E402


def _events_client() -> TestClient:
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes._owned_request] = lambda request_id: request_id
    return TestClient(app)


EVENTS = "/api/projects/00000000-0000-0000-0000-000000000000/requests/{}/events"


def test_line_ids_keep_growing_when_a_new_step_starts_and_old_lines_are_dropped(monkeypatch):
    monkeypatch.setattr(progress_log, "MAX_LINES", 3)
    progress_log.fresh("req_ids")
    for n in range(5):
        progress_log.add("req_ids", {"n": n})
    assert [i for i, _ in progress_log.lines_after("req_ids", 0)] == [3, 4, 5]     # the newest 3 keep their ids
    progress_log.fresh("req_ids")                                                  # a new chat turn
    progress_log.add("req_ids", {"n": 5})
    assert progress_log.lines_after("req_ids", 5) == [(6, {"n": 5})]


def test_a_reader_that_reconnects_gets_only_the_lines_after_its_last_id():
    progress_log.fresh("req_again")
    for n in range(3):
        progress_log.add("req_again", {"n": n})
    body = _events_client().get(EVENTS.format("req_again"), headers={"Last-Event-ID": "2"}).text
    assert 'id: 3\ndata: {"n": 2}' in body and '"n": 1' not in body
    assert body.rstrip().endswith("event: end\ndata: {}")


def test_a_waiting_reader_is_woken_by_the_next_line_not_a_timer():
    from backend.services import requests as service

    async def scenario():
        async with service.one_step_at_a_time("req_wake"):
            progress_log.fresh("req_wake")
            woken = progress_log.reader("req_wake")
            later = asyncio.get_running_loop().call_later(0.01, progress_log.add, "req_wake", {"n": 1})
            await asyncio.wait_for(woken.wait(), 0.5)
            later.cancel()
            progress_log.leave("req_wake", woken)
        assert progress_log._readers.get("req_wake") is None

    asyncio.run(scenario())


def test_planning_steps_send_progress_events_of_the_shared_shape():
    from typing import TypedDict

    from langgraph.graph import END, START, StateGraph

    from agents.orchestrator.progress import ProgressEvent
    from agents.planning.graph import PLAN_STEPS, _reporting

    class S(TypedDict):
        x: int

    g = StateGraph(S)
    g.add_node("design_site", _reporting("design_site", lambda s: {"x": s["x"] + 1}))
    g.add_edge(START, "design_site")
    g.add_edge("design_site", END)
    events = list(g.compile().stream({"x": 1}, stream_mode="custom"))
    assert events == [ProgressEvent(stage="plan", step="design_site", label="Designing your pages", done=1,
                                    total=PLAN_STEPS).model_dump()]
    assert _reporting("design_site", lambda s: {"x": 2})({"x": 1}) == {"x": 2}     # outside a graph: no event


@pytest.fixture
def chat_setup(monkeypatch):
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    from agent_fakes import ScriptedModel, steps
    from agents.state import msgpack_allowlist
    from backend.core.config import settings
    from test_chat_agent_graph import SAVE_BAKERY, SAVE_ORDERS, ask
    from test_chat_api import make_graph, script_and_fakes
    monkeypatch.setattr(settings, "FORGE_CHAT_AGENT", True)
    monkeypatch.setattr(settings, "FORGE_ASYNC_STEPS", True)
    script_and_fakes(monkeypatch, ScriptedModel(*steps(SAVE_BAKERY, SAVE_ORDERS, ask("Pick up or delivery?", "Pick up",
                                                                                         "Delivery"))))
    return make_graph(InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist())))


def test_a_new_request_answers_at_once_and_the_chat_turn_runs_in_the_background(chat_setup, monkeypatch):
    from test_chat_api import URL, client_for

    async def scenario():
        async with client_for(chat_setup, monkeypatch) as client:
            made = (await client.post(URL, json={"prompt": "I run a bakery. Orders on the site."})).json()
            rid = made["request_id"]
            assert made["status"] == "processing" and made["data"]["message"] == routes._READING
            assert (await client.get(f"{URL}/{rid}")).json()["status"] == "processing"   # nothing saved yet: working
            await asyncio.gather(*list(routes._background))
            after = (await client.get(f"{URL}/{rid}")).json()
            assert after["status"] == "needs_clarification" and after["data"]["quick_replies"] == ["Pick up", "Delivery"]
            assert rid not in routes._working_as

    asyncio.run(scenario())


def test_the_studio_can_ask_whether_its_preview_still_runs(monkeypatch):
    from agents import preview
    monkeypatch.setitem(preview._stopped, "req_gone", "too_many_previews")
    body = _events_client().get("/api/projects/00000000-0000-0000-0000-000000000000/requests/req_gone/preview").json()
    assert body == {"running": False, "url": None, "stopped": "too_many_previews"}
