"""The chat's guide to FORGE against the real screens, routes and settings, in both directions: what the guide names must
exist, and what a person can click must be in the guide."""
import json
import re
import sys
from dataclasses import replace
from pathlib import Path

import pytest
import tree_sitter
import tree_sitter_typescript

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))          # for `python test/test_guide.py`
from lib import settings
from lib.agents import guide
from lib.api.app import app
from lib.orchestrator import pipeline
from lib.queue import worker

STUDIO = settings.HOME / "app" / "src"
SCREENS = {p.name if p.parent.name == "components" else p.relative_to(STUDIO / "app").as_posix(): p
           for p in sorted(STUDIO.rglob("*.tsx")) if "__tests__" not in p.parts and p.name != "ui.tsx"}
CLICKED = {"Button", "button", "a", "Link", "summary", "label"}
# Names a person can press or fill in that are given as an attribute, and the shared parts that draw them.
NAMED = {"Field": ("label",), "ConfirmDialog": ("confirmLabel", "cancelLabel"), "ForgotForm": ("submitLabel",), "Segmented": ()}
PARSER = tree_sitter.Parser(tree_sitter.Language(tree_sitter_typescript.language_tsx()))


def _strings(node) -> list[str]:
    """The texts an expression can show. "" stands for one that only the running page knows."""
    kind = node.type
    if kind == "string":
        return [node.text.decode()[1:-1]]
    if kind == "template_string":
        return [re.sub(r"\$\{[^}]*\}", "{}", node.text.decode()[1:-1])]
    if kind == "ternary_expression":
        return _strings(node.child_by_field_name("consequence")) + _strings(node.child_by_field_name("alternative"))
    if kind == "binary_expression":                       # a && <Icon/>
        return _strings(node.child_by_field_name("right"))
    if kind in ("jsx_expression", "parenthesized_expression"):
        return [s for child in node.named_children if child.type != "comment" for s in _strings(child)]
    return [""] if kind in ("identifier", "member_expression", "call_expression") else []


def _attributes(tag) -> dict:
    return {a.named_children[0].text.decode(): a.named_children[-1] for a in tag.named_children if a.type == "jsx_attribute"}


def _texts(node) -> list[str]:
    plain = " ".join(" ".join(c.text.decode().split()) for c in node.named_children if c.type == "jsx_text").strip()
    found = [plain] if plain else [s for c in node.named_children if c.type == "jsx_expression" for s in _strings(c)]
    return found or [s for c in node.named_children if c.type == "jsx_element" for s in _texts(c)]


def read(source: bytes) -> tuple[set[str], set[str]]:
    """What can be pressed or filled in on a screen, and the parts with a click or an address that this reader does not know."""
    found, unknown, stack = set(), set(), [PARSER.parse(source).root_node]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        if node.type == "pair" and node.child_by_field_name("key").text in (b"label", b"title"):      # TABS, DEVICES, EXAMPLES
            found |= set(_strings(node.child_by_field_name("value")))
        if node.type not in ("jsx_element", "jsx_self_closing_element"):
            continue
        tag = node if node.type == "jsx_self_closing_element" else node.child_by_field_name("open_tag")
        if tag.child_by_field_name("name") is None:       # <>...</>
            continue
        name, attributes = tag.child_by_field_name("name").text.decode(), _attributes(tag)
        if name in CLICKED:
            texts = _texts(node) if tag is not node else []
            found |= set(texts or (_strings(attributes["title"]) if "title" in attributes else [""]))
        elif name in NAMED:
            found |= {s for a in NAMED[name] if a in attributes for s in _strings(attributes[a])}
        elif {"onClick", "href"} & attributes.keys():
            unknown.add(name)
    return found, unknown


ON_SCREEN = {file: read(path.read_bytes()) for file, path in SCREENS.items()}
LISTED = {(c.file, c.name) for controls in guide.SCREENS.values() for c in controls}
NAMES = {name for _, name in LISTED}


def test_everything_a_person_can_press_is_in_the_guide():
    shown = {(file, name) for file, (names, _) in ON_SCREEN.items() for name in names}
    new = shown - LISTED - guide.LEFT_OUT.keys()
    assert not new, (f"New on the screen and not in the chat's guide: {sorted(new)}. Add each to SCREENS in lib/agents/guide.py with what it does "
                     "and when it is hidden, and check FLOWS, CONNECTED and IMPOSSIBLE. If the chat need not know it, add it to LEFT_OUT with the reason.")
    strange = {file: parts for file, (_, parts) in ON_SCREEN.items() if parts}
    assert not strange, f"Parts that can be clicked and that this test cannot read yet: {strange}. Add them to CLICKED or NAMED in this file."


