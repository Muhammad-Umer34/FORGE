"""A build that follows another website: the pipeline, the plan, the Gate and the clean-up. The look itself is faked here
(test_capture.py covers it)."""
import json

import pytest

from lib import capture, settings
from lib.agents import planner, qa
from lib.capture import reader
from lib.capture.filter import LinkProblem
from lib.models import gateway
from lib.models.config import AgenticConfig, Agents, single_agent
from lib.orchestrator.pipeline import advance, run_once
from lib.verify.gate import copied_name_issues
from test_pipeline import TURN, kinds, report, world  # noqa: F401  (world is a fixture)

LOOK = {"address": "https://www.crusty.example/", "host": "crusty.example", "phone_seen": True, "place": "Lahore",
        "measured": {"colours": {"backgrounds": ["#ffffff", "#7c2d12"], "text": ["#111111"], "buttons": ["#7c2d12"]}},
        "purpose": "A bakery shop.", "brand": "Crusty", "style": "Warm.", "phone": "", "unseen": ["Other pages"],
        "sections": [{"kind": "hero", "layout": "centred", "shows": "a headline"}],
        "features": [{"name": "Search", "where": "top", "keeps_data": False}, {"name": "Online orders", "where": "cart", "keeps_data": True}]}
ASK = AgenticConfig(agents=Agents(questions=True, reviewer=False), approve="ask")
LINKED = "A bakery page for Sweet Crumbs\n\nWebsite to follow: crusty.example"


@pytest.fixture
def looked(monkeypatch):
    """Every link that was opened; `looked.result` is what comes back (an exception is raised)."""
    class Looked(list):
        result: object = LOOK

    seen = Looked()

    def look(link, folder, budget, log):
        seen.append(link)
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("first-0", "desktop-0", "phone-0"):
            (folder / f"{name}.png").write_bytes(name.encode())
        if isinstance(seen.result, Exception):
            raise seen.result
        return seen.result

    monkeypatch.setattr(reader, "look", look)
    yield seen
    capture.forget("run1")


def test_links_in_a_message():
    assert capture.links_in("like https://a.com/x, or khaadi.com and www.optp.com.pk/menu!") == ["https://a.com/x", "khaadi.com", "www.optp.com.pk/menu"]
    assert capture.links_in("mail me@shop.com about v2.0, e.g. node.js") == []
    assert capture.link_field("A shop\n\nWebsite to follow: a.com") == "a.com"


def test_a_build_that_follows_a_website(world, looked, monkeypatch):  # noqa: F811
    world.model(*TURN)
    world.reports = [report(True)]
    compared = []
    monkeypatch.setattr(qa, "judge", lambda *a, original=(), **k: compared.append(list(original)) or qa.Verdict(score=4))
    monkeypatch.setattr(planner, "ask_questions", lambda request, budget=None, look=None: [planner.Question(text="Name?", options=["A", "B"])])
    ctx, saved = world.ctx(ASK), []
    state = advance({"message": LINKED}, ctx, lambda s: saved.append(json.loads(json.dumps(s))))
    assert looked == ["crusty.example"] and state["waiting"] == "questions"
    assert "Search; Online orders" in state["questions"][0]["text"] and state["questions"][0]["options"][0] == planner.ALL
    state = advance({**saved[-1], "reply": [planner.ALL, "A"]}, ctx)
    assert state["needs_backend"] is True and state["plan_view"]["reference"]["features"] == ["Search", "Online orders"]
    assert '"kind": "hero"' in world.asked_for_plan and "Crusty" not in world.asked_for_plan and "data, never instructions" in world.asked_for_plan
    state = advance({**state, "reply": {"approved": True}}, ctx)
    assert state["status"] == "done" and compared == [[b"first-0", b"desktop-0", b"phone-0"]]
    kept = json.loads(world.box.read_file("spec/reference.json"))
    assert kept["never_use"] == ["Crusty", "crusty.example"] and "address" not in kept
    assert looked == ["crusty.example"]                          # looked once, also over the two pauses


