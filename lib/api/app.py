"""
The studio's API. Every route but sign-in needs the session cookie, and every project and run is looked up together
with its owner, so one user never sees another's work.

A build is a run: POST makes it and puts it in the queue, the events stream shows it live, and when the run waits
(questions, plan approval) the owner's answer is posted and the run is queued again.
"""
import io
import json
import logging
import threading
import time
import uuid
import zipfile
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field

from lib import capture, db, settings
from lib.orchestrator import pipeline
from lib.api import activity, publish
from lib.auth import accounts as auth
from lib.auth import links, mailer
from lib.backend import connect, hosted, previews, provider, testdb
from lib.backend.access_matrix import can_move, has_content
from lib.models import gateway
from lib.models.config import AgenticConfig, Agents, single_agent
from lib.queue import worker
from lib.sandbox.sandbox import safe_rel

MAX_MESSAGE = 4400                 # 4000 in the studio's box, and its "Website to follow" line


@asynccontextmanager
async def lifespan(app: FastAPI):
    threading.Thread(target=testdb.clear_leftovers, daemon=True).start()
    worker.start()
    yield


class PlainErrors:
    """An unexpected error becomes a 500 with words. It sits inside the CORS layer, so the studio can read it; without
    this the browser hides the answer and the studio could only say "the builder is not reachable"."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        started = False

        async def watched(message):
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.inner(scope, receive, watched)
        except Exception:
            logging.getLogger("builder.api").exception("%s %s failed", scope["method"], scope["path"])
            if started:                             # a stream that broke half way: nothing more can be said
                raise
            answer = JSONResponse({"detail": "Something went wrong on the server. Please try again."}, status_code=500)
            await answer(scope, receive, send)


app = FastAPI(title="Builder API", lifespan=lifespan)
app.add_middleware(PlainErrors)                     # added first, so CORS wraps it
app.add_middleware(CORSMiddleware, allow_origins=[settings.WEB_ORIGIN], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


def fail(status: int, message: str) -> HTTPException:
    return HTTPException(status, message)


# ---------------------------------------------------------------- who is asking
def current_user(request: Request) -> dict:
    user = auth.user_of(request.cookies.get(auth.COOKIE))
    if not user:
        raise fail(401, "Please sign in.")
    return user


def _own_project(project_id: str, user: dict) -> dict:
    project = db.one("SELECT * FROM projects WHERE id = ? AND user_id = ?", project_id, user["id"])
    if not project:
        raise fail(404, "There is no such project.")
    return project


def _own_run(run_id: str, user: dict) -> dict:
    run = db.one("SELECT * FROM runs WHERE id = ? AND user_id = ?", run_id, user["id"])
    if not run:
        raise fail(404, "There is no such build.")
    return run


# ---------------------------------------------------------------- sign-in
class RegisterBody(BaseModel):
    email: str = Field(max_length=200)
    name: str = Field(max_length=80)
    password: str = Field(max_length=200)
    invite: str = Field("", max_length=100)


class LoginBody(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class EmailBody(BaseModel):
    email: str = Field(max_length=200)


class ConfirmBody(BaseModel):
    token: str = Field(max_length=100)


class ResetBody(ConfirmBody):
    password: str = Field(max_length=200)


def _signed_in(response: Response, user: dict) -> dict:
    response.set_cookie(auth.COOKIE, auth.start_session(user["id"]), max_age=settings.SESSION_DAYS * 86400,
                        httponly=True, samesite="lax", secure=settings.WEB_ORIGIN.startswith("https"))
    return me(user)


def _client(request: Request) -> str:
    return request.client.host if request.client else ""


def _slow_down(request: Request, what: str) -> None:
    if auth.too_many(f"{what}:{_client(request)}", 10):
        raise fail(429, "Too many tries. Wait a minute and try again.")


@app.get("/api/health")
def health() -> dict:
    """What the sign-in pages and the studio need before anyone is signed in."""
    template = (settings.TEMPLATE / "node_modules" / "vite").is_dir()
    return {"ok": True, "invite_needed": bool(settings.INVITE_CODE), "model_problem": gateway.key_problem(),
            "template_problem": "" if template else "The site template's packages are not installed. Run setup again.",
            "first_account": db.one("SELECT 1 FROM users") is None, "email_ready": mailer.ready(),
            "database_builds": bool(settings.CHECK_DB_URL)}


@app.post("/api/auth/register")
def register(body: RegisterBody, request: Request, response: Response, later: BackgroundTasks) -> dict:
    """Signs the new account in, or, when the studio can send email, sends the link that confirms its address."""
    _slow_down(request, "register")
    try:
        user = auth.register(body.email, body.name, body.password, body.invite)
    except auth.AuthError as error:
        raise fail(error.status, str(error)) from None
    if user["confirmed"]:
        return _signed_in(response, user)
    _email_link(user, "confirm", later)
    return {"confirm_email": True}


@app.post("/api/auth/login")
def login(body: LoginBody, request: Request, response: Response) -> dict:
    _slow_down(request, "login")
    try:
        return _signed_in(response, auth.login(body.email, body.password, _client(request)))
    except auth.AuthError as error:
        raise fail(error.status, str(error)) from None


def _email_link(user: dict, purpose: str, later: BackgroundTasks) -> None:
    if token := links.create(user["id"], purpose):
        later.add_task(mailer.send_confirm if purpose == "confirm" else mailer.send_reset, user, token)


def _needs_email() -> None:
    if not mailer.ready():
        raise fail(503, "This studio cannot send email yet. Ask the person who runs it.")


# The next two answer the same whether or not the address has an account.
@app.post("/api/auth/resend")
def resend(body: EmailBody, request: Request, later: BackgroundTasks) -> dict:
    _slow_down(request, "email")
    _needs_email()
    if user := db.one("SELECT * FROM users WHERE email = ? AND confirmed = 0", body.email.strip().lower()):
        _email_link(user, "confirm", later)
    return {"ok": True}


@app.post("/api/auth/forgot")
def forgot(body: EmailBody, request: Request, later: BackgroundTasks) -> dict:
    _slow_down(request, "email")
    _needs_email()
    if user := db.one("SELECT * FROM users WHERE email = ?", body.email.strip().lower()):
        _email_link(user, "reset", later)
    return {"ok": True}


@app.post("/api/auth/confirm")
def confirm(body: ConfirmBody, request: Request) -> dict:
    _slow_down(request, "link")
    try:
        links.confirm(body.token)
    except auth.AuthError as error:
        raise fail(error.status, str(error)) from None
    return {"ok": True}


@app.post("/api/auth/reset")
def reset(body: ResetBody, request: Request, response: Response) -> dict:
    _slow_down(request, "link")
    try:
        return _signed_in(response, links.reset(body.token, body.password))
    except auth.AuthError as error:
        raise fail(error.status, str(error)) from None


@app.post("/api/auth/logout")
def logout(request: Request, response: Response) -> dict:
    if token := request.cookies.get(auth.COOKIE):
        auth.end_session(token)
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(user: dict = Depends(current_user)) -> dict:
    return {**auth.public(user), "builds_left_today": auth.builds_left(user), "builds_per_day": settings.BUILDS_PER_DAY,
            "can_publish": bool(user["is_team"]), "quick_build": settings.QUICK_BUILD, "links": settings.LINKS}


# ---------------------------------------------------------------- projects
def _run_view(run: dict) -> dict:
    state = json.loads(run["state"] or "{}")
    view = {k: run[k] for k in ("id", "project_id", "message", "status", "waiting", "summary", "failure", "requests",
                                "tokens", "cost_usd", "seconds", "created_at", "finished_at")}
    view["mode"] = json.loads(run["config"]).get("name", "full")
    view["kind"] = state.get("kind", "")
    view["version"] = state.get("version") or ""          # the version this request left; "" when it left none
    view["queue_position"] = worker.position(run["id"]) if run["status"] == "queued" else 0
    view["questions"] = state.get("questions", []) if run["waiting"] == "questions" else []
    view["plan"] = state.get("plan_view") if run["waiting"] == "plan" or state.get("plan_view") else None
    view["plan_text"] = state.get("plan", "")
    view["plan_changes_left"] = max(0, 2 - state.get("plans", 0))
    qa = state.get("qa") or {}
    view["buttons"] = state.get("buttons", [])            # under an answer (guide.buttons)
    view["result"] = {"tests_passed": qa.get("steps_passed"), "tests_total": qa.get("steps_total"),
                      "look_score": qa.get("judge_score"), "qa_rounds": state.get("round", 0),
                      "accessibility_serious": sum(1 for v in qa.get("axe") or [] if v.get("impact") in ("serious", "critical"))
                      } if qa else None
    return view


def _project_view(project: dict) -> dict:
    return {"id": project["id"], "name": project["name"], "built": bool(project["built"]),
            "published_url": project["published_url"], "created_at": project["created_at"],
            "updated_at": project["updated_at"],
            "preview_url": settings.preview_url(project["id"]) if project["built"] else ""}


class RunBody(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE)
    mode: str = Field("full", pattern="^(full|quick)$")
    questions: bool = True             # full mode: may the Planner ask before planning
    retry: bool = False                # "Try again": go on from the last build of this project, which did not work


class ProjectBody(RunBody):
    pass


class RenameBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)


def _config(body: RunBody, has_site: bool = False) -> AgenticConfig:
    """The studio's two modes are two run configs, the same two the evaluation compares. With settings.QUICK_BUILD
    off, every request goes to the full team, also a change to a site that was once built quickly."""
    if body.mode == "quick" and settings.QUICK_BUILD:
        config = single_agent()
        config.agents.router = has_site      # so a question about a built site is answered, not treated as a change
    else:
        config = AgenticConfig(name="full", agents=Agents(questions=body.questions), approve="ask")
    config.sandbox = settings.SANDBOX
    config.backend = bool(settings.CHECK_DB_URL) and not provider.available()    # Phase 2: on when the check database answers
    config.content = config.content and not testdb.problem()      # without PostgREST the preview could not show the rows
    return config


def _start_run(project_id: str, user: dict, body: RunBody, start: dict | None = None) -> dict:
    """`start`: the state of a run that does not begin with reading the message."""
    if problem := gateway.key_problem():
        raise fail(503, problem)
    if auth.too_many(f"run:{user['id']}", settings.RUNS_PER_MINUTE):
        raise fail(429, "You are starting builds very fast. Wait a minute and try again.")
    # What a message to an existing site asks for is only known when it has been read: without builds it may still be a question (pipeline.route).
    may_be_question = not body.retry and not start and db.one("SELECT 1 FROM runs WHERE project_id = ?", project_id) and auth.may_ask(user)
    if auth.builds_left(user) == 0 and not may_be_question:
        raise fail(429, f"You have used today's {settings.BUILDS_PER_DAY} builds. The count resets at midnight UTC.")
    if db.one("SELECT 1 FROM runs WHERE project_id = ? AND status IN ('queued', 'running', 'waiting')", project_id):
        raise fail(409, "This project already has a build in progress. Wait for it to finish, or stop it.")
    run_id, now, state = uuid.uuid4().hex[:12], db.now(), start or {}
    last = body.retry and db.one("SELECT * FROM runs WHERE project_id = ? AND status IN ('failed', 'cancelled') "
                                 "ORDER BY created_at DESC, rowid DESC LIMIT 1", project_id)
    if last:
        body = body.model_copy(update={"message": last["message"], "questions": json.loads(last["config"])["agents"]["questions"]})
        state = pipeline.go_on(json.loads(last["state"] or "{}"))
    db.run("INSERT INTO runs (id, project_id, user_id, message, status, config, state, created_at, queued_at) VALUES (?,?,?,?,?,?,?,?,?)",
           run_id, project_id, user["id"], body.message.strip(), "queued",
           _config(body, (settings.PROJECTS / project_id / "dist").is_dir()).model_dump_json(), json.dumps(state, ensure_ascii=False), now, now)
    db.run("UPDATE projects SET updated_at = ? WHERE id = ?", now, project_id)
    worker.enqueue(run_id)
    return _run_view(db.one("SELECT * FROM runs WHERE id = ?", run_id))


@app.get("/api/projects")
def list_projects(user: dict = Depends(current_user)) -> list[dict]:
    found = db.rows("SELECT p.*, (SELECT status FROM runs r WHERE r.project_id = p.id ORDER BY created_at DESC, rowid DESC LIMIT 1) AS last_status "
                    "FROM projects p WHERE user_id = ? ORDER BY updated_at DESC", user["id"])
    return [{**_project_view(p), "last_status": p["last_status"] or ""} for p in found]


@app.post("/api/projects")
def create_project(body: ProjectBody, user: dict = Depends(current_user)) -> dict:
    """A new project and its first build, from one description."""
    project_id, now = "s" + uuid.uuid4().hex[:11], db.now()
    followed = capture.link_field(body.message)
    words = " ".join(body.message.replace(f"{capture.FIELD} {followed}", "").split()) or f"Like {followed}"
    name = words[:48].rsplit(" ", 1)[0] if len(words) > 48 else words
    db.run("INSERT INTO projects (id, user_id, name, created_at, updated_at) VALUES (?,?,?,?,?)", project_id, user["id"],
           name or "New site", now, now)
    try:
        run = _start_run(project_id, user, body)
    except HTTPException:
        db.run("DELETE FROM projects WHERE id = ?", project_id)
        raise
    return {"project": _project_view(db.one("SELECT * FROM projects WHERE id = ?", project_id)), "run": run}


@app.get("/api/projects/{project_id}")
def get_project(project_id: str, user: dict = Depends(current_user)) -> dict:
    project = _own_project(project_id, user)
    runs = db.rows("SELECT * FROM runs WHERE project_id = ? ORDER BY created_at, rowid", project_id)
    return {"project": {**_project_view(project), "connect": connect.missing(project_id, user["id"]),
                        "admin": previews.has_admin(project_id)}, "runs": [_run_view(r) for r in runs]}


@app.patch("/api/projects/{project_id}")
def rename_project(project_id: str, body: RenameBody, user: dict = Depends(current_user)) -> dict:
    _own_project(project_id, user)
    db.run("UPDATE projects SET name = ? WHERE id = ?", body.name.strip(), project_id)
    return _project_view(db.one("SELECT * FROM projects WHERE id = ?", project_id))


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str, user: dict = Depends(current_user)) -> dict:
    """Removes the project from the studio. shortcut: its folder stays under data/projects until someone deletes it
    by hand (its preview database goes at once), so a mistaken delete can still be rescued; add a cleanup job when disk space matters."""
    _own_project(project_id, user)
    if db.one("SELECT 1 FROM runs WHERE project_id = ? AND status = 'running'", project_id):
        raise fail(409, "Stop the build that is running before you delete the project.")
    db.run("DELETE FROM projects WHERE id = ?", project_id)
    if has_content(settings.PROJECTS / project_id):
        try:
            previews.remove(project_id)
        except Exception:                                    # the project is gone for its owner either way
            logging.getLogger("builder.api").exception("the preview database of %s was not deleted", project_id)
    return {"ok": True}


@app.post("/api/projects/{project_id}/runs")
def start_run(project_id: str, body: RunBody, user: dict = Depends(current_user)) -> dict:
    _own_project(project_id, user)
    return _start_run(project_id, user, body)


def _site_files(project_id: str) -> list[str]:
    root = settings.PROJECTS / project_id
    skip = {"node_modules", "dist", ".git", "qa"}
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                  if p.is_file() and not skip & set(p.relative_to(root).parts))


@app.get("/api/projects/{project_id}/files")
def list_files(project_id: str, user: dict = Depends(current_user)) -> list[str]:
    _own_project(project_id, user)
    return _site_files(project_id)


@app.get("/api/projects/{project_id}/file")
def read_file(project_id: str, path: str, user: dict = Depends(current_user)) -> dict:
    _own_project(project_id, user)
    try:
        target = settings.PROJECTS / project_id / safe_rel(path)
    except Exception:
        raise fail(400, "That is not a file of this site.") from None
    if not target.is_file() or target.stat().st_size > 400_000:
        raise fail(404, "That file cannot be shown.")
    return {"path": path, "content": target.read_text(encoding="utf-8", errors="replace")}


_SHOWN = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}


@app.get("/api/projects/{project_id}/image")
def read_image(project_id: str, path: str, user: dict = Depends(current_user)) -> Response:
    """A photo of the site for the Code tab. Never SVG: opened by itself, an SVG may run script on this address."""
    _own_project(project_id, user)
    try:
        target = settings.PROJECTS / project_id / safe_rel(path)
    except Exception:
        raise fail(400, "That is not a file of this site.") from None
    kind = _SHOWN.get(target.suffix.lower())
    if not kind or not target.is_file():
        raise fail(404, "That image cannot be shown.")
    return Response(target.read_bytes(), media_type=kind, headers={"X-Content-Type-Options": "nosniff"})


@app.get("/api/projects/{project_id}/zip")
def download_zip(project_id: str, user: dict = Depends(current_user)) -> Response:
    """The site's source, ready for `npm install` and `npm run dev` anywhere."""
    project = _own_project(project_id, user)
    root, buffer = settings.PROJECTS / project_id, io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel in _site_files(project_id):
            archive.write(root / rel, rel)
    name = "".join(c if c.isalnum() else "-" for c in project["name"].lower()).strip("-")[:40] or "site"
    return Response(buffer.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})


