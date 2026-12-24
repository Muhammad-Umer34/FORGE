"""The agentic API route (D-482) with the pipeline and the database replaced: who may start, see and download a run."""
import io
import time
import uuid
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core.deps import get_current_user_id, get_verified_user_id
from backend.db.session import get_session
from backend.routes import agentic

ALICE, BOB = uuid.uuid4(), uuid.uuid4()


@pytest.fixture
def api(monkeypatch, tmp_path):
    who = {"id": ALICE}
    app = FastAPI()
    app.include_router(agentic.router)
    app.state.agentic_sessionmaker = object()
    for dep in (get_current_user_id, get_verified_user_id):
        app.dependency_overrides[dep] = lambda: who["id"]
    app.dependency_overrides[get_session] = lambda: None

    async def nothing(*_, **__):
        return []
    monkeypatch.setattr(agentic.limits, "take", nothing)
    monkeypatch.setattr(agentic.run_events, "events_of", nothing)
    monkeypatch.setattr(agentic, "PROJECTS", tmp_path)
    monkeypatch.setattr(agentic, "open_sandbox", lambda kind, project: agentic_sandbox(tmp_path, project))
    monkeypatch.setattr(agentic.settings, "FORGE_SPEND_CAP_USD", 0)
    agentic._RUNS.clear()

    def build(message, config, project, run_id, *sinks):
        box = agentic_sandbox(tmp_path, project)
        box.write_file("src/App.tsx", f"// {message}")
        sinks[0]({"run_id": run_id, "seq": 1, "role": "run", "kind": "finished", "name": "", "ok": True,
                  "at": "2026-12-25T00:00:00+00:00", "elapsed_s": 0, "payload": {}})
        return {"status": "done", "summary": "Built.", "sandbox": config.sandbox}
    monkeypatch.setattr(agentic, "run_project", build)
    with TestClient(app) as client:          # one event loop for the whole test, as on the server
        client.who = who
        yield client


def agentic_sandbox(root, project):
    from agents.agentic.sandbox import LocalSandbox
    box = LocalSandbox(project, root / project)
    box.root.mkdir(parents=True, exist_ok=True)
    if not (box.root / ".git").exists():
        box.git("init", "-q")
    return box


def wait(client, run_id):
    for _ in range(100):
        body = client.get(f"/agentic/runs/{run_id}").json()
        if body["status"] not in ("queued", "running"):
            return body
        time.sleep(0.05)
    raise AssertionError("the run never ended")


def test_an_owner_starts_a_run_and_downloads_the_site(api):
    started = api.post("/agentic/runs", json={"message": "A page for my bakery"})
    assert started.status_code == 202 and started.json()["project"].startswith(f"u{ALICE.hex}-")
    run_id = started.json()["run_id"]
    assert wait(api, run_id)["result"]["summary"] == "Built."
    archive = zipfile.ZipFile(io.BytesIO(api.get(f"/agentic/runs/{run_id}/zip").content))
    assert archive.read("src/App.tsx") == b"// A page for my bakery"


def test_nobody_else_sees_the_run_or_uses_the_project(api):
    started = api.post("/agentic/runs", json={"message": "A page for my bakery"}).json()
    wait(api, started["run_id"])
    api.who["id"] = BOB
    assert api.get(f"/agentic/runs/{started['run_id']}").status_code == 404
    assert api.get(f"/agentic/runs/{started['run_id']}/zip").status_code == 404
    assert api.post("/agentic/runs", json={"message": "Make it red", "project": started["project"]}).status_code == 404
    assert api.post("/agentic/runs", json={"message": "Make it red", "project": "../../etc"}).status_code == 404


def test_a_crashed_build_is_a_failed_run_not_a_hanging_one(api, monkeypatch):
    def crash(*_, **__):
        raise RuntimeError("docker is not running")
    monkeypatch.setattr(agentic, "run_project", crash)
    monkeypatch.setattr(agentic.run_events.RunEventWriter, "__call__", lambda self, event: None)
    run_id = api.post("/agentic/runs", json={"message": "A page for my bakery"}).json()["run_id"]
    body = wait(api, run_id)
    assert body["status"] == "failed" and "RuntimeError" in body["result"]["failure"]
    assert api.get(f"/agentic/runs/{run_id}/zip").status_code == 409
