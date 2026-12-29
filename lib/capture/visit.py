"""Open one public page in the capture browser, politely (robots.txt, no disguise), and say plainly when it cannot be."""
import re
import threading
import time
from urllib.parse import urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx

from lib.capture.filter import Filter, LinkProblem, check_link

DESKTOP = {"width": 1440, "height": 900}
OPEN_SECONDS, SETTLE_SECONDS, LOOK_SECONDS = 25, 15, 90
LAHORE = {"latitude": 31.5204, "longitude": 74.3587}       # given only when a site offers nothing but "use my location"

HUMAN = re.compile(r"(confirm|verify|prove|check)[^.]{0,30} (you are|you're|if you are)[^.]{0,12} human|not a (ro)?bot|unusual traffic|"
                   r"checking your browser|just a moment|enable javascript and cookies to continue|security verification", re.I)
_VIDEO = re.compile(r"\.(mp4|webm|mov|m3u8|m4s|mpd)(\?|$)", re.I)
_SIGNATURE = "() => (document.body ? document.body.innerText.length : 0) + ':' + document.documentElement.scrollHeight"
_EMPTY = """() => { const b = document.body; if (!b) return true;
  const seen = [...document.querySelectorAll('img,canvas,video,svg')].some(e => { const r = e.getBoundingClientRect(); return r.width * r.height > 40000 });
  return b.innerText.trim().length < 40 && !seen }"""
_PRIVATE = """() => { const seen = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 4 && r.height > 4 && s.visibility !== 'hidden' && +s.opacity > .1 };
  const has = q => [...document.querySelectorAll(q)].some(seen);
  if (has('input[autocomplete^="cc-"], input[name*="cardnumber" i], input[name*="card_number" i]')) return 'payment';
  return has('input[type=password], input[autocomplete="one-time-code"]') ? 'login' : '' }"""


class Clock:
    """The time left for one look."""
    def __init__(self, seconds: float = LOOK_SECONDS):
        self.end = time.monotonic() + seconds

    def left(self) -> float:
        return self.end - time.monotonic()

    def ms(self, most: float) -> float:
        return max(500, min(most, self.left()) * 1000)


def start(p, proxy: Filter):
    """(browser, page). Everything the page loads goes through the filter; tabs it opens are closed."""
    from lib.agents.qa import _launch
    browser = _launch(p, proxy={"server": proxy.url, "bypass": "<-loopback>"},
                      args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"])
    context = browser.new_context(viewport=DESKTOP, service_workers="block", accept_downloads=False,
                                  geolocation=LAHORE, color_scheme="light")
    context.set_default_timeout(5000)                        # Playwright's own 30 s would use up the whole look
    page = context.new_page()

    def count(request) -> None:
        proxy.requests += request.url.startswith("http")

    context.on("request", count)
    context.on("page", lambda tab: tab.close())
    context.route(_VIDEO, lambda route: route.abort())       # a film would use up the data limit
    return browser, page


def hard_stop(browser, clock: Clock) -> threading.Timer:
    """Closes the browser when the time is over. A page can keep its own scripts busy for ever, and Playwright waits
    for them without a limit; closing is the only way out. Cancel it when the look is done."""
    loop, close = browser._loop, browser._impl_obj.close     # shortcut: Playwright's own parts, a test covers them; replace when evaluate() takes a timeout
    timer = threading.Timer(clock.left(), lambda: loop.call_soon_threadsafe(lambda: loop.create_task(close())))
    timer.daemon = True
    timer.start()
    return timer


def allowed(proxy: Filter, link: str) -> None:
    """Raise when the site's robots.txt asks programs to stay away from this page."""
    parts = urlsplit(link)
    if parts.netloc not in proxy.rules:
        proxy.rules[parts.netloc] = _rules(proxy, parts)
    rules = proxy.rules[parts.netloc]
    if rules and not rules.can_fetch("*", link):
        raise LinkProblem("not_allowed")


def _rules(proxy: Filter, parts) -> RobotFileParser | None:
    try:
        with httpx.Client(proxy=proxy.url, timeout=8, follow_redirects=True) as client:
            with client.stream("GET", f"{parts.scheme}://{parts.netloc}/robots.txt") as answer:
                if answer.status_code != 200:
                    return None                               # no rules; a site that is down fails when it is opened
                text = b""
                for part in answer.iter_bytes():
                    text += part
                    if len(text) > 500_000:
                        break
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError):
        return None
    rules = RobotFileParser()
    rules.parse(text.decode("utf-8", "replace").lstrip("\ufeff").splitlines())
    return rules