def test_everything_in_the_guide_is_on_the_screen():
    def there(file, name):
        # A name that reaches the button through a variable is read from the file's text.
        return file in ON_SCREEN and (name in ON_SCREEN[file][0] or ("" in ON_SCREEN[file][0] and f'"{name}"' in SCREENS[file].read_text(encoding="utf-8")))
    gone = [entry for entry in sorted(LISTED | guide.LEFT_OUT.keys()) if not there(*entry)]
    assert not gone, f"In lib/agents/guide.py and no longer on the screen: {gone}. Rename or remove them there, also in FLOWS."


def test_the_reader_finds_a_new_button_and_a_part_it_does_not_know():
    names, unknown = read(b'const A = () => <><IconButton onClick={go} /><Button onClick={go}>{busy ? "Wait" : `Copy ${n} sites`}</Button></>;')
    assert names == {"Wait", "Copy {} sites"} and unknown == {"IconButton"}


def test_every_page_and_route_is_in_the_guide():
    pages = {"/" + p.parent.relative_to(STUDIO / "app").as_posix().removeprefix(".") for p in (STUDIO / "app").rglob("page.tsx")}
    assert pages == guide.PAGES.keys()
    routes = {f"{method} {r.path}" for r in app.routes if r.path.startswith("/api/") for method in r.methods - {"HEAD"}}
    assert routes == guide.ROUTES.keys(), "Name the button for a new route in ROUTES (lib/agents/guide.py), or call it internal."
    known = NAMES | {"Home page", "Site page"}
    assert not [name for name in (*guide.PAGES.values(), *guide.ROUTES.values()) if name not in known and not name.startswith("(internal")]


def test_the_words_of_the_guide_use_real_names_and_real_numbers():
    words = guide.text(guide.Now(built=True, team=True))
    assert not guide.invented(words) and not re.search(r"\{\w*\}", words)
    assert not settings.QUICK_BUILD, "Quick build is on again: move its two entries from LEFT_OUT to SCREENS."
    screens = " ".join(path.read_text(encoding="utf-8") for path in SCREENS.values())
    assert screens.count(guide.FULL_BUILD) >= 3 and screens.count(guide.CHANGE) >= 2 and "about a minute" not in screens
    source = (settings.HOME / "lib/orchestrator/pipeline.py").read_text(encoding="utf-8")
    assert "(first + asked)[:5]" in source                    # "up to 5 questions"


def test_what_forge_cannot_do_is_still_true():
    for what, _, word in guide.IMPOSSIBLE:
        found = [n for n in (*NAMES, *guide.ROUTES) if re.search(word, n, re.I)]
        assert not found, f"The guide says FORGE cannot do this: {what}. But there is now: {found}."


@pytest.mark.parametrize("name, now, reason", [
    ("Publish", dict(built=True), "only team accounts"),
    ("Publish", dict(built=True, team=True), ""),
    ("Publish", dict(built=True, team=True, published=True), "Publish again"),
    ("Details", dict(), "not been built"),
    ("Connect Supabase", dict(built=True, has_database=True, supabase=True), ""),
    ("Connect Supabase", dict(built=True, has_database=True, supabase=True, linked=True, waiting=2, can_push=True), "connected already"),
    ("Connect Supabase", dict(built=True, has_database=True), "not set up"),
    ("Connect Supabase", dict(built=True, supabase=True), "saves no data"),
    ("Put the database live", dict(built=True, has_database=True, supabase=True, linked=True, waiting=2, can_push=True), ""),
    ("Put the database live", dict(built=True, has_database=True, supabase=True, waiting=2), "connected first"),
    ("Put the database live", dict(built=True, has_database=True, supabase=True, linked=True, project=True), "nothing is waiting"),
    ("Put the database live", dict(built=True, has_database=True, supabase=True, problem=True), "connected first"),
    ("Put the database live", dict(built=True, has_database=True, supabase=True, linked=True, problem=True), "a problem"),
    ("Use the team's project instead", dict(built=True, team=True, has_database=True, supabase=True, waiting=1, can_push=True), ""),
    ("Connect the site", dict(built=True, has_database=True, supabase=True, linked=True, project=True, can_push=True), ""),
])
def test_the_guide_says_what_this_person_sees_and_why_not(name, now, reason):
    line = next(line for line in guide.text(guide.Now(**now)).splitlines() if line.startswith(f"- [[{name}]]:"))
    assert (reason in line and "NOT ON THE SCREEN NOW" in line) if reason else "NOT ON THE SCREEN NOW" not in line