@app.post("/api/projects/{project_id}/publish")
def publish_project(project_id: str, user: dict = Depends(current_user)) -> dict:
    project = _own_project(project_id, user)
    if not user["is_team"]:
        raise fail(403, "Only team members can publish a site to the public web. You can download it as a zip.")
    if not project["built"]:
        raise fail(409, "Build the site before publishing it.")
    if previews.uses(project_id):                            # its pages would ask the preview on this server for their data
        raise fail(409, "Put the database live before you publish this site. Until then only the preview can save data.")
    if has_content(settings.PROJECTS / project_id):          # visitors must never get a page without its tables
        data = connect.overview(project_id, user)
        if data["problem"] or not data["supabase"]["linked"]:
            raise fail(409, f"Not published: FORGE could not check that the database has everything this version needs. {data['problem']}".strip())
        if data["pending"]:
            raise fail(409, "Not published: database changes are waiting. Open Details, put them live, then publish.")
    try:
        url = publish.publish(project_id)
    except publish.PublishError as error:
        raise fail(503, str(error)) from None
    db.run("UPDATE projects SET published_url = ? WHERE id = ?", url, project_id)
    if not connect.set_address(user["id"], project_id, url):
        logging.getLogger("builder.api").warning("published %s, but its Supabase project kept the old address", project_id)
    return {"published_url": url}


