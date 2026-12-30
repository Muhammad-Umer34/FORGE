"""FORGE's tests of a site never reach its live database (plans/tests-plan.md): a real browser on a site made from the golden
template, and a local server in the place of Supabase that writes down every request. No model, nothing on the internet."""
import http.server
import shutil
import sys
import threading

import pytest

from lib.agents import qa
from lib.agents.planner import Step, Test
from lib.agents.qa import runtime_errors               # the real one: conftest.py puts a stand-in in the module
from lib.sandbox import sandbox as box
from lib.sandbox.sandbox import TEMPLATE, DockerSandbox, ExecResult, LocalSandbox

needs_template = pytest.mark.skipif(not (TEMPLATE / "node_modules" / "vite").is_dir() or not shutil.which("node"),
                                    reason="the golden template's packages are not installed")

# The page saves when it opens and when its form is sent: over the connection, and to an address typed into the code.
PAGE = """
const save = (to: string, what: string) => fetch(to + "/" + what, { method: "POST", body: "x" }).catch((e) => console.error(e))
const connected = import.meta.env.VITE_SUPABASE_URL as string | undefined
document.body.innerHTML = '<h1>Shop</h1><p></p><form><label>Name <input></label><button>Send order</button></form>'
document.querySelector("p")!.textContent = connected ? "Connected" : "No database"
if (connected) save(connected, "open?" + import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY)
save("LIVE", "typed")
fetch("LIVE/not-caught", { method: "POST" })
navigator.sendBeacon("LIVE/beacon", "x")
new WebSocket("LIVE".replace("http", "ws") + "/socket")
new Image().src = "LIVE/photo.png"
document.querySelector("form")!.onsubmit = (e) => {
  e.preventDefault()
  if (connected) save(connected, "order")
  save("LIVE", "typed-order")
  document.querySelector("h1")!.textContent = "Order sent"
}
console.error("a real mistake")
"""


@pytest.fixture
def live():
    """(address, requests seen)"""
    seen = []

    class Live(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(f"{self.command} {self.path}")
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

        do_POST = do_OPTIONS = do_GET

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Live)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", seen
    server.shutdown()


@needs_template
def test_a_connected_site_is_tested_without_its_database(tmp_path, live):
    address, seen = live
    site = LocalSandbox("shop", tmp_path / "shop").create()
    connection = f"VITE_SUPABASE_URL={address}\nVITE_SUPABASE_PUBLISHABLE_KEY=the-public-key\n"
    (site.root / ".env.local").write_text(connection, encoding="utf-8")
    (site.root / "src" / "main.tsx").write_text(PAGE.replace("LIVE", address), encoding="utf-8")
    order = Test(id="T1", name="Order", steps=[
        Step(action="goto", path="/"), Step(action="expect_text", text="No database"), Step(action="fill", label="Name", value="Test Person"),
        Step(action="click", role="button", name="Send order"), Step(action="expect_text", text="Order sent")])
    try:
        base = site.start_preview()
        report, shots = qa.browse(base, [order], ["/"])
        errors = runtime_errors(base, ["/"])
    finally:
        site.stop()
    assert not report.problem and report.tests[0].passed and shots
    assert set(seen) == {"GET /photo.png"}                       # pictures still load, nothing else got there
    assert report.console_errors == ["a real mistake"] and errors == ["/: a real mistake"]
    assert (site.root / ".env.local").read_text(encoding="utf-8") == connection
    assert site.exec(["npx", "vite", "build"]).ok                # what the owner sees and publishes keeps the connection
    assert any("the-public-key" in f.read_text(encoding="utf-8") for f in (site.root / "dist").rglob("*.js"))
    (site.root / "node_modules").rmdir() if sys.platform == "win32" else (site.root / "node_modules").unlink()   # the link only


@pytest.mark.parametrize("method, url, allowed", [
    ("POST", "http://127.0.0.1:5173/api", True),                 # the test copy itself
    ("GET", "https://fonts.gstatic.com/a.woff2", True), ("GET", "https://api.example.com/weather", True),
    ("POST", "https://api.example.com/mail", False), ("DELETE", "https://api.example.com/1", False),
    ("GET", "https://abc.supabase.co/rest/v1/orders", False), ("POST", "https://ABC.supabase.co/rest/v1/orders", False),
    ("GET", "https://notsupabase.co/logo.png", True),
    ("POST", "http://127.0.0.1:51730/api", False),               # another port that only starts the same
])
def test_what_the_test_browser_may_ask_for(method, url, allowed):
    assert qa.may_request("http://127.0.0.1:5173", method, url) is allowed


def test_docker_site_starts_without_the_connection_and_builds_with_it(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(box, "_run", lambda command, *a: calls.append(command) or ExecResult(0, "", 0.0))
    site = DockerSandbox("shop", tmp_path)
    site._open()
    site.exec(["npm", "run", "build"])
    started = next(c for c in calls if "run" in c[:2])
    assert "VITE_SUPABASE_URL=" in started and "VITE_SUPABASE_PUBLISHABLE_KEY=" in started
    assert calls[-1][-8:] == ["env", "-u", "VITE_SUPABASE_URL", "-u", "VITE_SUPABASE_PUBLISHABLE_KEY", "npm", "run", "build"]


def test_steps_see_what_a_visitor_sees():
    """A list, a box and a field, and a text whose first copy is hidden."""
    from playwright.sync_api import sync_playwright
    page_html = """<p hidden>Downtown</p><p hidden>Secret</p><p id=b>Downtown</p><label>Branch <select><option>North<option>South</select></label>
      <label><input type=checkbox> Agree</label><label>Name <input value="Sam"></label><label>Password <input type=password value="hunter"></label>"""
    with sync_playwright() as p:
        browser = qa._launch(p)
        page = browser.new_page()
        page.set_content(page_html)
        see = lambda text: qa.run_step(page, "", Step(action="expect_text", text=text)) is None
        assert see("Downtown") and see("South") and see("Sam") and not see("Secret") and not see("hunter")
        fill = lambda label, value: qa.run_step(page, "", Step(action="fill", label=label, value=value))
        assert (fill("Branch", "South"), fill("Agree", "yes"), fill("Name", "Ali")) == (None, None, None)
        assert page.evaluate("[document.querySelector('select').value, document.querySelector('[type=checkbox]').checked]") == ["South", True] and see("Ali")
        assert "Timeout" in fill("Colour", "red")
        browser.close()
