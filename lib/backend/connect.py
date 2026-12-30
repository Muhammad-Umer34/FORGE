"""
"Connect Supabase": a site's database lives in its owner's own Supabase account. The owner approves FORGE once
(OAuth), and "Put the database live" then creates one Supabase project per site there and sends the tested migrations.

    start / finish      the approval round trip; `finish` saves the access
    status              which migrations are live and which wait for the owner's approval
    go_live             create the project if there is none, set it up, send the waiting migrations
    disconnect          give the access back to Supabase and forget it
    overview            the state of a site's database, in the owner's Supabase or the team's

The two tokens give full control of the owner's projects, so they are stored encrypted, and they never reach the
browser, a prompt, a sandbox or a log. The project's address and publishable key are public values.

shortcut: started approvals and the locks are in memory, for one server process. Move both to the database when the
          server runs as more than one.
"""
import base64
import hashlib
import json
import re
import secrets
import threading
import time
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken

from lib import db, settings
from lib.backend import hosted

API = "https://api.supabase.com"
APPROVAL_MINUTES = 10
READY_SECONDS, READY_PAUSE = 180, 3               # how long to wait for a new project to start
_REF = re.compile(r"[a-z]{20}")
_KEY = re.compile(r"sb_publishable_[A-Za-z0-9_-]+")
_AGAIN = "Your Supabase connection has ended. Connect Supabase again."

_started: dict[str, dict] = {}                    # state -> who started an approval, for which site
_tokens = threading.Lock()                        # one renewal at a time: each refresh token works only once
_live = threading.Lock()                          # guards _going
_going: set[str] = set()                          # sites going live right now


class ConnectError(RuntimeError):
    """What went wrong, in words the studio can show."""


class Disconnected(ConnectError):
    """Supabase does not accept our access any more; the owner has to approve again."""


def available() -> bool:
    return bool(settings.SUPABASE_CLIENT_ID and settings.SUPABASE_CLIENT_SECRET)


def callback_url() -> str:
    return f"{settings.API_URL}/api/supabase/callback"


def linked(user_id: str) -> bool:
    return available() and bool(db.one("SELECT 1 FROM supabase_links WHERE user_id = ?", user_id))


def site(project_id: str) -> dict | None:
    return db.one("SELECT * FROM supabase_sites WHERE project_id = ?", project_id)


def dashboard(ref: str) -> str:
    return f"https://supabase.com/dashboard/project/{ref}"


# ---------------------------------------------------------------- approval
def start(user_id: str, project_id: str) -> str:
    """The Supabase page where the owner approves FORGE."""
    now = time.monotonic()
    for old in [s for s, v in list(_started.items()) if v["until"] < now]:
        _started.pop(old, None)
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    _started[state] = {"user_id": user_id, "project_id": project_id, "verifier": verifier, "until": now + APPROVAL_MINUTES * 60}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return f"{API}/v1/oauth/authorize?" + urlencode({
        "client_id": settings.SUPABASE_CLIENT_ID, "redirect_uri": callback_url(), "response_type": "code",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})


def finish(user_id: str, state: str, code: str) -> tuple[str, str]:
    """The owner came back from Supabase. Returns the site they came from and "connected", "refused" or "failed".
    An answer counts once, and only for the account that started it: nobody can attach their Supabase to another's."""
    begun = _started.get(state)
    if not begun or begun["user_id"] != user_id or not _started.pop(state, None):
        return "", "failed"
    if begun["until"] < time.monotonic():
        return begun["project_id"], "failed"
    if not code:
        return begun["project_id"], "refused"
    try:
        answer = _token(grant_type="authorization_code", code=code, redirect_uri=callback_url(), code_verifier=begun["verifier"])
    except ConnectError:
        return begun["project_id"], "failed"
    _save(user_id, answer)
    return begun["project_id"], "connected"


def disconnect(user_id: str) -> None:
    """Our copy is always deleted. A Supabase that cannot be reached must not keep the owner connected here."""
    with _tokens:
        row = db.one("SELECT * FROM supabase_links WHERE user_id = ?", user_id)
        db.run("DELETE FROM supabase_links WHERE user_id = ?", user_id)
        if not row:
            return
        try:
            httpx.post(f"{API}/v1/oauth/revoke", timeout=20, json={
                "client_id": settings.SUPABASE_CLIENT_ID, "client_secret": settings.SUPABASE_CLIENT_SECRET,
                "refresh_token": _box().decrypt(row["refresh"].encode()).decode()})
        except (httpx.HTTPError, InvalidToken):
            pass