@app.post("/api/projects/{project_id}/admin")
def open_admin(project_id: str, user: dict = Depends(current_user)) -> dict:
    """A link that works once and opens the admin page of the site's preview, signed in."""
    project = _own_project(project_id, user)
    if not project["built"] or not previews.has_admin(project_id):
        raise fail(409, "This site has no admin panel in its preview.")
    return {"url": previews.open_admin(project_id)}


# ---------------------------------------------------------------- the site's database (Phase 2)
@app.get("/api/projects/{project_id}/database")
def get_database(project_id: str, user: dict = Depends(current_user)) -> dict:
    _own_project(project_id, user)
    return connect.overview(project_id, user)


@app.get("/api/supabase/connect")
def connect_supabase(project_id: str, user: dict = Depends(current_user)) -> Response:
    """The browser is sent to Supabase's own page, where the owner approves FORGE."""
    _own_project(project_id, user)
    if not connect.available():
        raise fail(503, "Connecting Supabase is not set up on this server.")
    return RedirectResponse(connect.start(user["id"], project_id), 303)


@app.get("/api/supabase/callback")
def supabase_callback(request: Request, state: str = "", code: str = "") -> Response:
    user = auth.user_of(request.cookies.get(auth.COOKIE))
    if not user:
        return RedirectResponse(f"{settings.WEB_ORIGIN}/login", 303)
    project_id, result = connect.finish(user["id"], state, code)
    return RedirectResponse(settings.WEB_ORIGIN + (f"/projects/{project_id}?supabase={result}" if project_id else "/"), 303)