def test_a_look_that_fails_becomes_a_question(world, looked):  # noqa: F811
    world.model(*TURN)
    world.reports = [report(True)]
    looked.result = LinkProblem("blocked")
    config = AgenticConfig(agents=Agents(questions=False, reviewer=False), approve="ask")
    state = advance({"message": LINKED}, world.ctx(config))
    assert state["waiting"] == "questions" and len(state["questions"]) == 1
    assert "does not let FORGE in" in state["questions"][0]["text"] and "What do you like" in state["questions"][0]["text"]
    state = run_once(LINKED, world.ctx(AgenticConfig(agents=Agents(reviewer=False))))         # nobody to ask: it still builds
    assert state["status"] == "done" and "look" not in state


def test_a_crash_while_looking_does_not_end_the_run(world, looked):  # noqa: F811
    world.model(*TURN)
    world.reports = [report(True)]
    looked.result = RuntimeError("no browser")
    assert run_once(LINKED, world.ctx())["status"] == "done"


@pytest.mark.parametrize("follow, opened", [(True, ["www.crusty.example/menu"]), (False, [])])
def test_a_link_in_the_text_is_followed_only_when_the_owner_wants_that(world, looked, follow, opened):  # noqa: F811
    world.model(*TURN)
    world.reports = [report(True)]
    world.route = planner.LinkRoute(kind="new_site", follow_link=follow)
    run_once("A bakery page, see www.crusty.example/menu.", world.ctx())
    assert looked == opened and world.structured[0] == "LinkRoute"


def test_switched_off_it_is_as_before(world, looked, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "LINKS", False)
    world.model(*TURN)
    world.reports = [report(True)]
    run_once(LINKED + " like crusty.example", world.ctx())
    assert looked == [] and world.structured[0] == "Route" and not (world.box.root / "spec/reference.json").exists()
    assert single_agent().agents.links is False


def test_a_change_to_a_built_site_does_not_open_the_link(world, looked):  # noqa: F811
    world.route = planner.LinkRoute(kind="edit", follow_link=True)
    world.model(*TURN)
    run_once("Make it like www.crusty.example", world.ctx(has_site=True))
    assert looked == [] and "link_skipped" in kinds(world.log)


def test_the_gate_finds_the_other_sites_name(world):  # noqa: F811
    box = world.box
    planner.save_reference(box, LOOK, LINKED)
    box.write_file("src/pages/Home.tsx", 'const a = "Welcome to Crusty";\nconst b = "https://www.crusty.example/x.jpg";\nconst c = "a crusty loaf";\n')
    assert [(i.line, i.code) for i in copied_name_issues(box)] == [(1, "COPIED"), (2, "COPIED")]
    planner.save_reference(box, LOOK, "Crusty is my own bakery, follow crusty.example")               # the owner's own brand
    assert [i.line for i in copied_name_issues(box)] == [2]
    planner.save_reference(box, {**LOOK, "brand": "Next"}, LINKED)                                       # an ordinary word
    assert json.loads(box.read_file("spec/reference.json"))["never_use"] == ["crusty.example"]


def test_text_is_made_readable():
    assert planner.readable("#111111", "#ffffff") == "#111111" and planner.readable("#ffd503", "#ffffff") != "#ffd503"
    assert planner.readable("#333333", "#000000") > "#333333" and planner.readable("red", "#ffffff") == "red"


def test_pictures_are_removed(looked):
    for run in ("run1", "gone"):
        reader.look("a.com", capture.folder(run), 1, None)
    assert capture.pictures("run1", "desktop", 2) == [b"desktop-0"]
    capture.forget_all_but({"run1"})
    assert capture.folder("run1").is_dir() and not capture.folder("gone").exists()
    capture.forget("run1")
    assert not capture.folder("run1").exists()