# ---------------------------------------------------------------- tokens
def _box() -> Fernet:
    """The key comes from the app's client secret, which the tokens are useless without. A new secret means that
    everyone connects again."""
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"forge supabase tokens:" + settings.SUPABASE_CLIENT_SECRET.encode()).digest()))


def _save(user_id: str, answer: dict) -> None:
    lock = lambda text: _box().encrypt(text.encode()).decode()
    db.run("INSERT INTO supabase_links VALUES (?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET access = excluded.access, "
           "refresh = excluded.refresh, expires_at = excluded.expires_at", user_id, lock(answer["access_token"]),
           lock(answer["refresh_token"]), int(time.time()) + int(answer.get("expires_in") or 3600))


def _token(**form) -> dict:
    try:
        reply = httpx.post(f"{API}/v1/oauth/token", data=form, timeout=30,
                           auth=(settings.SUPABASE_CLIENT_ID, settings.SUPABASE_CLIENT_SECRET))
    except httpx.HTTPError:
        raise ConnectError("Supabase cannot be reached right now. Try again in a minute.") from None
    if reply.status_code in (400, 401, 403, 404):
        raise Disconnected(_AGAIN)
    if not reply.is_success:
        raise ConnectError("Supabase did not answer properly. Try again in a minute.")
    return reply.json()


def _access(user_id: str) -> str:
    with _tokens:
        row = db.one("SELECT * FROM supabase_links WHERE user_id = ?", user_id)
        if not row:
            raise Disconnected(_AGAIN)
        try:
            if row["expires_at"] > time.time() + 300:
                return _box().decrypt(row["access"].encode()).decode()
            answer = _token(grant_type="refresh_token", refresh_token=_box().decrypt(row["refresh"].encode()).decode())
        except (InvalidToken, Disconnected):
            db.run("DELETE FROM supabase_links WHERE user_id = ?", user_id)
            raise Disconnected(_AGAIN) from None
        _save(user_id, answer)                    # the old refresh token is dead now, so the new one is saved first
        return answer["access_token"]


def _call(user_id: str, method: str, path: str, wait: float = 90, **kw) -> httpx.Response:
    token = _access(user_id)
    try:
        reply = httpx.request(method, API + path, headers={"Authorization": f"Bearer {token}"}, timeout=wait, **kw)
    except httpx.HTTPError:
        raise ConnectError("Supabase cannot be reached right now. Try again in a minute.") from None
    if reply.status_code == 401:                  # the owner took the access back in Supabase
        db.run("DELETE FROM supabase_links WHERE user_id = ?", user_id)
        raise Disconnected(_AGAIN)
    return reply


def _why(reply: httpx.Response) -> str:
    try:
        return str(reply.json()["message"])[:300]
    except (ValueError, KeyError, TypeError):
        return f"error {reply.status_code}"


# ---------------------------------------------------------------- the site's project
def waiting(root, applied: list[str]) -> list[dict]:
    folder = root / "supabase" / "migrations"
    return [{"name": p.name, "sql": p.read_text(encoding="utf-8")} for p in sorted(folder.glob("*.sql")) if p.name not in applied]


def approval_of(pending: list[dict]) -> str:
    """Names exactly this SQL, so an approval can never cover something the owner was not shown."""
    return hashlib.sha256(json.dumps(pending, sort_keys=True).encode()).hexdigest()


def _applied(user_id: str, ref: str, wait: float) -> list[str]:
    reply = _call(user_id, "GET", f"/v1/projects/{ref}/database/migrations", wait)
    if reply.is_success:
        return sorted(f"{m['name']}.sql" for m in reply.json() if m.get("name"))
    found = _call(user_id, "GET", f"/v1/projects/{ref}", wait)
    if found.status_code in (403, 404):
        raise ConnectError("This site's Supabase project is not in the account you connected. It was deleted, or it "
                           "belongs to another account. If it is another account, disconnect and connect that one.")
    state = found.json().get("status", "") if found.is_success else ""
    if state in ("INACTIVE", "PAUSING", "GOING_DOWN"):
        raise ConnectError("This site's database is paused. Supabase pauses free projects that nobody uses. "
                           "Open the project in Supabase and restore it.")
    if state in ("COMING_UP", "RESTORING", "UNKNOWN"):
        raise ConnectError("This site's database is still starting. Try again in a minute.")
    raise ConnectError("This site's database could not be read: " + _why(reply))


