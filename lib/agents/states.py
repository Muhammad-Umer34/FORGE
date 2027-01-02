"""
What a page shows when its list is empty, when the database does not answer, and when saving fails (plans/data-plan.md, part A, step 5).

A program opens every page that reads the owner's rows in a real browser, with the database as it is, without an answer, and without rows.
After that it repeats the data tests that save something, and lets the saving fail: no page may then say that it worked. No model.
The pages mark their messages as the Builder's rules say (CONTENT_PAGE_RULES): role="status" for "nothing here yet", role="alert" for a fault.
"""
import re
import time
from collections.abc import Callable

from lib.agents import codemap, qa
from lib.backend import testdb
from lib.backend.access_matrix import filled
from lib.verify import copies

MAX_PAGES = 8
MAX_SAVES = 6
WAIT = 10                              # seconds: Supabase's library asks again a few times before it gives up
_SHOWN = "role => [...document.querySelectorAll(`[role=${role}]`)].some(e => e.innerText.trim() && e.checkVisibility())"
_BUSY = "() => [...document.querySelectorAll('[aria-busy=true]')].some(e => e.checkVisibility())"


def _result(name: str, problems: list[str]) -> qa.TestResult:
    return qa.TestResult("s", name, not problems, int(not problems), 1, "; ".join(problems))


def _routes(sandbox) -> list[str]:
    """The pages a visitor can open by their address. One with a part that changes ("/menu/:id") is left out."""
    found = dict.fromkeys(r if r.startswith("/") else f"/{r}" for pages in codemap.read(sandbox).pages.values() for r in pages)
    return [r for r in found if not re.search(r"[:*]", r) and not r.startswith("/admin")][:MAX_PAGES] or ["/"]


def _open(browser, base: str, db: testdb.TestDatabase, route: str, until: Callable) -> tuple[list[str], bool, list[str]]:
    """(the lines on the page, whether `until` came true, crashes)."""
    context, crashes = qa.safe_context(browser, base, set(), database=db.url, viewport=qa.DESKTOP), []
    try:
        page = context.new_page()
        page.on("pageerror", lambda e: crashes.append(f"the page crashed: {str(e).splitlines()[0][:200]}"))
        page.goto(base + route, wait_until="networkidle", timeout=15000)
        stop = time.monotonic() + WAIT
        while not (came := until(page)) and time.monotonic() < stop and not crashes:
            page.wait_for_timeout(200)
        return page.inner_text("body").splitlines(), came, crashes
    finally:
        context.close()


def _pages(browser, base: str, db: testdb.TestDatabase, routes: list[str], lists: list[str], rows: copies.Texts) -> list[qa.TestResult]:
    reads: dict[str, set[str]] = {}
    for route in routes:
        first = len(db.calls)
        _open(browser, base, db, route, lambda page: not page.evaluate(_BUSY))
        # A list is a table that gave several rows. One row, such as the phone number in the footer, may just be left out.
        if read := {c.table for c in db.calls[first:] if c.op == "select" and c.table in lists and c.rows}:
            reads[route] = {c.table for c in db.calls[first:] if c.table in read and c.rows > 1}

    def look(route: str, until: Callable, missing: str) -> list[str]:
        lines, came, problems = _open(browser, base, db, route, until)
        if not "".join(lines).strip():
            return problems or ["the page is blank"]
        kept = [f"it still shows {what}: that is a copy in the code" for what in copies.find(rows, lines)]
        return problems + kept + ([missing] if not came and not problems else [])

    found = []
    db.down = "all"
    for route in reads:
        found.append(_result(f"The page {route} when the database does not answer", look(
            route, lambda page: page.evaluate(_SHOWN, "alert"),
            'nothing says that it could not load. Show a message with role="alert" and a button to try again')))
    db.down = ""
    db.clear(lists)
    for route, several in reads.items():
        found.append(_result(f"The page {route} when nothing is in its list yet", look(
            route, lambda page, several=several: not page.evaluate(_BUSY) and not page.evaluate(_SHOWN, "alert")
            and (not several or page.evaluate(_SHOWN, "status")),
            f'an empty answer ({", ".join(sorted(several or lists))}) is no fault and not "loading": show a short message with role="status", such as "Nothing here yet"')))
    return found


