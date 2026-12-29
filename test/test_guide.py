"""The chat's guide to FORGE against the real screens, routes and settings, in both directions: what the guide names must
exist, and what a person can click must be in the guide."""
import re
from dataclasses import replace

import pytest
import tree_sitter
import tree_sitter_typescript

from lib import settings
from lib.agents import guide
from lib.api.app import app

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