def status(root, project_id: str, user_id: str, wait: float = 90) -> dict:
    row = site(project_id)
    applied = _applied(user_id, row["ref"], wait) if row and row["configured"] else []
    pending = waiting(root, applied)
    applied = [p.name for p in sorted((root / "supabase" / "migrations").glob("*.sql")) if p.name in applied]
    return {"applied": applied, "pending": pending, "approval": approval_of(pending)}


def _create(user_id: str, project_id: str) -> str:
    """The site's own project, on the free plan only. Its name carries the site's id: if an earlier try made it but
    the answer was lost, it is found again and not made twice."""
    name = f"forge-{project_id}"
    reply = _call(user_id, "GET", "/v1/projects")
    if not reply.is_success:
        raise ConnectError("Supabase did not list your projects: " + _why(reply))
    made = next((p for p in reply.json() if p.get("name") == name), None)
    if not made:
        reply = _call(user_id, "GET", "/v1/organizations")
        found = reply.json() if reply.is_success else []
        if len(found) != 1:
            raise ConnectError("FORGE needs access to exactly one Supabase organization. Disconnect, connect again and pick one.")
        slug = found[0].get("slug") or found[0]["id"]
        reply = _call(user_id, "GET", f"/v1/organizations/{slug}")
        if not reply.is_success or reply.json().get("plan") != "free":
            raise ConnectError("Nothing was created. FORGE only creates projects in an organization on Supabase's free "
                               "plan, because a paid plan would charge you for it.")
        reply = _call(user_id, "POST", "/v1/projects", json={
            "name": name, "organization_slug": slug, "db_pass": secrets.token_urlsafe(24),       # nobody needs it: the owner can set a new one in Supabase
            "region_selection": {"type": "smartGroup", "code": settings.SUPABASE_REGION},
            "data_api_revoke_default_privileges": True})          # a table is reachable only where a migration grants it
        if not reply.is_success:
            raise ConnectError("Supabase did not create the project: " + _why(reply))
        made = reply.json()
    ref = made.get("ref") or made.get("id") or ""
    if not _REF.fullmatch(ref):
        raise ConnectError("Supabase answered with a project FORGE cannot use.")
    db.run("INSERT INTO supabase_sites (project_id, ref) VALUES (?,?)", project_id, ref)
    return ref


def _publishable_key(user_id: str, ref: str) -> str:
    """The project's public key, or "" while the project is still starting."""
    health = _call(user_id, "GET", f"/v1/projects/{ref}/health", params={"services": "auth,db,rest"})
    if not health.is_success or not health.json() or any(s.get("status") != "ACTIVE_HEALTHY" for s in health.json()):
        return ""
    keys = _call(user_id, "GET", f"/v1/projects/{ref}/api-keys")
    found = [k.get("api_key") or "" for k in keys.json() if k.get("type") == "publishable"] if keys.is_success else []
    return next((k for k in found if _KEY.fullmatch(k)), "")


def _configure(user_id: str, project_id: str, ref: str, address: str) -> None:
    """Wait until a new project runs, then set it up once. Later changes the owner makes in Supabase are theirs."""
    until = time.monotonic() + READY_SECONDS
    while not (key := _publishable_key(user_id, ref)):
        if time.monotonic() > until:
            raise ConnectError("Supabase is still starting the new project. Press the button again in a few minutes.")
        time.sleep(READY_PAUSE)
    # shortcut: sign-up without a confirmation email, because Supabase's built-in email is limited to a few an hour.
    #           Turn it on when an owner can add an email service (docs/decisions.md, B-034).
    reply = _call(user_id, "PATCH", f"/v1/projects/{ref}/config/auth", json={"mailer_autoconfirm": True, "site_url": address})
    if not reply.is_success:
        raise ConnectError("Supabase did not accept the sign-in settings: " + _why(reply))
    db.run("UPDATE supabase_sites SET key = ?, configured = 1 WHERE project_id = ?", key, project_id)