def _sees(page, step) -> bool:
    """Is what this step expects on the page now? A message of a fault does not count, and neither does what somebody typed in a field."""
    if step.action == "expect_url":
        return bool(re.search(re.escape(step.path.rstrip("/")) + r"/?([?#].*)?$", page.url))
    place = page.get_by_text(step.text) if step.action == "expect_text" else page.get_by_role(step.role, name=step.name)
    return any(not one.evaluate("e => !!e.closest('[role=alert], input, textarea, select')") for one in place.filter(visible=True).all())


def _saving_fails(browser, base: str, db: testdb.TestDatabase, test) -> list[str] | None:
    """The test again, but its first saving is refused. None when it saves in another way than with a click just before."""
    steps = test.steps
    saved = next(n for n, s in enumerate(steps) if s.action == "expect_data" and s.table != testdb.PEOPLE)
    click = next((n for n in range(saved, -1, -1) if steps[n].action == "click"), None)
    if click is None:
        return None
    after = []
    for step in steps[click + 1:]:
        if step.action in ("goto", "click", "fill"):
            break
        if step.action != "expect_data":
            after.append(step)
    context = qa.safe_context(browser, base, set(), database=db.url, viewport=qa.DESKTOP)
    try:
        page = context.new_page()
        page.on("dialog", lambda d: d.accept())
        for step in steps[:click]:
            if step.action != "expect_data" and qa.run_step(page, base, step):
                return None
        before, refused = [_sees(page, s) for s in after], db.refused
        db.down = "writes"
        if qa.run_step(page, base, steps[click]):
            return None
        stop = time.monotonic() + WAIT
        while not page.evaluate(_SHOWN, "alert") and time.monotonic() < stop:
            page.wait_for_timeout(200)
        if db.refused == refused:
            return None
        problems = [f'it says "{s.text or s.name or s.path}", but the database refused and nothing was saved: check `error` first'
                    for s, was in zip(after, before) if not was and _sees(page, s)]
        if not page.evaluate(_SHOWN, "alert"):
            problems.append('nothing tells the person that it was not saved. Show a message with role="alert" and keep what they typed')
        return problems
    finally:
        db.down = ""
        context.close()


def check(sandbox, tests: list, prepare: Callable) -> list[qa.TestResult]:
    """`tests`: the data tests that passed. `prepare(db, test, ids)` puts the rows in place that one of them needs."""
    from playwright.sync_api import sync_playwright
    lists = filled(sandbox.root)
    code = "\n".join(sandbox.read_file(rel) for rel in sandbox.list_files() if rel.startswith("src/") and rel.endswith(codemap._CODE)
                     and not rel.startswith(codemap._STOCK) and not rel.endswith("database.types.ts"))
    found = [_result(f"The site shows its {t.replace('_', ' ')}", [f"no page reads the table {t}, so what the owner changes there is never seen"])
             for t in lists if not re.search(rf"\b{re.escape(t)}\b", code)]
    saving = [t for t in tests if any(s.action == "expect_data" and s.table != testdb.PEOPLE for s in t.steps)][:MAX_SAVES]
    with testdb.open_database(sandbox.root) as db, sync_playwright() as p:
        base = sandbox.start_preview(db.values)
        with db.postgres.connect() as conn:
            rows = copies.texts(conn, lists)
        ids = db.accounts()
        db.remember()
        browser = qa._launch(p)
        try:
            for test in saving:
                prepare(db, test, ids)
                problems = _saving_fails(browser, base, db, test)
                if problems is not None:
                    found.append(_result(f"{test.name}, when saving fails", problems))
            db.reset()
            found += _pages(browser, base, db, _routes(sandbox), lists, rows) if lists else []
        finally:
            browser.close()
    for n, result in enumerate(found, 1):
        result.id = f"s{n}"
    return found
