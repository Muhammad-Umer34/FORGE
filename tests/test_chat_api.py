"""
Forge-chatbot plan Day 6 (D-316): the API side of the clarification chat. The real orchestrator graph runs with a saved
checkpoint (in memory) and a scripted model; the database parts of the routes are replaced by small stand-ins, so no
database and no model call are needed.
"""
import asyncio
import functools
import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from fastapi import FastAPI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from agent_fakes import ScriptedModel, say, steps
from agents import gateway
from agents.clarification import nodes
from agents.clarification.schemas import GeneratedTests, PromiseFindings
from agents.orchestrator import build_forge_graph
from agents.state import msgpack_allowlist
import backend.routes.requests as routes
from backend.core.config import settings
from backend.core.deps import get_verified_user_id
from backend.db.session import get_session
from backend.services import limits
from backend.services import requests as service
from test_chat_agent_graph import SAVE_BAKERY, SAVE_ORDERS, SUMMARY, ask
from test_clarification_flow import bakery_tests, fake_model

REQUEST = "I run a small bakery in Johar Town. People should order cakes on the site."


def sync(test):
    """Runs an async test (the project has no async test plugin; the other API tests use asyncio.run too)."""
    @functools.wraps(test)
    def run(*args, **kwargs):
        return asyncio.run(test(*args, **kwargs))
    return run


def make_graph(saver):
    return build_forge_graph().compile(checkpointer=saver)


@pytest.fixture
def saver():
    return InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=msgpack_allowlist()))


@asynccontextmanager
async def client_for(graph, monkeypatch):
    """The requests router on the given graph; the database calls are replaced, the rest is real."""
    async def nothing(*args, **kwargs):
        return None

    async def true(*args, **kwargs):
        return True

    for name in ("start_request", "sync_status"):
        monkeypatch.setattr(service, name, nothing)
    monkeypatch.setattr(service, "record_status", true)
    monkeypatch.setattr(limits, "take", nothing)
    monkeypatch.setattr(limits, "give_back", nothing)
    monkeypatch.setattr(routes, "_call_recorder", nothing)
    app = FastAPI()
    app.include_router(routes.router)
    app.state.forge_graph = graph
    app.dependency_overrides[get_session] = lambda: None
    app.dependency_overrides[get_verified_user_id] = lambda: uuid.uuid4()
    app.dependency_overrides[routes._owned_request] = lambda request_id: request_id
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=30) as client:
        yield client


def script_and_fakes(monkeypatch, script: ScriptedModel):
    monkeypatch.setattr(gateway, "_agent_once", script)
    monkeypatch.setattr(nodes, "call_structured", fake_model({PromiseFindings: PromiseFindings(), GeneratedTests: bakery_tests}))


URL = "/api/projects/00000000-0000-0000-0000-000000000001/requests"


@sync
async def test_the_chat_runs_through_the_api_and_a_message_continues_it(saver, monkeypatch):
    monkeypatch.setattr(settings, "FORGE_CHAT_AGENT", True)
    script = ScriptedModel(*steps(SAVE_BAKERY, SAVE_ORDERS, ask("Pick up or delivery?", "Pick up", "Delivery")),
                           say("", SUMMARY))
    script_and_fakes(monkeypatch, script)
    async with client_for(make_graph(saver), monkeypatch) as client:
        made = (await client.post(URL, json={"prompt": REQUEST})).json()
        rid = made["request_id"]
        assert made["status"] == "needs_clarification" and made["data"]["type"] == "chat"
        assert made["data"]["quick_replies"] == ["Pick up", "Delivery"] and made["data"]["messages"][0]["text"] == REQUEST
        assert routes.progress[rid] == [] or all(e["agent"] == "clarification" for e in routes.progress[rid])

        wrong = await client.post(f"{URL}/{rid}/answer", json={"question_id": "q", "kind": "you_decide"})
        assert wrong.status_code == 409                                     # a chat is not answered like a question
        assert (await client.post(f"{URL}/{rid}/message", json={"text": "   "})).status_code == 422

        done = (await client.post(f"{URL}/{rid}/message", json={"text": "Pick up"})).json()
        assert done["status"] == "awaiting_confirmation" and done["data"]["type"] == "confirmation"
        assert any(f["id"] == "order-request" for f in done["data"]["features"])
        again = await client.post(f"{URL}/{rid}/message", json={"text": "one more thing"})
        assert again.status_code == 409                                     # the summary is not a chat turn