def test_a_feature_that_is_switched_off_is_not_mentioned(monkeypatch):
    monkeypatch.setattr(settings, "LINKS", False)
    monkeypatch.setattr(settings, "BUILDS_PER_DAY", 7)
    words = guide.text(replace(guide.Now(), built=True))
    assert "[[Website to follow]]" not in words and "7 builds a day" in words


def test_invented_names_are_found_and_marks_are_removed():
    answer = 'Open [[Details]] and press "[[Show all 12 steps]]", then [[Report a problem]]. On your site, [[Order now]].'
    assert guide.invented(answer, "<Button>Order now</Button>") == ["Report a problem"]
    assert guide.unmarked(answer).startswith('Open "Details" and press "Show all 12 steps", then')


@pytest.mark.parametrize("answer, now, shown", [
    ("1. Open [[Details]]. 2. [[Connect Supabase]].", dict(built=True, has_database=True, supabase=True), ["open_details", "connect_supabase"]),
    ("[[Connect Supabase]] is done. Press [[Put the database live]].", dict(built=True, has_database=True, supabase=True, linked=True, waiting=1, can_push=True), ["open_details"]),
    ("Only teams can [[Publish]]. Use [[Download zip]].", dict(built=True), ["download"]),
    ("Press [[Publish]], then [[Undo this change]].", dict(built=True, team=True), []),          # these act at once: the chat never offers them
    ("Look in [[Preview]] at [[Phone]], and in [[Code]].", dict(built=True), ["open_preview", "open_code"]),
    ("Press [[Open admin panel]].", dict(built=True, admin=True), ["open_admin"]),
    ("Later: [[Details]], [[Download zip]].", dict(), []),                                       # nothing is built yet
    ("Press [[Launch rocket]] or Download zip.", dict(built=True), []),                          # an unknown name, and one that is not marked
])
def test_an_answer_gets_only_the_buttons_it_names_and_the_person_can_use(answer, now, shown):
    assert guide.buttons(answer, guide.Now(**now)) == shown


def test_the_sorter_knows_every_control_and_what_forge_cannot_do():
    """A new button is known to the sorter without anyone adding it to a prompt."""
    menu = guide.menu()
    for name in ("Publish", "Connect Supabase", "Undo this change", "Rename this site", "Delete this site"):
        assert f"- {name}: " in menu
    assert all(what in menu for what, _, _ in guide.IMPOSSIBLE) and "To-do app" not in menu and "{" not in menu
    assert guide.real(["publish", "[[Connect Supabase]]", "Launch rocket", "Publish"]) == ["Publish", "Connect Supabase"]


@pytest.mark.parametrize("wanted, now, shown", [
    ("Connect Supabase", dict(supabase=True), ["connect_supabase"]),
    ("Put the database live", dict(supabase=True), ["connect_supabase"]),                                    # the step before it
    ("Put the database live", dict(supabase=True, linked=True, can_push=True), ["open_details"]),            # now called "Connect the site"
    ("Connect Supabase", dict(supabase=True, linked=True, project=True), ["open_details"]),                  # connected already
    ("Connect Supabase", dict(has_database=False, supabase=True), []),
    ("Download zip", dict(), ["download"]),
    ("Publish", dict(team=True), []),
])
def test_what_the_owner_wants_done_gives_its_button_even_when_the_answer_names_none(wanted, now, shown):
    assert guide.buttons("Sure.", guide.Now(**{"built": True, "has_database": True, **now}), [wanted]) == shown


def test_the_order_of_a_build_is_the_one_in_the_guide():
    order = ["route", "look", "questions", "answers", "plan", "approve", "build", "check_qa", "check_data", "fix", "keep_best", "check_review", "finish"]
    assert [step for step in pipeline.STEPS if step in order] == order and len(pipeline.STEPS) == len(order) + 2, (     # and answer, move_content
        "The steps of a build changed. Read FLOWS in lib/agents/guide.py again, then change this list.")


# ---------------------------------------------------------------- the same person and site, in the guide and on the real screen
STATES = STUDIO / "__tests__" / "guide.json"
SQL = [{"name": "1_orders.sql", "sql": "CREATE TABLE orders (id int);"}]


