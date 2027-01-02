"""The studio's API on a throwaway database, with the build itself faked: sign-in, who may see what, the queue, the
two pauses, a restart between them, cancel, quotas, zip and publish."""
import json
import re
import time

import pytest
from fastapi.testclient import TestClient

from lib import db, settings
from lib.api import app as api
from lib.api import preview
from lib.backend import testdb
from lib.auth import accounts as auth
from lib.queue import worker
from lib.orchestrator import pipeline as flow


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """A clean database, a model key that looks set, and builds that need no model, browser or npm."""
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(settings, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(settings, "QUICK_BUILD", True)                     # builds without pauses, for the short tests
    monkeypatch.setattr(api.gateway, "key_problem", lambda: "")
    auth._recent.clear()

    restored.clear()

    class Box:
        def __init__(self, project): self.root = settings.PROJECTS / project
        def exec(self, command, timeout=0):
            (self.root / "dist").mkdir(parents=True, exist_ok=True)
            (self.root / "dist" / "index.html").write_text("<h1>built</h1>", encoding="utf-8")
            (self.root / "src").mkdir(exist_ok=True)
            (self.root / "src" / "App.tsx").write_text("export default 1", encoding="utf-8")
            return type("R", (), {"ok": True, "seconds": 0.1})()
        def stop(self): pass
        def head(self): return f"v{len(restored)}"
        def restore(self, sha, message, keep=()): restored.append(sha)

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


restored: list[str] = []          # the versions the fake sandbox was asked to bring back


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


@pytest.fixture
def inbox(monkeypatch):
    """Email is on, and the messages land here."""
    sent = []
    monkeypatch.setattr(settings, "SMTP_HOST", "mail.test")
    monkeypatch.setattr(auth.mailer, "deliver", sent.append)
    return sent


def token_in(mail) -> str:
    return re.search(r"#(\S+)", mail.get_body(("plain",)).get_content())[1]


def sign_in(client, password="long-enough"):
    return client.post("/api/auth/login", json={"email": "a@example.com", "password": password})


def test_a_new_account_confirms_its_email_first(studio, inbox):
    assert sign_up(studio).json() == {"confirm_email": True} and studio.get("/api/me").status_code == 401
    assert sign_in(studio).status_code == 403
    first = token_in(inbox[0])
    studio.post("/api/auth/resend", json={"email": "a@example.com"})
    assert studio.post("/api/auth/confirm", json={"token": first}).status_code == 400          # the newer link replaced it
    second = token_in(inbox[1])
    assert db.one("SELECT 1 FROM email_links WHERE token_hash = ?", second) is None            # only a hash is stored
    assert studio.post("/api/auth/reset", json={"token": second, "password": "another-one"}).status_code == 400   # wrong kind
    assert studio.post("/api/auth/confirm", json={"token": second}).status_code == 200
    assert studio.post("/api/auth/confirm", json={"token": second}).status_code == 400         # works once
    assert sign_in(studio).status_code == 200


def test_a_password_reset_signs_out_everywhere(studio, inbox):
    sign_up(studio)
    studio.post("/api/auth/confirm", json={"token": token_in(inbox[0])})
    sign_in(studio)
    other = TestClient(api.app)                                          # a second device, still signed in
    other.cookies = studio.cookies
    assert studio.post("/api/auth/forgot", json={"email": "nobody@example.com"}).json() == {"ok": True} and len(inbox) == 1
    studio.post("/api/auth/forgot", json={"email": "a@example.com"})
    token = token_in(inbox[1])
    assert studio.post("/api/auth/reset", json={"token": token, "password": "short"}).status_code == 400          # the link survives
    for _ in range(6):
        locked = sign_in(studio, "wrong-one")
    assert locked.status_code == 423
    fresh = TestClient(api.app)
    assert fresh.post("/api/auth/reset", json={"token": token, "password": "another-one"}).json()["email"] == "a@example.com"
    assert fresh.get("/api/me").status_code == 200 and other.get("/api/me").status_code == 401
    assert sign_in(studio).status_code == 400 and sign_in(studio, "another-one").status_code == 200               # unlocked
    db.run("UPDATE users SET confirmed = 1")
    studio.post("/api/auth/forgot", json={"email": "a@example.com"})
    db.run("UPDATE email_links SET expires_at = '2020-01-01'")
    assert studio.post("/api/auth/reset", json={"token": token_in(inbox[2]), "password": "third-one-x"}).status_code == 400


def test_wrong_passwords_lock_the_account_for_that_address(studio):
    sign_up(studio)
    assert [sign_in(studio, "wrong-one").status_code for _ in range(6)] == [400] * 5 + [423]
    assert sign_in(studio).status_code == 423                            # also with the right password
    assert auth.login("a@example.com", "long-enough", "elsewhere")       # the owner, from another address, still gets in


def test_an_older_database_keeps_its_accounts(studio, inbox):
    import sqlite3
    old = sqlite3.connect(settings.DB_PATH)
    old.execute("CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL, password_hash TEXT NOT NULL, "
                "is_team INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)")
    old.execute("INSERT INTO users VALUES ('u1', 'a@example.com', 'Ann', ?, 1, '2026-01-01')", (auth.hash_password("long-enough"),))
    old.commit(); old.close()
    assert sign_in(studio).json()["id"] == "u1"


def test_without_email_settings_nothing_is_asked(studio):
    assert studio.get("/api/health").json()["email_ready"] is False
    assert studio.post("/api/auth/forgot", json={"email": "a@example.com"}).status_code == 503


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
    from lib.agents import builder
    from lib.api import activity
    for name in [t.name for t in builder.ALL_TOOLS + [builder.EXPLAIN, builder.BROWSER, builder.DB_QUERY]]:
        # every tool has plain words, and none crashes the feed
        text = activity.describe({"kind": "tool", "name": name, "ok": True, "payload": {"arguments": {"query": "Menu"}}})
        assert name == "check" or (text and "_" not in text), name
    stream = studio.get(f"/api/runs/{run_id}/stream?after={feed[-2]['seq']}").text
    assert stream.count("event: activity") == 1 and '"status": "done"' in stream and stream.rstrip().endswith('{"status": "done"}')
    project = studio.get(f"/api/projects/{project_id}").json()["project"]
    assert project["built"] and project["preview_url"] == f"http://p-{project_id}.localhost:8100"


def test_try_again_keeps_the_request_and_the_questions(studio, monkeypatch):
    sign_up(studio)
    made = studio.post("/api/projects", json={"message": "A shop"}).json()
    project, first = made["project"]["id"], made["run"]["id"]
    state = {"message": "A shop", "kind": "new_site", "answers": "Which pages? Menu", "next": "end", "build": {"status": "failed", "gate_ok": False}}
    db.run("UPDATE runs SET status = 'failed', state = ? WHERE id = ?", json.dumps(state), first)
    again = lambda: studio.post(f"/api/projects/{project}/runs", json={"message": "ignored", "retry": True}).json()["id"]
    second = again()
    drain()
    run = studio.get(f"/api/runs/{second}").json()
    assert run["message"] == "A shop" and run["status"] == "done" and "Menu" in run["summary"]      # no second round of questions
    db.run("UPDATE runs SET status = 'failed', state = '{}' WHERE id = ?", second)                    # it stopped before a plan
    third = again()
    drain()
    assert studio.get(f"/api/runs/{third}").json()["waiting"] == "questions"


def test_a_running_build_is_queued_again_after_a_restart(studio, monkeypatch):
    sign_up(studio)
    run_id = studio.post("/api/projects", json={"message": "A page", "mode": "quick"}).json()["run"]["id"]
    db.run("UPDATE runs SET status = 'running' WHERE id = ?", run_id)      # the server died mid-build
    monkeypatch.setattr(worker, "_loop", lambda: None)             # no real worker in tests
    worker.start()
    assert db.one("SELECT status FROM runs WHERE id = ?", run_id)["status"] == "queued"
    drain()
    assert studio.get(f"/api/runs/{run_id}").json()["status"] == "done"   # quick mode: no questions, no approval


def test_a_site_is_not_named_after_the_link_line(studio):
    sign_up(studio)
    name = lambda message: studio.post("/api/projects", json={"message": message}).json()["project"]["name"]
    assert name("A burger page\n\nWebsite to follow: www.crusty.example") == "A burger page"
    assert name("Website to follow: www.crusty.example") == "Like www.crusty.example"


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


def test_questions_do_not_use_up_builds(studio, monkeypatch):
    sign_up(studio)
    db.run("UPDATE users SET is_team = 0")
    monkeypatch.setattr(settings, "BUILDS_PER_DAY", 1)
    monkeypatch.setattr(settings, "QUESTIONS_PER_DAY", 2)
    monkeypatch.setattr(settings, "RUNS_PER_MINUTE", 50)
    project_id = studio.post("/api/projects", json={"message": "One", "mode": "quick"}).json()["project"]["id"]
    drain()
    left = lambda: studio.get("/api/me").json()["builds_left_today"]
    ask = lambda **more: studio.post(f"/api/projects/{project_id}/runs", json={"message": "Which pages?", **more})
    assert left() == 0 and studio.post("/api/projects", json={"message": "Two"}).status_code == 429 and ask(retry=True).status_code == 429
    for _ in range(2):                                                    # without builds the owner can still ask
        db.run("UPDATE runs SET status = 'answered', state = ? WHERE id = ?", json.dumps({"kind": "question"}), ask().json()["id"])
    monkeypatch.setattr(settings, "BUILDS_PER_DAY", 2)
    assert left() == 1                                                    # the two questions are not builds
    monkeypatch.setattr(settings, "BUILDS_PER_DAY", 1)
    assert "today's 1 builds" in ask().json()["detail"]                    # but they have a limit of their own
    db.run("UPDATE users SET is_team = 1")
    assert ask().status_code == 200


def test_a_request_is_measured_against_the_ones_before_it(studio, monkeypatch):
    """Two requests sent for the last build: the first gets it, not neither."""
    sign_up(studio)
    db.run("UPDATE users SET is_team = 0")
    monkeypatch.setattr(settings, "BUILDS_PER_DAY", 2)
    first, last = (studio.post("/api/projects", json={"message": m}).json()["run"]["id"] for m in ("One", "Two"))
    user = db.one("SELECT * FROM users")
    assert [auth.builds_left(user, before=first), auth.builds_left(user, before=last), auth.builds_left(user)] == [2, 1, 0]


def test_too_many_sign_in_tries_are_slowed(studio):
    for _ in range(10):
        studio.post("/api/auth/login", json={"email": "x@example.com", "password": "nope-nope"})
    assert studio.post("/api/auth/login", json={"email": "x@example.com", "password": "nope-nope"}).status_code == 429


def test_quick_mode_uses_the_router_only_once_a_site_exists(monkeypatch):
    """So "which pages do I have?" on a quick-built site is answered, and the first build stays the plain baseline."""
    from lib.api.app import RunBody, _config
    monkeypatch.setattr(settings, "QUICK_BUILD", True)
    body = RunBody(message="Which pages does my site have?", mode="quick")
    assert _config(body, has_site=True).agents.router and not _config(body, has_site=False).agents.router
    assert not _config(body, has_site=True).agents.planner


@pytest.mark.parametrize("missing", ["", "PostgREST is not on this computer"])
def test_sites_start_with_rows_only_where_the_preview_can_show_them(monkeypatch, missing):
    monkeypatch.setattr(testdb, "problem", lambda: missing)
    assert api._config(api.RunBody(message="A menu")).content is not bool(missing)


def test_quick_build_switched_off_sends_everything_to_the_full_team(studio, monkeypatch):
    monkeypatch.setattr(settings, "QUICK_BUILD", False)
    sign_up(studio)
    assert studio.get("/api/me").json()["quick_build"] is False
    run = studio.post("/api/projects", json={"message": "A page", "mode": "quick", "questions": False}).json()["run"]
    assert run["mode"] == "full"
    drain()
    assert studio.get(f"/api/runs/{run['id']}").json()["waiting"] == "plan"


def test_the_owner_can_go_back_to_an_earlier_version(studio):
    sign_up(studio)
    made = studio.post("/api/projects", json={"message": "A page", "mode": "quick"}).json()
    first, project_id = made["run"]["id"], made["project"]["id"]
    assert studio.post(f"/api/runs/{first}/restore").status_code == 409            # not built yet: nothing to go back to
    drain()
    assert studio.get(f"/api/runs/{first}").json()["version"] == "v0"
    second = studio.post(f"/api/projects/{project_id}/runs", json={"message": "Make it blue", "mode": "quick"}).json()["id"]
    assert "in progress" in studio.post(f"/api/runs/{first}/restore").json()["detail"]
    drain()
    back = studio.post(f"/api/runs/{first}/restore").json()
    assert back["kind"] == "restore" and back["message"] == 'Go back to the site as it was after: "A page"'
    drain()
    done = studio.get(f"/api/runs/{back['id']}").json()
    assert done["status"] == "done" and done["version"] == "v0" and "back to how it was" in done["summary"] and done["cost_usd"] == 0
    assert restored == ["v0"] and second                                           # the first run's version, no model call
    texts = [i["text"] for i in studio.get(f"/api/runs/{back['id']}/activity").json()["items"]]
    assert texts == ["Brought back the earlier version", "Preview is ready"]

    studio.post("/api/auth/logout")
    sign_up(studio, "b@example.com")
    assert studio.post(f"/api/runs/{first}/restore").status_code == 404            # never someone else's site


def test_only_a_team_member_can_put_a_database_live_and_only_a_tested_one(studio, monkeypatch):
    from lib.backend import hosted, provider
    sign_up(studio)                                                        # the team's account
    project_id = studio.post("/api/projects", json={"message": "A notes app", "mode": "quick"}).json()["project"]["id"]
    drain()
    assert studio.get(f"/api/projects/{project_id}/database").json()["has_database"] is False
    folder = settings.PROJECTS / project_id / "supabase" / "migrations"
    folder.mkdir(parents=True)
    (folder / "20260101000000_notes.sql").write_text("CREATE TABLE notes (id int);", encoding="utf-8")
    monkeypatch.setattr(settings, "TEAM_DB_URL", "")
    assert "not set up" in studio.get(f"/api/projects/{project_id}/database").json()["problem"]
    assert studio.post(f"/api/projects/{project_id}/database/push").status_code == 503

    monkeypatch.setattr(settings, "TEAM_DB_URL", "postgresql://team")
    monkeypatch.setattr(hosted, "status", lambda root, project: 1 / 0)      # any surprise on the server
    broken = studio.get(f"/api/projects/{project_id}/database", headers={"Origin": settings.WEB_ORIGIN})
    assert broken.status_code == 500 and "Something went wrong" in broken.json()["detail"]
    assert broken.headers["access-control-allow-origin"] == settings.WEB_ORIGIN     # so the studio can read the words

    sent = []
    monkeypatch.setattr(settings, "TEAM_SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setattr(settings, "TEAM_SUPABASE_KEY", "sb_publishable_demo")
    monkeypatch.setattr(hosted, "status", lambda root, project: {"applied": sent[:], "other_project": "",
                                                                 "pending": [] if sent else ["20260101000000_notes.sql"]})
    monkeypatch.setattr(hosted, "push", lambda root, project: sent.append("20260101000000_notes.sql") or sent[:])
    monkeypatch.setattr(provider, "available", lambda: "")
    monkeypatch.setattr(provider, "check_project", lambda root, project: provider.Checked(["'notes' has no rows after seeding"], []))
    card = studio.get(f"/api/projects/{project_id}/database").json()
    assert card["can_push"] and card["pending"] == ["20260101000000_notes.sql"] and not card["connected"]
    refused = studio.post(f"/api/projects/{project_id}/database/push")
    assert refused.status_code == 409 and "does not pass its checks" in refused.json()["detail"] and not sent

    monkeypatch.setattr(provider, "check_project", lambda root, project: provider.Checked([], []))
    done = studio.post(f"/api/projects/{project_id}/database/push").json()
    assert done["just_applied"] == ["20260101000000_notes.sql"] and done["connected"] and not done["can_push"]
    assert "sb_publishable_demo" in (settings.PROJECTS / project_id / ".env.local").read_text(encoding="utf-8")

    db.run("UPDATE users SET is_team = 0")                                 # a tester sees the rules, never the button
    assert "Only team members" in studio.get(f"/api/projects/{project_id}/database").json()["problem"]
    assert studio.post(f"/api/projects/{project_id}/database/push").status_code == 403