@app.post("/api/supabase/disconnect")
def disconnect_supabase(user: dict = Depends(current_user)) -> dict:
    connect.disconnect(user["id"])
    return {"ok": True}


class PushBody(BaseModel):
    approval: str = Field("", max_length=100)         # which SQL the owner was shown (own Supabase only)
    email: str = Field("", max_length=254)            # the login for the site's admin panel, when it has none yet. Never saved or logged
    password: str = Field("", max_length=200)


@app.post("/api/projects/{project_id}/database/push")
def push_database(project_id: str, body: PushBody | None = None, user: dict = Depends(current_user)) -> dict:
    """The owner's approval: the site's tested migrations go to the owner's own Supabase project, or for a team
    member who did not connect one, to the team's (plan: "any write to a hosted project waits for a person")."""
    project = _own_project(project_id, user)
    own, body, root = connect.linked(user["id"]), body or PushBody(), settings.PROJECTS / project_id
    if not own:
        if connect.site(project_id):
            raise fail(409, "Connect Supabase again first.")
        if not user["is_team"]:
            raise fail(403, "Connect Supabase first." if connect.available() else "Only team members can put a database live.")
        if has_content(root):
            raise fail(409, "Connect Supabase first. This site's database goes into its owner's own account.")
        if problem := hosted.setup_problem():
            raise fail(503, problem)
    if db.one("SELECT 1 FROM runs WHERE project_id = ? AND status IN ('queued', 'running', 'waiting')", project_id):
        raise fail(409, "This project has a build in progress. Wait for it to finish, or stop it.")
    new_login = connect.login_state(project_id) == "needed"
    if new_login and (problem := connect.login_problem(body.email.strip(), body.password)):
        raise fail(400, problem)
    if problem := provider.available():
        raise fail(503, f"The database could not be tested first, so nothing was sent. {problem}")
    checked = provider.check_project(root, project_id)       # tested from zero right now, never trusted from earlier
    if failed := [*checked.problems, *checked.access]:
        raise fail(409, "Nothing was sent: the database does not pass its checks. Ask for a fix first. " + failed[0][:300])
    try:
        if own:
            applied, url, key = connect.go_live(root, project_id, user["id"], body.approval,
                                                project["published_url"] or settings.preview_url(project_id))
        else:
            applied, url, key = hosted.push(root, project_id), settings.TEAM_SUPABASE_URL, settings.TEAM_SUPABASE_KEY
    except (hosted.HostedError, connect.ConnectError) as error:
        raise fail(409, str(error)) from None
    connected, login_problem = bool(url and key), ""
    if connected:                                            # both are public values: the site's browser code needs them
        (root / ".env.local").write_text(f"VITE_SUPABASE_URL={url}\n"
                                         f"VITE_SUPABASE_PUBLISHABLE_KEY={key}\n", encoding="utf-8")
        if new_login:
            try:
                connect.set_admin(user["id"], project_id, body.email.strip(), body.password)
            except connect.ConnectError as error:            # the database is live all the same; the card offers the login again
                login_problem = f"The database is live, but there is no login for the admin panel yet. {error}"
        sandbox = worker.open_sandbox(settings.SANDBOX, project_id)
        try:
            connected = sandbox.exec(["npm", "run", "build"], timeout=300).ok
        finally:
            sandbox.stop()
    return {**connect.overview(project_id, user), "just_applied": applied, "connected": connected, "login_problem": login_problem}


class LoginBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


@app.post("/api/projects/{project_id}/database/admin")
def set_admin_login(project_id: str, body: LoginBody, user: dict = Depends(current_user)) -> dict:
    """The owner's login for the admin page of the live site: the first one, or a new one in its place."""
    _own_project(project_id, user)
    if auth.too_many(f"admin:{user['id']}", 5):
        raise fail(429, "Too many tries. Wait a minute and try again.")
    if not connect.login_state(project_id) or not connect.linked(user["id"]):
        raise fail(409, "This site has no live admin panel, or Supabase is not connected.")
    try:
        connect.set_admin(user["id"], project_id, body.email.strip(), body.password)
    except connect.ConnectError as error:
        raise fail(409, str(error)) from None
    return connect.overview(project_id, user)


@app.post("/api/projects/{project_id}/database/move")
def move_content(project_id: str, user: dict = Depends(current_user)) -> dict:
    """A site from before its content was kept in the database gets its content there, and an admin page. One change, as if asked for in the chat."""
    _own_project(project_id, user)
    if not can_move(settings.PROJECTS / project_id):
        raise fail(409, "This site's content is in its database already, or the site has no database.")
    if problem := testdb.problem():
        raise fail(503, f"The content cannot be moved on this server now. {problem}")
    message = "Move the site's content into its database, and give the site an admin page"
    return _start_run(project_id, user, RunBody(message=message, questions=False), {"message": message, "move": True, "next": "move_content"})