def settle(page, clock: Clock) -> None:
    """Wait until the text and the height have stayed the same for 2 seconds."""
    from playwright.sync_api import Error
    end, last, since = time.monotonic() + min(SETTLE_SECONDS, clock.left()), None, time.monotonic()
    while time.monotonic() < end:
        try:
            now = page.evaluate(_SIGNATURE)
        except Error:                                         # the page is moving on to another address
            now = None
        if now is None or now != last:
            last, since = now, time.monotonic()
        elif time.monotonic() - since >= 2 and not now.startswith("0:"):
            return
        page.wait_for_timeout(300)


def parsed(page, clock: Clock) -> None:
    """Wait for the page to be read in, but not for ever: one slow tracker can hold that up while everything else is there."""
    from playwright.sync_api import TimeoutError
    try:
        page.wait_for_load_state("domcontentloaded", timeout=clock.ms(8))
    except TimeoutError:
        pass


def check_human(page) -> None:
    title, text = page.title(), page.evaluate("() => document.body ? document.body.innerText.slice(0, 3000) : ''")
    if len(text) < 1500 and HUMAN.search(f"{title}\n{text}"):
        raise LinkProblem("robot_check")


def check(page) -> None:
    """Raise when what is on the screen is a robot check or a page for private details."""
    check_human(page)
    if private := page.evaluate(_PRIVATE):
        raise LinkProblem(private)


def _why(proxy: Filter, host: str, error: str) -> str:
    if host in proxy.refused:
        return proxy.refused[host]
    if "ERR_CERT" in error or "ERR_SSL" in error:
        return "certificate"
    if "Timeout" in error or "ERR_TIMED_OUT" in error:
        return "timeout"
    if "Download is starting" in error or "ERR_ABORTED" in error:
        return "not_a_page"
    return "unreachable"


def _open(page, proxy: Filter, link: str, clock: Clock) -> None:
    from playwright.sync_api import Error
    failed: list[str] = []

    def note(request) -> None:
        if request.is_navigation_request() and request.frame == page.main_frame:
            failed.append(urlsplit(request.url).hostname or "")

    check_link(link)
    page.on("requestfailed", note)
    try:
        answer = page.goto(link, wait_until="commit", timeout=clock.ms(OPEN_SECONDS))
        parsed(page, clock)
    except Error as error:
        raise LinkProblem(_why(proxy, failed[-1] if failed else urlsplit(link).hostname or "", str(error))) from None
    finally:
        page.remove_listener("requestfailed", note)
    host = urlsplit(page.url).hostname or ""
    if host in proxy.refused:
        raise LinkProblem(proxy.refused[host])
    if answer is None:
        return
    kind = answer.headers.get("content-type", "text/html")
    if answer.ok and "html" not in kind:
        raise LinkProblem("not_a_page")
    if not answer.ok:
        settle(page, clock)
        check_human(page)
        code = answer.status
        raise LinkProblem("missing" if code in (404, 410) else "login" if code == 401 else "broken" if code >= 500 else "blocked")


def _others(link: str, typed: str, reason: str) -> str:
    """Another form of the same address worth one more try, or ''."""
    parts = urlsplit(link)
    if reason in ("not_found", "certificate"):
        host = parts.netloc[4:] if parts.netloc.startswith("www.") else "www." + parts.netloc
        return urlunsplit(parts._replace(netloc=host))
    if reason == "unreachable" and "://" not in typed:
        return urlunsplit(parts._replace(scheme="http"))
    return link if reason == "timeout" else ""


def open_page(page, proxy: Filter, typed: str, clock: Clock) -> None:
    """Open what the owner typed and wait until it is steady, or raise LinkProblem."""
    link = check_link(typed)
    allowed(proxy, link)
    try:
        _open(page, proxy, link, clock)
    except LinkProblem as problem:
        other = _others(link, typed, problem.reason)
        if not other or clock.left() < OPEN_SECONDS:
            raise
        try:
            allowed(proxy, other)
            _open(page, proxy, other, clock)
        except LinkProblem as second:
            raise (second if second.reason == "not_allowed" else problem) from None
    settle(page, clock)
    check_human(page)
    if page.evaluate(_EMPTY):
        _open(page, proxy, page.url, clock)
        settle(page, clock)
        if page.evaluate(_EMPTY):
            raise LinkProblem("blank")
    if urlsplit(page.url).hostname != urlsplit(link).hostname:
        allowed(proxy, page.url)
