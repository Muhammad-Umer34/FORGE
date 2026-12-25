"""The studio's API on a throwaway database, with the build itself faked: sign-in, who may see what, the queue, the
two pauses, a restart between them, cancel, quotas, zip and publish."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from lib import db, settings
from lib.api import app as api
from lib.api import preview
from lib.auth import service as auth
from lib.queue import worker
from lib.orchestrator import run as flow


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """A clean database, a model key that looks set, and builds that need no model, browser or npm."""
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(settings, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(api.gateway, "key_problem", lambda: "")
    auth._recent.clear()

    class Box:
        def __init__(self, project): self.root = settings.PROJECTS / project
        def exec(self, command, timeout=0):
            (self.root / "dist").mkdir(parents=True, exist_ok=True)
            (self.root / "dist" / "index.html").write_text("<h1>built</h1>", encoding="utf-8")
            (self.root / "src").mkdir(exist_ok=True)
            (self.root / "src" / "App.tsx").write_text("export default 1", encoding="utf-8")
            return type("R", (), {"ok": True, "seconds": 0.1})()
        def stop(self): pass

    def questions(state, ctx):
        asked = [{"text": "Which pages?", "options": ["Home", "Menu"]}] if ctx.config.agents.questions else []
        return {"questions": asked, "kind": "new_site"}

    def build(state, ctx):
        ctx.runlog.add("turn_start", role="builder")
        return {"status": "done", "summary": f"Built with: {state.get('answers', 'no answers')}"}

    steps = {"route": (questions, lambda s, c: "answers"), "answers": (flow.answers, lambda s, c: "plan"),
             "plan": (lambda s, c: {"plan": "1 page(s)", "plan_view": {"pages": []}, "plans": s.get("plans", 0) + 1}, lambda s, c: "approve"),
             "approve": (flow.approve, flow._after_approve), "build": (build, lambda s, c: "end")}
    monkeypatch.setattr(flow, "STEPS", steps)
    monkeypatch.setattr(worker, "open_sandbox", lambda kind, project: Box(project))
    monkeypatch.setattr(worker, "_thread", None)
    return TestClient(api.app)


def drain():
    """Run the queue by hand until nothing is queued (the tests have no worker thread)."""
    while run := db.one("SELECT * FROM runs WHERE status = 'queued' ORDER BY queued_at LIMIT 1"):
        db.run("UPDATE runs SET status = 'running' WHERE id = ?", run["id"])
        worker.run_one(run)


def sign_up(client, email="a@example.com"):
    return client.post("/api/auth/register", json={"email": email, "name": "Ann", "password": "long-enough"})


def test_sign_in_rules(studio):
    assert studio.get("/api/me").status_code == 401
    assert studio.get("/api/health").json()["first_account"] is True
    assert sign_up(studio).json()["is_team"] is True                      # the first account is the team's
    assert "already exists" in sign_up(studio).json()["detail"]
    assert "8 characters" in studio.post("/api/auth/register", json={"email": "b@example.com", "name": "B", "password": "short"}).json()["detail"]
    studio.post("/api/auth/logout")
    assert studio.get("/api/me").status_code == 401
    assert studio.post("/api/auth/login", json={"email": "a@example.com", "password": "wrong-one"}).status_code == 400
    assert studio.post("/api/auth/login", json={"email": "A@Example.com", "password": "long-enough"}).json()["email"] == "a@example.com"
    assert "password" not in json.dumps(studio.get("/api/me").json())


def test_invite_code_is_asked_only_when_set(studio, monkeypatch):
    monkeypatch.setattr(settings, "INVITE_CODE", "open-sesame")
    assert studio.get("/api/health").json()["invite_needed"] is True
    assert "invite code" in sign_up(studio).json()["detail"]
    assert studio.post("/api/auth/register", json={"email": "a@example.com", "name": "A", "password": "long-enough", "invite": "open-sesame"}).status_code == 200


def test_a_build_pauses_twice_and_survives_a_restart(studio):
    sign_up(studio)
    made = studio.post("/api/projects", json={"message": "A landing page for a bakery"}).json()
    run_id, project_id = made["run"]["id"], made["project"]["id"]
    assert made["run"]["status"] == "queued" and made["project"]["name"] == "A landing page for a bakery"
    assert studio.post(f"/api/projects/{project_id}/runs", json={"message": "again"}).status_code == 409
    drain()
    run = studio.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "waiting" and run["waiting"] == "questions" and run["questions"][0]["options"] == ["Home", "Menu"]
    assert studio.post(f"/api/runs/{run_id}/plan", json={"approved": True}).status_code == 409     # not that pause

    db._ready.clear()                                                    # "restart": nothing but the database is kept
    assert studio.post(f"/api/runs/{run_id}/answers", json={"answers": ["Home"]}).json()["status"] == "queued"
    drain()
    run = studio.get(f"/api/runs/{run_id}").json()
    assert run["waiting"] == "plan" and run["plan"] == {"pages": []} and run["plan_changes_left"] == 1
    assert studio.post(f"/api/runs/{run_id}/plan", json={"approved": False, "change": ""}).status_code == 400
    studio.post(f"/api/runs/{run_id}/plan", json={"approved": False, "change": "Add a menu page"})
    drain()
    assert studio.get(f"/api/runs/{run_id}").json()["plan_changes_left"] == 0
    studio.post(f"/api/runs/{run_id}/plan", json={"approved": True})
    drain()
    run = studio.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "done" and "Which pages? Home" in run["summary"]

    feed = studio.get(f"/api/runs/{run_id}/activity").json()["items"]
    assert [i["seq"] for i in feed] == sorted({i["seq"] for i in feed})  # numbering carried on across the pauses
    assert any(i["text"] == "Waiting for your answers" for i in feed) and feed[-1]["text"] == "Preview is ready"
    stream = studio.get(f"/api/runs/{run_id}/stream?after={feed[-2]['seq']}").text
    assert stream.count("event: activity") == 1 and '"status": "done"' in stream and stream.rstrip().endswith('{"status": "done"}')
    project = studio.get(f"/api/projects/{project_id}").json()["project"]
    assert project["built"] and project["preview_url"] == f"http://p-{project_id}.localhost:8100"


def test_a_running_build_is_queued_again_after_a_restart(studio, monkeypatch):
    sign_up(studio)
    run_id = studio.post("/api/projects", json={"message": "A page", "mode": "quick"}).json()["run"]["id"]
    db.run("UPDATE runs SET status = 'running' WHERE id = ?", run_id)      # the server died mid-build
    monkeypatch.setattr(worker, "_loop", lambda: None)             # no real worker in tests
    worker.start()
    assert db.one("SELECT status FROM runs WHERE id = ?", run_id)["status"] == "queued"
    drain()
    assert studio.get(f"/api/runs/{run_id}").json()["status"] == "done"   # quick mode: no questions, no approval


def test_users_never_see_each_others_work(studio):
    sign_up(studio)
    made = studio.post("/api/projects", json={"message": "Mine", "mode": "quick"}).json()
    drain()
    studio.post("/api/auth/logout")
    assert sign_up(studio, "b@example.com").json()["is_team"] is False
    project_id, run_id = made["project"]["id"], made["run"]["id"]
    assert studio.get("/api/projects").json() == []
    for path in (f"/api/projects/{project_id}", f"/api/projects/{project_id}/zip", f"/api/projects/{project_id}/files",
                 f"/api/runs/{run_id}", f"/api/runs/{run_id}/log", f"/api/runs/{run_id}/stream"):
        assert studio.get(path).status_code == 404, path
    assert studio.post(f"/api/runs/{run_id}/cancel").status_code == 404
    assert studio.delete(f"/api/projects/{project_id}").status_code == 404


def test_quota_cancel_zip_and_publish(studio, monkeypatch):
    sign_up(studio)                                                       # team: no daily limit
    studio.post("/api/auth/logout")
    sign_up(studio, "b@example.com")
    monkeypatch.setattr(settings, "BUILDS_PER_DAY", 2)
    first = studio.post("/api/projects", json={"message": "One"}).json()
    drain()
    assert studio.post(f"/api/runs/{first['run']['id']}/cancel").json()["status"] == "cancelled"   # while it waited
    second = studio.post("/api/projects", json={"message": "Two", "mode": "quick"}).json()
    drain()
    assert "today's 2 builds" in studio.post("/api/projects", json={"message": "Three"}).json()["detail"]
    assert studio.get("/api/me").json()["builds_left_today"] == 0
    project_id = second["project"]["id"]
    assert studio.get(f"/api/projects/{project_id}/files").json() == ["src/App.tsx"]
    assert studio.get(f"/api/projects/{project_id}/file", params={"path": "../t.db"}).status_code == 400
    zipped = studio.get(f"/api/projects/{project_id}/zip")
    assert zipped.content[:2] == b"PK" and "two.zip" in zipped.headers["content-disposition"]
    assert studio.post(f"/api/projects/{project_id}/publish").status_code == 403          # a tester may not publish
    db.run("UPDATE users SET is_team = 1 WHERE email = 'b@example.com'")
    assert "not set up" in studio.post(f"/api/projects/{project_id}/publish").json()["detail"]
    site = TestClient(preview.app)
    assert "built" in site.get("/menu", headers={"host": f"p-{project_id}.localhost:8100"}).text    # any page: the app
    assert site.get("/x.js", headers={"host": f"p-{project_id}.localhost:8100"}).status_code == 404
    assert site.get("/", headers={"host": "p-nothere.localhost:8100"}).status_code == 404
    assert site.get("/..%2f..%2ft.db", headers={"host": f"p-{project_id}.localhost:8100"}).status_code == 404


def test_too_many_sign_in_tries_are_slowed(studio):
    for _ in range(10):
        studio.post("/api/auth/login", json={"email": "x@example.com", "password": "nope-nope"})
    assert studio.post("/api/auth/login", json={"email": "x@example.com", "password": "nope-nope"}).status_code == 429


def test_quick_mode_uses_the_router_only_once_a_site_exists():
    """So "which pages do I have?" on a quick-built site is answered, and the first build stays the plain baseline."""
    from lib.api.app import RunBody, _config
    body = RunBody(message="Which pages does my site have?", mode="quick")
    assert _config(body, has_site=True).agents.router and not _config(body, has_site=False).agents.router
    assert not _config(body, has_site=True).agents.planner