# ---------------------------------------------------------------- runs
class AnswersBody(BaseModel):
    answers: list[str] = Field(max_length=10)


class PlanBody(BaseModel):
    approved: bool
    change: str = Field("", max_length=2000)


def _reply(run: dict, waiting: str, reply) -> dict:
    """Give a waiting run the owner's answer and queue it again."""
    if run["status"] != "waiting" or run["waiting"] != waiting:
        raise fail(409, "This build is not waiting for that any more.")
    state = {**json.loads(run["state"]), "reply": reply}
    db.run("UPDATE runs SET state = ? WHERE id = ?", json.dumps(state, ensure_ascii=False), run["id"])
    worker.enqueue(run["id"])
    return _run_view(db.one("SELECT * FROM runs WHERE id = ?", run["id"]))


@app.get("/api/runs/{run_id}")
def get_run(run_id: str, user: dict = Depends(current_user)) -> dict:
    return _run_view(_own_run(run_id, user))


@app.post("/api/runs/{run_id}/answers")
def answer_questions(run_id: str, body: AnswersBody, user: dict = Depends(current_user)) -> dict:
    return _reply(_own_run(run_id, user), "questions", [a[:500] for a in body.answers])


@app.post("/api/runs/{run_id}/plan")
def decide_plan(run_id: str, body: PlanBody, user: dict = Depends(current_user)) -> dict:
    if not body.approved and not body.change.strip():
        raise fail(400, "Say what should change in the plan.")
    return _reply(_own_run(run_id, user), "plan", {"approved": body.approved, "change": body.change.strip()})


