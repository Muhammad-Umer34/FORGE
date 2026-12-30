"""
One walk through all of FORGE in a real browser, comparing every screen with the chat's guide (lib/agents/guide.py). Run by hand after a
change to the screens or the flows:

    python eval/walk_guide.py [--show] [--ask]        about two minutes; --show: watch it; --ask: also ask the real model (about a cent)

It has a server of its own with an empty database in a temporary folder, a builder that only pretends to build, and a built copy of the studio
in data/walk/studio, all on ports of their own. A FORGE that is running is not touched.

At every stop it looks at what can be pressed or filled in, and says: a name that the guide does not have for this screen; a name the guide calls
hidden for this person; and at the end, names in the guide that the walk never saw. Pictures of the stops are in data/walk/.

Do not start it with a time limit: a stop signal ends the browser first, and that looks like a page that crashed.
data/walk/studio/node_modules is a link to app/node_modules: delete the link itself before the folder.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API, PREVIEW, STUDIO = 8010, 8110, "http://localhost:3010"
FOLDER = tempfile.TemporaryDirectory(prefix="forge-walk-", ignore_cleanup_errors=True)
os.environ |= {"BUILDER_DATA": FOLDER.name, "BUILDER_API_PORT": str(API), "BUILDER_API_URL": f"http://localhost:{API}", "BUILDER_PREVIEW_PORT": str(PREVIEW), "BUILDER_PREVIEW_DOMAIN": f"localhost:{PREVIEW}",
               "BUILDER_WEB_ORIGIN": STUDIO, "BUILDER_INVITE_CODE": "walk", "BUILDER_TEAM_EMAILS": "", "BUILDER_RUNS_PER_MINUTE": "500",
               "SMTP_HOST": "mail.test"}
sys.path[:0] = [str(ROOT), str(ROOT / "test")]
import uvicorn  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from lib import db, settings  # noqa: E402
from lib.agents import guide, qa  # noqa: E402
from lib.api import app as api  # noqa: E402
from lib.auth import mailer  # noqa: E402
from lib.orchestrator import pipeline  # noqa: E402
from lib.queue import worker  # noqa: E402
from test_guide import CASES  # noqa: E402

PICTURES = ROOT / "data" / "walk"
ASK = "--ask" in sys.argv
problems: list[str] = []
seen: set[str] = set()
mails: list = []
building = threading.Event()                       # set: the pretended build may finish
data = {"now": CASES["not built"][3]}              # what the database card gets


# ---------------------------------------------------------------- the pretended builder
class Box:
    versions = 0

    def __init__(self, project): self.root = settings.PROJECTS / project
    def exec(self, command, timeout=0): return type("Done", (), {"ok": True, "seconds": 0.1})()
    def stop(self): pass
    def head(self): return f"v{Box.versions}"
    def restore(self, sha, message): pass
    def list_files(self): return ["src/App.tsx"]
    def read_file(self, rel): return (self.root / rel).read_text(encoding="utf-8")


LOOK = {"tone": "Warm", "primary": "#aa3311", "secondary": "#eeddcc", "accent": "#224466", "background": "#ffffff", "foreground": "#111111",
        "heading_font": "Georgia", "body_font": "Arial"}
PLAN = {"pages": [{"title": "Home", "route": "/", "purpose": "The start", "sections": ["Hero"]}], "look": LOOK, "tests": [f"Check {n}" for n in range(1, 8)],
        "reference": {"address": "https://example.com", "took": ["Layout"], "yours": ["Name"], "features": ["Menu"], "unseen": ["Checkout"]}}
real_route, real_answer = pipeline.STEPS["route"][0], pipeline.STEPS["answer"][0]
# --ask: what a person types in the chat in some of the cases. The answers are printed, to be read next to the pictures.
QUESTIONS = {"saves no data": ["Where is the connect Supabase button?", "publish my site"],
             "not connected": ["connect my site with supabase", "why can't I find the Publish button?"],
             "connected, first time": ["Am I connected to Supabase?", "what do I press next so that orders are saved?"],
             "connected, live": ["where can I see the orders?", "put the database live"],
             "published": ["my visitors still see the old version, why?", "how do I use my own domain?"]}


def _route(state, ctx):
    if state["message"] in sum(QUESTIONS.values(), []):
        return real_route(state, ctx)
    kind = "question" if state["message"].endswith("?") else "edit" if ctx.has_site else "new_site"
    ctx.runlog.add("route", kind, role="router", ok=True)
    return {"kind": kind}


def _build(state, ctx):
    for n in range(9):
        ctx.runlog.add("tool", "edit", role="builder", ok=True, arguments={"path": f"src/part{n}.tsx"})
    while not building.wait(0.2):
        if db.one("SELECT cancel FROM runs WHERE id = ?", ctx.runlog.run_id)["cancel"]:
            raise worker.Cancelled
    if state["message"].startswith("Break"):
        return {"status": "failed", "failure": "This was meant to fail."}
    Box.versions += 1
    for name, text in {"src/App.tsx": "export default function App() { return <h1>Golden Crust</h1>; }", "dist/index.html": "<h1>Golden Crust</h1>"}.items():
        path = ctx.sandbox.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return {"status": "done", "summary": "The site is as you asked.", "qa": {"steps_passed": 7, "steps_total": 7, "judge_score": 4, "axe": []}}


def _answer(state, ctx):
    return real_answer(state, ctx) if state["message"] in sum(QUESTIONS.values(), []) else {
        "status": "answered", "summary": "It has one page.", "buttons": guide.buttons("[[Connect Supabase]] [[Details]] [[Preview]] [[Code]] [[Download zip]]", ctx.now())}


pipeline.STEPS = {
    "route": (_route, lambda s, c: {"question": "answer", "edit": "build"}.get(s["kind"], "questions")), "answer": (_answer, lambda s, c: "end"),
    "questions": (lambda s, c: {"questions": [{"text": "What comes first?", "options": ["Menu", "Map"]}]}, lambda s, c: "answers"),
    "answers": pipeline.STEPS["answers"], "plan": (lambda s, c: {"plan": "1 page", "plan_view": PLAN, "plans": s.get("plans", 0) + 1}, lambda s, c: "approve"),
    "approve": pipeline.STEPS["approve"], "build": (_build, lambda s, c: "end")}
worker.open_sandbox = lambda kind, project: Box(project)
worker.connect.overview = lambda project_id, user, wait=0: data["now"]
worker.connect.missing = lambda project_id, user_id: (
    "" if not (now := data["now"])["has_database"] or now["supabase"]["linked"] or not now["supabase"]["available"] else "again" if now["connected"] else "first")
api.gateway.key_problem = lambda: ""
api.publish.publish = lambda project_id: "https://golden-crust.pages.dev"
api.connect.set_address = lambda *a: True
mailer.deliver = mails.append


# ---------------------------------------------------------------- looking at a screen
VISIBLE = """() => [...document.querySelectorAll('button, a[href], summary, label, dt, h2, h3, h4, p.font-semibold')].filter(e => {
  const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && e.checkVisibility() && !e.closest('nextjs-portal') })
  .map(e => { const text = e.cloneNode(true); text.querySelectorAll('.sr-only').forEach(s => s.remove());
    const names = [text.textContent, e.querySelector('.sr-only')?.textContent, e.getAttribute('aria-label'), e.title].map(n => (n || '')
      .replace(/\\(optional\\)/, '').trim().replace(/\\s+/g, ' ')).filter(Boolean);
    return {names, title: /^(H|P)/.test(e.tagName)} })"""
PLACES = {"home": "Home page", "site": "Site page", "out": "Signed out"}
# Names that belong to the person's own site or answers, not to FORGE.
OWN = {"Golden Crust", "Menu", "Map", "src", "App.tsx", "src/App.tsx", "golden-crust.pages.dev", "Site name"}


def now() -> guide.Now:
    project = db.one("SELECT * FROM projects ORDER BY rowid DESC LIMIT 1") or {"built": 0, "published_url": ""}
    user = db.one("SELECT * FROM users LIMIT 1") or {"id": "", "is_team": 0}
    return worker.now_of(project, user, data["now"])


def look(page, place: str, stop: str) -> set[str]:
    page.wait_for_timeout(250)
    PICTURES.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=PICTURES / f"{stop}.png")
    here = {guide._plain(c.name): c for title, controls in guide.SCREENS.items() if title.startswith(PLACES[place]) for c in controls}
    left = {guide._plain(name) for _, name in guide.LEFT_OUT}
    names = set()
    for part in page.evaluate(VISIBLE):
        called = {guide._plain(name) for name in part["names"]}
        names |= called
        if known := called & here.keys():
            seen.update(known)
            for name in known if not part["title"] else ():
                if why := here[name].hidden(now()):
                    problems.append(f'{stop}: "{here[name].name}" is on the screen, and the guide says: {why}')
        elif not part["title"] and not called & left and not OWN & set(part["names"]):
            problems.append(f'{stop}: {part["names"]} is on the screen and not in the guide for the {PLACES[place]}')
    return names


def expect(names: set[str], stop: str, *wanted: str) -> None:
    problems.extend(f'{stop}: "{w}" should be here and is not' for w in wanted if guide._plain(w) not in names)


def link_in(mail) -> str:
    return re.search(r"https?://\S+", mail.get_body(("plain",)).get_content())[0]


def walk(page) -> None:
    press = lambda name, n=0: page.get_by_role("button", name=name, exact=True).locator("visible=true").nth(n).click()
    fill = lambda label, text: page.get_by_label(label, exact=True).locator("visible=true").fill(text)
    here = lambda name: page.get_by_role("button", name=name, exact=True).first.wait_for()

    # ---- an account
    page.goto(f"{STUDIO}/login")
    page.get_by_role("button", name="Sign in").wait_for()
    look(page, "out", "01-sign-in")
    page.goto(f"{STUDIO}/register")
    here("Create account")
    look(page, "out", "02-register")
    for label, text in (("Your name", "Ann"), ("Email", "ann@example.com"), ("Password", "long-enough"), ("Invite code", "walk")):
        fill(label, text)
    press("Create account")
    here("Send the link again")
    look(page, "out", "03-check-email")
    page.goto(link_in(mails[-1]))
    here("Confirm my email")
    look(page, "out", "04-confirm")
    press("Confirm my email")
    db.run("UPDATE users SET is_team = 0")
    page.get_by_role("link", name="Sign in").click()
    fill("Email", "ann@example.com"), fill("Password", "long-enough")
    press("Sign in")

    # ---- the first site
    here("Start")
    look(page, "home", "05-home")
    page.get_by_role("button", name="Bakery landing page").click()
    fill("Describe it in your own words", "Golden Crust")
    press("Start")
    here("Send answers")
    expect(look(page, "site", "06-questions"), "questions", "Stop this build", "Skip the questions")
    page.get_by_text("Menu", exact=True).first.click()
    press("Send answers")
    here("Approve and build")
    page.get_by_role("button", name=re.compile("^Show all")).click()
    look(page, "site", "07-plan")
    press("Show fewer checks")
    expect(look(page, "site", "08-plan-short"), "plan", "What will be yours", "Show all 7 checks")
    press("Ask for a change")
    look(page, "site", "09-plan-change")
    press("Back to the plan")
    press("Ask for a change")
    fill("What should change?", "Make it blue")
    press("Send")
    here("Approve and build")
    if "ask for a change" in look(page, "site", "10-second-plan"):
        problems.append("second plan: a second change is offered, and the guide says once")
    press("Approve and build")
    page.get_by_text("Building your site").first.wait_for()
    page.get_by_role("button", name=re.compile("^Show all")).click()
    look(page, "site", "11-building")
    press("Show only the latest steps")
    press("Stop this build")
    look(page, "site", "12-stop")
    press("Keep building")
    press("Stop this build")
    press("Stop build")
    here("Try again")
    look(page, "site", "13-stopped")
    building.set()
    press("Try again")
    page.wait_for_timeout(1500)                                      # it goes on from the approved plan, or asks again
    if page.get_by_role("button", name="Send answers").count():
        problems.append("try again: the questions are asked again, and the guide says it goes on from the plan")
        press("Skip the questions")
    if page.get_by_role("button", name="Approve and build").count():
        press("Approve and build")
    page.get_by_role("heading", name="Changes").wait_for()

    # ---- the finished site
    expect(look(page, "site", "14-site"), "site", "Preview", "Code", "Details", "Download zip", "Reload", "Desktop", "Tablet", "Phone", "Test steps passed",
           "Ask for a change, or ask a question")
    message = lambda text: (page.locator("#composer:visible").fill(text), press("Send"))
    message("Make the button green")
    here("Undo this change")
    look(page, "site", "15-change")
    press("Go back to this version")
    look(page, "site", "16-go-back")
    press("Keep the site as it is")
    press("Undo this change")
    page.get_by_text("You are back on the earlier version").first.wait_for()
    if "undo this change" in look(page, "site", "17-undone"):
        problems.append("undone: undo is offered for going back")
    message("Break it")
    here("Try again")
    look(page, "site", "18-failed")
    message("How many pages does it have?")
    page.get_by_text("It has one page.").wait_for()
    press("Open Code")
    expect(look(page, "site", "18-answer-buttons"), "answer", "Open Preview", "Open Details", "Open Code")
    press("Hide chat")
    look(page, "site", "19-chat-hidden")
    press("Show chat")
    press("Code")
    look(page, "site", "20-code")

    # ---- every state of the database card, as both kinds of account
    for n, (name, case) in enumerate(CASES.items()):
        if not case[0]:
            continue
        data["now"] = case[3]
        db.run("UPDATE users SET is_team = ?", case[1])
        db.run("UPDATE projects SET published_url = ?", "https://golden-crust.pages.dev" if case[2] else "")
        page.reload()
        here("Details")
        press("Details")
        here("Download full log")
        page.wait_for_timeout(150)
        names = look(page, "site", f"30-{n:02}-{re.sub('[^a-z]+', '-', name)}")
        for opener, close in (("Put the database live", "Not now"), ("Connect the site", "Not now"), ("Use the team's project instead", "Not now"),
                              ("Disconnect Supabase", "Stay connected")):
            if guide._plain(opener) in names:
                press(opener)
                names |= look(page, "site", f"30-{n:02}-{guide._plain(opener).replace(' ', '-')}")
                press(close)
        shown = [c.name for title, controls in guide.SCREENS.items() if title.startswith(("Site page, top", "Site page, Details")) for c in controls
                 if not c.hidden(now())]
        expect(names, name, *shown)
        for question in QUESTIONS.get(name, []) if ASK else []:
            message(question)
            page.get_by_role("article", name=f"Request: {question}").get_by_text("Answer:").wait_for(timeout=60000)
            run = db.one("SELECT * FROM runs ORDER BY rowid DESC LIMIT 1")
            print(f"[{name}] {question}\n    {run['summary']}\n")
            page.screenshot(path=PICTURES / f"40-{n:02}-{guide._plain(question)[:25].replace(' ', '-').replace('?', '')}.png")

    # ---- publishing, the name, back home, deleting
    data["now"] = CASES["saves no data, team"][3]
    db.run("UPDATE users SET is_team = 1")
    db.run("UPDATE projects SET published_url = ''")
    page.reload()
    press("Publish")
    here("Publish again")
    look(page, "site", "50-published")
    page.get_by_role("button", name="Rename this site").click()
    page.get_by_label("Site name").press("Escape")
    page.get_by_role("link", name="All sites").click()
    page.get_by_role("link", name="Open site").wait_for()
    look(page, "home", "51-home-with-site")
    page.get_by_role("button", name=re.compile("^Delete")).first.click()
    look(page, "home", "52-delete")
    press("Keep it")
    page.get_by_role("button", name=re.compile("^Delete")).first.click()
    press("Delete site")
    page.get_by_text("You have not built a site yet").wait_for()
    fill("Describe it in your own words", "Can you build a shop?")
    press("Start")
    page.locator("#composer:visible").wait_for()
    expect(look(page, "site", "53-first-message-a-question"), "a question first", "Describe the site you want", "Send")
    page.get_by_role("link", name="All sites").click()

    # ---- the password
    press("Sign out")
    page.get_by_role("link", name="Forgot password?").click()
    here("Send reset link")
    look(page, "out", "60-forgot")
    fill("Email", "ann@example.com")
    press("Send reset link")
    here("Send the link again")
    page.goto("about:blank")
    page.goto(link_in(mails[-1]))
    here("Save and sign in")
    look(page, "out", "61-reset")
    page.goto("about:blank")
    page.goto(f"{STUDIO}/reset#not-a-link")
    fill("New password", "another-one"), fill("Repeat new password", "another-one")
    press("Save and sign in")
    page.get_by_role("link", name="Send me a new link").wait_for()
    look(page, "out", "62-reset-old-link")
    page.goto(f"{STUDIO}/login")
    for _ in range(6):
        fill("Email", "ann@example.com"), fill("Password", "wrong-one")
        press("Sign in")
        page.wait_for_timeout(400)
        if page.get_by_role("button", name="Reset my password").count() or page.get_by_role("link", name="Reset my password").count():
            break
    look(page, "out", "63-locked")


def _studio() -> subprocess.Popen:
    """The studio as it is in app/ now, built to talk to the walk's server. Its packages are the ones in app/node_modules."""
    copy, app = PICTURES / "studio", ROOT / "app"
    copy.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(copy / "src", ignore_errors=True)
    shutil.copytree(app / "src", copy / "src", ignore=shutil.ignore_patterns("__tests__"))
    for name in ("package.json", "package-lock.json", "tsconfig.json"):
        shutil.copy(app / name, copy / name)
    config = (app / "next.config.ts").read_text(encoding="utf-8")
    assert "  turbopack: {" in config
    (copy / "next.config.ts").write_text(config.replace("  turbopack: {", f'  turbopack: {{ root: "{ROOT.as_posix()}",'), encoding="utf-8")
    if not (packages := copy / "node_modules").exists():
        if sys.platform == "win32":                       # a junction: a symbolic link needs special rights there
            subprocess.run(["cmd", "/c", "mklink", "/J", str(packages), str(app / "node_modules")], check=True, capture_output=True)
        else:
            packages.symlink_to(app / "node_modules")
    next_ = ["node", str(packages / "next/dist/bin/next")]
    env = {**os.environ, "NEXT_PUBLIC_API_URL": f"http://localhost:{API}", "NEXT_TELEMETRY_DISABLED": "1"}
    built = subprocess.run([*next_, "build"], cwd=copy, env=env, capture_output=True, text=True, encoding="utf-8")
    assert built.returncode == 0, built.stdout[-2000:] + built.stderr[-2000:]
    return subprocess.Popen([*next_, "start", "-p", STUDIO.rpartition(":")[2]], cwd=copy, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _wait(url: str) -> None:
    for _ in range(60):
        try:
            return urllib.request.urlopen(url, timeout=5).close()
        except OSError:
            time.sleep(0.5)
    raise SystemExit(f"{url} does not answer")


if __name__ == "__main__":
    for target, port in ((api.app, API), ("lib.api.preview:app", PREVIEW)):
        threading.Thread(target=uvicorn.Server(uvicorn.Config(target, host="127.0.0.1", port=port, log_level="error")).run, daemon=True).start()
    studio, started = _studio(), time.time()
    try:
        _wait(f"http://127.0.0.1:{API}/api/health")
        _wait(f"{STUDIO}/login")
        with sync_playwright() as p:
            browser = qa._launch(p, headless="--show" not in sys.argv)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.set_default_timeout(8000)
            try:
                walk(page)
            except Exception as error:
                page.screenshot(path=PICTURES / "stopped-here.png")
                line = next((f.lineno for f in reversed(traceback.extract_tb(error.__traceback__)) if f.filename == __file__), 0)
                problems.append(f"the walk stopped at line {line}: {str(error)[:600]}")
            browser.close()
    finally:
        studio.terminate()
    never = sorted({c.name for controls in guide.SCREENS.values() for c in controls if guide._plain(c.name) not in seen})
    print(f"{len(seen)} names of the guide seen in {time.time() - started:.0f} s. Never seen: {never or 'none'}")
    print("\n".join(dict.fromkeys(problems)) or "The guide and the screens agree.")
    sys.exit(bool(problems or never))