def go_live(root, project_id: str, user_id: str, approval: str, address: str) -> tuple[list[str], str, str]:
    """Send the SQL the owner approved. Returns the sent names, the project's address and its public key.
    Each migration is applied whole or not at all, and one that is live is never sent again."""
    with _live:
        if project_id in _going:
            raise ConnectError("This database is already going live. Wait for it to finish.")
        _going.add(project_id)
    try:
        now = status(root, project_id, user_id)
        if approval != now["approval"]:
            raise ConnectError("Nothing was sent: the database changes are not the ones you were shown. Reload the page and look again.")
        ref = (site(project_id) or {}).get("ref") or _create(user_id, project_id)
        if not site(project_id)["configured"]:
            _configure(user_id, project_id, ref, address)
        done = []
        for change in now["pending"]:
            reply = _call(user_id, "POST", f"/v1/projects/{ref}/database/migrations",
                          json={"name": change["name"].removesuffix(".sql"), "query": change["sql"]})
            if not reply.is_success:
                sent = f"{len(done)} earlier change(s) are live. " if done else "No table was changed. "
                raise ConnectError(f"{sent}Supabase refused {change['name']}: {_why(reply)}")
            done.append(change["name"])
        return done, f"https://{ref}.supabase.co", site(project_id)["key"]
    finally:
        with _live:
            _going.discard(project_id)


def set_address(user_id: str, project_id: str, address: str) -> bool:
    """After publishing: links in Supabase's emails point at the site's public address."""
    row = site(project_id)
    if not row or not row["configured"]:
        return True
    try:
        return _call(user_id, "PATCH", f"/v1/projects/{row['ref']}/config/auth", json={"site_url": address}).is_success
    except ConnectError:
        return False


# ---------------------------------------------------------------- what the studio and the chat show
def missing(project_id: str, user_id: str) -> str:
    """Whether the studio offers "Connect Supabase" for this site: "first", "again" when its pages use a live database already, or "". Asks nobody."""
    root = settings.PROJECTS / project_id
    if linked(user_id) or not available() or not any((root / "supabase" / "migrations").glob("*.sql")):
        return ""
    return "again" if (root / ".env.local").is_file() else "first"


def overview(project_id: str, user: dict, wait: float = 90) -> dict:
    """The state of a site's database, for the studio's Database card and the chat. An owner who connected
    Supabase gets a project of their own; the team's shared project (one site at a time) is for team members who did not
    connect. `wait`: seconds Supabase has for each answer."""
    root = settings.PROJECTS / project_id
    names = sorted(p.name for p in (root / "supabase" / "migrations").glob("*.sql")) if root.is_dir() else []
    view = {"has_database": bool(names), "rules": [], "migrations": names, "can_push": False, "applied": [],
            "pending": [], "problem": "", "connected": (root / ".env.local").is_file(), "sql": [], "approval": "",
            "supabase": {"available": available(), "linked": linked(user["id"]), "dashboard": ""}}
    if not names:
        return view
    try:
        from lib.backend.access_matrix import load_matrix, plain_words
        view["rules"] = plain_words(load_matrix((root / "spec" / "access-matrix.yaml").read_text(encoding="utf-8")))
    except Exception:
        pass                                              # a site with no written matrix still has a database
    if own := site(project_id):
        view["supabase"]["dashboard"] = dashboard(own["ref"])
        view["connected"] = view["connected"] and own["ref"] in (root / ".env.local").read_text(encoding="utf-8")
    if view["supabase"]["linked"]:
        try:
            now = status(root, project_id, user["id"], wait)
            view.update(applied=now["applied"], pending=[p["name"] for p in now["pending"]], sql=now["pending"],
                        approval=now["approval"], can_push=bool(now["pending"]) or not view["connected"])
        except ConnectError as error:
            view["problem"] = str(error)
            view["supabase"]["linked"] = linked(user["id"])      # Supabase may have ended it just now
    elif own:
        view["problem"] = "The site keeps working, but FORGE is no longer connected to its Supabase project."
    elif not user["is_team"]:
        if not available():
            view["problem"] = "Only team members can put a database live. Until then the site shows its pages without saved data."
    elif problem := hosted.setup_problem():
        view["problem"] = problem
    else:
        try:
            now = hosted.status(root, project_id)
            view.update(applied=now["applied"], pending=now["pending"], can_push=bool(now["pending"]) and not now["other_project"])
            if now["other_project"]:
                view["problem"] = ("The team's Supabase project already holds another site. It can hold one site at "
                                   "a time: empty it in Supabase first.")
        except hosted.HostedError as error:
            view["problem"] = str(error)
    return view