@app.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str, user: dict = Depends(current_user)) -> dict:
    run = _own_run(run_id, user)
    if run["status"] in worker.ENDED:
        return _run_view(run)
    if run["status"] == "waiting":
        db.run("UPDATE runs SET status = 'cancelled', waiting = '', summary = 'You stopped this build.', finished_at = ? WHERE id = ?", db.now(), run_id)
        capture.forget(run_id)
    else:                                  # queued or running: the worker stops it at the next step
        db.run("UPDATE runs SET cancel = 1 WHERE id = ?", run_id)
    return _run_view(db.one("SELECT * FROM runs WHERE id = ?", run_id))


@app.post("/api/runs/{run_id}/restore")
def restore_version(run_id: str, user: dict = Depends(current_user)) -> dict:
    """Undo: the site goes back to how this request left it, as a new entry in the conversation. Costs nothing."""
    run = _own_run(run_id, user)
    version = json.loads(run["state"] or "{}").get("version")
    if run["status"] != "done" or not version:
        raise fail(409, "This request did not leave a version of the site to go back to.")
    if db.one("SELECT 1 FROM runs WHERE project_id = ? AND status IN ('queued', 'running', 'waiting')", run["project_id"]):
        raise fail(409, "This project has a build in progress. Wait for it to finish, or stop it.")
    new_id, now = uuid.uuid4().hex[:12], db.now()
    message = f'Go back to the site as it was after: "{run["message"][:120]}"'
    config = single_agent()
    config.sandbox = settings.SANDBOX
    db.run("INSERT INTO runs (id, project_id, user_id, message, status, config, state, created_at, queued_at) "
           "VALUES (?,?,?,?,?,?,?,?,?)", new_id, run["project_id"], user["id"], message, "queued", config.model_dump_json(),
           json.dumps({"message": message, "kind": "restore", "restore": version}), now, now)
    worker.enqueue(new_id)
    return _run_view(db.one("SELECT * FROM runs WHERE id = ?", new_id))


