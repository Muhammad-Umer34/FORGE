""""Connect Supabase" against a pretend Supabase: the approval round trip, the tokens, making a site's project,
sending exactly the SQL that was approved, and what happens when a step fails."""
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from lib import db, settings
from lib.backend import connect, provider
from test_api import drain, sign_up, studio  # noqa: F401  (studio is a fixture)

REF = "abcdefghijklmnopqrst"
FIRST, SECOND = "20260101000000_notes.sql", "20260102000000_more.sql"


class Supabase:
    """The few calls FORGE makes, with the rule that trips people up: a refresh token works once."""

    def __init__(self):
        self.n, self.refresh, self.access = 0, "", ""
        self.projects, self.sent, self.auth_config, self.calls = [], [], {}, []
        self.plan, self.healthy, self.refuse, self.project_status, self.created = "free", True, "", "ACTIVE_HEALTHY", {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        self.calls.append(f"{method} {path}")
        reply = lambda code, body=None: httpx.Response(code, json=body)
        if path == "/v1/oauth/token":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if form.get("code") != "good" and form.get("refresh_token") != (self.refresh or "none given"):
                return reply(400, {"message": "invalid grant"})
            self.n += 1
            self.refresh, self.access = f"refresh-{self.n}", f"access-{self.n}"
            return reply(201, {"access_token": self.access, "refresh_token": self.refresh, "expires_in": 86400})
        if path == "/v1/oauth/revoke":
            self.access = self.refresh = ""
            return httpx.Response(204)
        if request.headers["authorization"] != f"Bearer {self.access}":
            return reply(401, {"message": "Unauthorized"})
        body = json.loads(request.content) if request.content else {}
        if path == "/v1/projects":
            if method == "GET":
                return reply(200, self.projects)
            self.created = body
            self.projects.append({"ref": REF, "name": body["name"]})
            return reply(201, self.projects[-1])
        if path == "/v1/organizations":
            return reply(200, [{"id": "org", "slug": "org"}])
        if path == "/v1/organizations/org":
            return reply(200, {"plan": self.plan})
        if path == f"/v1/projects/{REF}":
            return reply(200, {"status": self.project_status})
        if self.project_status != "ACTIVE_HEALTHY":
            return reply(544, {"message": "connection timed out"})
        if path.endswith("/health"):
            return reply(200, [{"name": "db", "status": "ACTIVE_HEALTHY" if self.healthy else "COMING_UP"}])
        if path.endswith("/api-keys"):
            return reply(200, [{"type": "legacy", "api_key": "anon"}, {"type": "secret", "api_key": "sb_secret_x"},
                               {"type": "publishable", "api_key": "sb_publishable_owner"}])
        if path.endswith("/config/auth"):
            self.auth_config.update(body)
            return reply(200, {})
        if path.endswith("/database/migrations"):
            if method == "GET":
                return reply(200, [{"version": str(i), "name": m["name"]} for i, m in enumerate(self.sent)])
            if self.refuse and self.refuse in body["query"]:
                return reply(400, {"message": "syntax error"})
            self.sent.append(body)
            return reply(200, {})
        raise AssertionError(f"unexpected call {method} {path}")


@pytest.fixture
def supabase(monkeypatch):
    fake = Supabase()
    web = httpx.Client(transport=httpx.MockTransport(fake))
    monkeypatch.setattr(connect.httpx, "request", web.request)
    monkeypatch.setattr(connect.httpx, "post", web.post)
    monkeypatch.setattr(connect, "READY_PAUSE", 0)
    monkeypatch.setattr(settings, "SUPABASE_CLIENT_ID", "app")
    monkeypatch.setattr(settings, "SUPABASE_CLIENT_SECRET", "app-secret")
    monkeypatch.setattr(settings, "TEAM_DB_URL", "")
    monkeypatch.setattr(provider, "available", lambda: "")
    monkeypatch.setattr(provider, "check_project", lambda root, project: provider.Checked([], []))
    connect._started.clear()
    connect._going.clear()
    return fake


@pytest.fixture
def site(studio, supabase):  # noqa: F811
    """A built site with one migration, owned by an ordinary user (not a team member)."""
    sign_up(studio)
    db.run("UPDATE users SET is_team = 0")
    project_id = studio.post("/api/projects", json={"message": "A notes app", "mode": "quick"}).json()["project"]["id"]
    drain()
    folder = settings.PROJECTS / project_id / "supabase" / "migrations"
    folder.mkdir(parents=True)
    (folder / FIRST).write_text("CREATE TABLE notes (id int);", encoding="utf-8")
    return project_id


def approve(studio, project_id, code="good"):  # noqa: F811
    """Press Connect, approve at Supabase, come back. Returns where the browser ends."""
    out = studio.get(f"/api/supabase/connect?project_id={project_id}", follow_redirects=False)
    asked = parse_qs(urlparse(out.headers["location"]).query)
    assert out.status_code == 303 and asked["code_challenge_method"] == ["S256"]
    assert asked["redirect_uri"] == [f"{settings.API_URL}/api/supabase/callback"]
    back = studio.get(f"/api/supabase/callback?state={asked['state'][0]}" + (f"&code={code}" if code else "&error=access_denied"),
                      follow_redirects=False)
    return back.headers["location"], asked["state"][0]


def card(studio, project_id):  # noqa: F811
    return studio.get(f"/api/projects/{project_id}/database").json()


def push(studio, project_id, approval):  # noqa: F811
    return studio.post(f"/api/projects/{project_id}/database/push", json={"approval": approval})


def test_an_owner_connects_and_puts_the_database_live_in_their_own_account(studio, supabase, site):  # noqa: F811
    before, offer = card(studio, site), lambda: studio.get(f"/api/projects/{site}").json()["project"]["connect"]
    assert offer() == "first"
    assert before["supabase"] == {"available": True, "linked": False, "dashboard": ""} and not before["can_push"]
    assert push(studio, site, "").status_code == 403

    where, state = approve(studio, site)
    assert where == f"{settings.WEB_ORIGIN}/projects/{site}?supabase=connected"
    again = studio.get(f"/api/supabase/callback?state={state}&code=good", follow_redirects=False)
    assert again.headers["location"] == f"{settings.WEB_ORIGIN}/"                    # an answer counts once
    row = db.one("SELECT * FROM supabase_links")
    assert "access-" not in json.dumps(row) and "refresh-" not in json.dumps(row)    # stored encrypted

    assert offer() == ""
    seen = card(studio, site)
    assert seen["can_push"] and seen["sql"] == [{"name": FIRST, "sql": "CREATE TABLE notes (id int);"}]
    assert not supabase.projects                                                     # looking creates nothing
    assert "access-" not in json.dumps(seen) and "refresh-" not in json.dumps(seen)

    done = push(studio, site, seen["approval"]).json()
    assert done["just_applied"] == [FIRST] and done["connected"] and not done["can_push"] and done["applied"] == [FIRST]
    assert done["supabase"]["dashboard"].endswith(REF)
    assert supabase.created["name"] == f"forge-{site}" and supabase.created["data_api_revoke_default_privileges"] is True
    assert supabase.auth_config == {"mailer_autoconfirm": True, "site_url": settings.preview_url(site)}
    assert (settings.PROJECTS / site / ".env.local").read_text(encoding="utf-8") == (
        f"VITE_SUPABASE_URL=https://{REF}.supabase.co\nVITE_SUPABASE_PUBLISHABLE_KEY=sb_publishable_owner\n")

    # A later change: sent alone, to the same project, and the owner's own sign-in settings are left as they are.
    supabase.auth_config = {"mailer_autoconfirm": False}
    (settings.PROJECTS / site / "supabase" / "migrations" / SECOND).write_text("ALTER TABLE notes ADD t text;", encoding="utf-8")
    assert push(studio, site, card(studio, site)["approval"]).json()["just_applied"] == [SECOND]
    assert len(supabase.projects) == 1 and [m["name"] + ".sql" for m in supabase.sent] == [FIRST, SECOND]
    assert supabase.auth_config == {"mailer_autoconfirm": False}
    studio.post("/api/supabase/disconnect")
    assert offer() == "again"


def test_only_the_sql_that_was_shown_is_sent_and_only_when_it_passes(studio, supabase, site, monkeypatch):  # noqa: F811
    approve(studio, site)
    shown = card(studio, site)["approval"]
    (settings.PROJECTS / site / "supabase" / "migrations" / FIRST).write_text("DROP TABLE users;", encoding="utf-8")
    refused = push(studio, site, shown)
    assert refused.status_code == 409 and "not the ones you were shown" in refused.json()["detail"]
    monkeypatch.setattr(provider, "check_project", lambda root, project: provider.Checked(["no RLS"], []))
    assert "does not pass its checks" in push(studio, site, card(studio, site)["approval"]).json()["detail"]
    assert not supabase.projects and not supabase.sent


def test_nobody_can_answer_for_someone_else(studio, supabase, site):  # noqa: F811
    out = studio.get(f"/api/supabase/connect?project_id={site}", follow_redirects=False)
    state = parse_qs(urlparse(out.headers["location"]).query)["state"][0]
    studio.post("/api/auth/logout")
    assert studio.get(f"/api/supabase/callback?state={state}&code=good", follow_redirects=False).headers["location"].endswith("/login")
    sign_up(studio, "b@example.com")
    studio.get(f"/api/supabase/callback?state={state}&code=good", follow_redirects=False)
    assert not db.rows("SELECT * FROM supabase_links") and "POST /v1/oauth/token" not in supabase.calls
    assert studio.get(f"/api/supabase/connect?project_id={site}", follow_redirects=False).status_code == 404


def test_saying_no_or_a_bad_answer_connects_nothing(studio, supabase, site):  # noqa: F811
    assert approve(studio, site, code="")[0].endswith("?supabase=refused")
    assert approve(studio, site, code="bad")[0].endswith("?supabase=failed")
    assert not card(studio, site)["supabase"]["linked"]


def test_access_is_renewed_and_the_new_refresh_token_is_kept(studio, supabase, site):  # noqa: F811
    approve(studio, site)
    for expected in ("refresh-2", "refresh-3"):                    # twice: the second only works if the first was saved
        db.run("UPDATE supabase_links SET expires_at = ?", int(time.time()))
        assert connect._access(db.one("SELECT user_id FROM supabase_links")["user_id"]) == supabase.access
        assert supabase.refresh == expected
    supabase.refresh = supabase.access = "taken back"              # the owner removed FORGE in Supabase
    db.run("UPDATE supabase_sites SET configured = 1")
    db.run("INSERT INTO supabase_sites (project_id, ref, key, configured) VALUES (?,?,?,1)", site, REF, "k")
    ended = card(studio, site)
    assert "Connect Supabase again" in ended["problem"] and not ended["supabase"]["linked"] and not ended["can_push"]
    assert push(studio, site, "").status_code == 409


def test_disconnect_revokes_and_forgets(studio, supabase, site):  # noqa: F811
    approve(studio, site)
    assert studio.post("/api/supabase/disconnect").json() == {"ok": True}
    assert "POST /v1/oauth/revoke" in supabase.calls and not db.rows("SELECT * FROM supabase_links")


def test_a_paid_plan_is_never_charged(studio, supabase, site):  # noqa: F811
    supabase.plan = "pro"
    approve(studio, site)
    assert "free plan" in push(studio, site, card(studio, site)["approval"]).json()["detail"]
    assert "POST /v1/projects" not in supabase.calls


def test_a_try_that_broke_off_is_continued_and_never_makes_a_second_project(studio, supabase, site, monkeypatch):  # noqa: F811
    approve(studio, site)
    supabase.projects.append({"ref": REF, "name": f"forge-{site}"})          # made, but the answer was lost
    supabase.healthy = False
    monkeypatch.setattr(connect, "READY_SECONDS", -1)
    assert "still starting" in push(studio, site, card(studio, site)["approval"]).json()["detail"]
    supabase.healthy = True
    (settings.PROJECTS / site / "supabase" / "migrations" / SECOND).write_text("BROKEN", encoding="utf-8")
    supabase.refuse = "BROKEN"
    half = push(studio, site, card(studio, site)["approval"])
    assert half.status_code == 409 and f"1 earlier change(s) are live. Supabase refused {SECOND}" in half.json()["detail"]
    assert card(studio, site)["pending"] == [SECOND]
    supabase.refuse = ""
    assert push(studio, site, card(studio, site)["approval"]).json()["just_applied"] == [SECOND]
    assert "POST /v1/projects" not in supabase.calls and len(supabase.sent) == 2

    (settings.PROJECTS / site / ".env.local").unlink()                       # stopped before the site got its address
    late = card(studio, site)
    assert late["can_push"] and not late["pending"] and not late["connected"]
    assert push(studio, site, late["approval"]).json()["connected"]


def test_a_paused_project_and_two_clicks_are_explained(studio, supabase, site):  # noqa: F811
    approve(studio, site)
    approval = card(studio, site)["approval"]
    connect._going.add(site)
    assert "already going live" in push(studio, site, approval).json()["detail"]
    connect._going.clear()
    push(studio, site, approval)
    supabase.project_status = "INACTIVE"
    assert "paused" in card(studio, site)["problem"]


def test_publishing_moves_the_address_in_supabase(studio, supabase, site, monkeypatch):  # noqa: F811
    from lib.api import publish
    approve(studio, site)
    push(studio, site, card(studio, site)["approval"])
    db.run("UPDATE users SET is_team = 1")
    monkeypatch.setattr(publish, "publish", lambda project: "https://site.pages.dev")
    assert studio.post(f"/api/projects/{site}/publish").json()["published_url"] == "https://site.pages.dev"
    assert supabase.auth_config["site_url"] == "https://site.pages.dev"