@sync
async def test_the_waiting_chat_is_still_there_after_a_restart(saver, monkeypatch):
    monkeypatch.setattr(settings, "FORGE_CHAT_AGENT", True)
    script_and_fakes(monkeypatch, ScriptedModel(*steps(SAVE_BAKERY, SAVE_ORDERS, ask("Pick up or delivery?", "Pick up", "Delivery"))))
    async with client_for(make_graph(saver), monkeypatch) as client:
        rid = (await client.post(URL, json={"prompt": REQUEST})).json()["request_id"]
    script_and_fakes(monkeypatch, ScriptedModel(say("", SUMMARY)))
    async with client_for(make_graph(saver), monkeypatch) as client:         # a new server process, the same saved run
        seen = (await client.get(f"{URL}/{rid}")).json()
        assert seen["status"] == "needs_clarification" and seen["data"]["type"] == "chat"
        assert seen["data"]["messages"][-1]["text"] == "Pick up or delivery?"
        done = (await client.post(f"{URL}/{rid}/message", json={"text": "Delivery please"})).json()
        assert done["data"]["type"] == "confirmation"


@sync
async def test_a_change_on_the_summary_goes_back_into_the_chat(saver, monkeypatch):
    monkeypatch.setattr(settings, "FORGE_CHAT_AGENT", True)
    script = ScriptedModel(*steps(SAVE_BAKERY, SAVE_ORDERS, SUMMARY),
                           say("", ask("Should the gallery show your cakes or your shop?", "Cakes", "Shop")))
    script_and_fakes(monkeypatch, script)
    async with client_for(make_graph(saver), monkeypatch) as client:
        made = (await client.post(URL, json={"prompt": REQUEST})).json()
        rid = made["request_id"]
        assert made["data"]["type"] == "confirmation" and "edit" in made["data"]["actions"]
        moved = (await client.post(f"{URL}/{rid}/confirmation", json={"decision": "edit", "edit_text": "add a gallery"})).json()
        assert moved["status"] == "needs_clarification" and moved["data"]["type"] == "chat"
        assert [m["who"] for m in moved["data"]["messages"]] == ["owner", "forge", "owner", "forge"]
        assert moved["data"]["messages"][2]["text"] == "add a gallery"


@sync
async def test_progress_lines_say_what_was_checked_and_saved(saver, monkeypatch):
    monkeypatch.setattr(settings, "FORGE_CHAT_AGENT", True)
    script = ScriptedModel(say("", ("look_up", {"kind": "limit", "need": "accept card payments"}), SAVE_BAKERY),
                           say("", ask("Is pay on delivery all right?", "Yes")))
    script_and_fakes(monkeypatch, script)
    async with client_for(make_graph(saver), monkeypatch) as client:
        rid = (await client.post(URL, json={"prompt": REQUEST})).json()["request_id"]
    lines = [e["message"] for e in routes.progress[rid]]
    assert lines == ["Checking: accept card payments", "Saved: bakery. Take cake orders"]


@sync
async def test_with_the_switch_off_the_old_questions_still_run(saver, monkeypatch):
    from agents.clarification.schemas import IntakeOutput
    from test_clarification_flow import BAKERY_INTAKE
    monkeypatch.setattr(settings, "FORGE_CHAT_AGENT", False)      # whatever .env says
    monkeypatch.setattr(nodes, "call_structured", fake_model({IntakeOutput: BAKERY_INTAKE}))
    async with client_for(make_graph(saver), monkeypatch) as client:
        made = (await client.post(URL, json={"prompt": "a bakery website with our menu"})).json()
        assert made["status"] == "needs_clarification" and made["data"]["type"] == "question"
        assert (await client.post(f"{URL}/{made['request_id']}/message", json={"text": "hello"})).status_code == 409


def test_the_run_config_carries_the_switch_and_the_chat_model(monkeypatch):
    monkeypatch.setattr(settings, "FORGE_CHAT_AGENT", True)
    config = routes._run_config()
    assert config.limits.chat_agent is True and "clarification_chat" in config.model_per_task
    assert config.prompt_versions["clarification.chat"] == "v1.4"
    monkeypatch.setattr(settings, "FORGE_CHAT_AGENT", False)
    assert routes._run_config().limits.chat_agent is False


def test_a_chat_message_may_be_as_long_as_the_first_request():
    """D-332: a real message of about 560 characters was refused with "at most 500 characters"."""
    from agents.clarification.schemas import ChatAnswer
    from agents.clarification.prompts import MAX_PROMPT_CHARS
    assert ChatAnswer(text="x" * 560).text
    import pytest
    with pytest.raises(ValueError):
        ChatAnswer(text="x" * (MAX_PROMPT_CHARS + 1))