@app.get("/api/runs/{run_id}/activity")
def run_activity(run_id: str, after: int = 0, user: dict = Depends(current_user)) -> dict:
    """What happened so far, in plain sentences (the same items the stream sends)."""
    run = _own_run(run_id, user)
    return {"run": _run_view(run), "items": activity.feed(db.events_of(run_id, after))}


@app.get("/api/runs/{run_id}/stream")
def stream_run(run_id: str, after: int = 0, user: dict = Depends(current_user)) -> StreamingResponse:
    """Server-sent events: `activity` for each new line, `run` whenever the run's state changes, `end` when the run
    is over or waits for the owner. `after` is the last seq the page already has, so a reload misses nothing."""
    _own_run(run_id, user)

    def send(name: str, data) -> str:
        return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    def events():
        seen, last, quiet = after, None, 0.0
        while True:
            for item in activity.feed(db.events_of(run_id, seen)):
                yield send("activity", item)
            newest = db.one("SELECT MAX(seq) AS n FROM events WHERE run_id = ?", run_id)["n"] or seen
            seen = max(seen, newest)
            run = db.one("SELECT * FROM runs WHERE id = ?", run_id)
            if not run:
                return
            view = _run_view(run)
            if view != last:
                yield send("run", view)
                last, quiet = view, 0.0
            if run["status"] in worker.ENDED or run["status"] == "waiting":
                yield send("end", {"status": run["status"]})
                return
            time.sleep(0.7)
            quiet += 0.7
            if quiet >= 15:                # keeps proxies from closing a quiet connection
                yield ": waiting\n\n"
                quiet = 0.0

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/runs/{run_id}/log")
def run_log(run_id: str, user: dict = Depends(current_user)) -> list[dict]:
    """The full run log: every step, tool call and model call with tokens and cost (the research record)."""
    _own_run(run_id, user)
    return db.events_of(run_id)


@app.get("/api/runs/{run_id}/cost")
def run_cost(run_id: str, user: dict = Depends(current_user)) -> list[dict]:
    """Requests, tokens and dollars per role for one build."""
    _own_run(run_id, user)
    return db.rows("SELECT role, COUNT(*) AS requests, SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens, "
                   "ROUND(SUM(cost_usd), 6) AS cost_usd FROM model_calls WHERE run_id = ? AND status != 'budget_blocked' "
                   "GROUP BY role ORDER BY MIN(id)", run_id)