def _database(**changes) -> dict:
    """The answers lib/backend/connect.py `overview` can give."""
    available, linked, dashboard = (changes.pop(k, d) for k, d in (("available", True), ("linked", False), ("dashboard", "")))
    return {"has_database": True, "rules": [], "migrations": ["1_orders.sql"], "can_push": False, "applied": [], "pending": [], "problem": "",
            "connected": False, "sql": [], "approval": "", "admin": False, "login": "", "trial": False, "can_move": False, **changes, "supabase": {"available": available, "linked": linked, "dashboard": dashboard}}


WAITS = {"pending": ["1_orders.sql"], "can_push": True}
DONE = {"applied": ["1_orders.sql"], "connected": True}
CASES = {
    "not built": (0, 0, 0, _database(has_database=False)),
    "not built, team": (0, 1, 0, _database(has_database=False)),
    "saves no data": (1, 0, 0, _database(has_database=False)),
    "saves no data, team": (1, 1, 0, _database(has_database=False)),
    "published": (1, 1, 1, _database(has_database=False)),
    "server without Supabase": (1, 0, 0, _database(available=False, problem="Only team members can put a database live.")),
    "server without Supabase, team": (1, 1, 0, _database(available=False, **WAITS)),
    "not connected": (1, 0, 0, _database()),
    "not connected, team": (1, 1, 0, _database(**WAITS)),
    "not connected, team, project not set up": (1, 1, 0, _database(problem="The team's project is not set up.")),
    "not connected, team, all live": (1, 1, 0, _database(applied=["1_orders.sql"])),
    "with an admin panel": (1, 0, 0, _database(admin=True, login="needed", trial=True)),
    "connected, first time, with an admin panel": (1, 0, 0, _database(linked=True, sql=SQL, admin=True, login="needed", trial=True, **WAITS)),
    "made before content was kept in the database": (1, 0, 0, _database(can_move=True)),
    "connected, live, made before that": (1, 0, 0, _database(linked=True, dashboard="https://supabase.example/p", can_move=True, **DONE)),
    "connected, live, no admin login": (1, 0, 0, _database(linked=True, dashboard="https://supabase.example/p", login="needed", **DONE)),
    "connected, live, with an admin login": (1, 0, 0, _database(linked=True, dashboard="https://supabase.example/p", login="set", **DONE)),
    "connected, first time": (1, 0, 0, _database(linked=True, sql=SQL, **WAITS)),
    "connected, live": (1, 0, 0, _database(linked=True, dashboard="https://supabase.example/p", **DONE)),
    "connected, a new change waits": (1, 0, 0, _database(linked=True, dashboard="https://supabase.example/p", sql=SQL, **{**DONE, **WAITS})),
    "connected, site not joined": (1, 0, 0, _database(linked=True, dashboard="https://supabase.example/p", applied=["1_orders.sql"], can_push=True)),
    "connected, Supabase does not answer": (1, 0, 0, _database(linked=True, dashboard="https://supabase.example/p", connected=True, problem="No answer.")),
    "connection ended": (1, 0, 0, _database(dashboard="https://supabase.example/p", connected=True, problem="No longer connected.")),
}


def states() -> list[dict]:
    """Every case, with the buttons the guide says are on the site's page and the ones it says are not."""
    always, out = guide.Control("", "", "").hidden, []
    for name, (built, team, published, data) in CASES.items():
        project = {"id": "p1", "name": "Golden Crust", "built": built, "published_url": "https://x.pages.dev" if published else ""}
        now = worker.now_of(project, {"id": "u1", "is_team": team}, data)
        said = [(c.name, not c.hidden(now)) for place, controls in guide.SCREENS.items() if place.startswith("Site page") and "followed" not in place
                for c in controls if c.hidden not in (always, guide._links)]
        out.append({"name": name, "project": {**project, "built": bool(built)}, "team": bool(team), "database": data,
                    "shown": [n for n, shown in said if shown], "hidden": [n for n, shown in said if not shown]})
    return out


def test_the_studio_is_tested_with_what_the_guide_says(monkeypatch):
    """app/src/__tests__/guide.test.tsx draws the site's page in each of these cases and looks for the buttons."""
    monkeypatch.setattr(worker.accounts, "builds_left", lambda user: 5)
    assert json.loads(STATES.read_text(encoding="utf-8")) == states(), "Write the file again with: python test/test_guide.py"


if __name__ == "__main__":
    worker.accounts.builds_left = lambda user: 5
    STATES.write_text(json.dumps(states(), indent=1) + "\n", encoding="utf-8", newline="\n")
