"""Stock photos: the search, the download, the Builder's two tools and the Gate's two checks, against a pretend
Pixabay. No model and no network."""
import io
import json
import zipfile

import httpx
import pytest

from lib import db, photos, settings
from lib.agents import builder, prompts
from lib.models.config import AgenticConfig, load_config, single_agent
from lib.orchestrator.runlog import RunLog
from lib.sandbox import sandbox as sandboxes
from lib.verify import gate
from test_api import sign_up, studio  # noqa: F401  (a fixture)
from test_core import PLAN, ScriptedSandbox, _run
from fakes import say

KEY = "12345-secret-photo-key"
JPEG = b"\xff\xd8\xff\xe0" + bytes(range(256)) * 20 + b"\r\n\xff\xd9"          # bytes that are not valid text


def hit(number, **more):
    return {"id": number, "description": f"Photo {number}", "tags": "bread", "user": "ann", "imageWidth": 4000,
            "imageHeight": 3000, "pageURL": f"https://pixabay.com/photos/{number}/",
            "largeImageURL": f"https://pixabay.com/get/{number}.jpg", "isAiGenerated": False, "isLowQuality": False, **more}


@pytest.fixture
def pixabay(monkeypatch, tmp_path):
    """Answers like Pixabay. `hits` is what a search finds; `answer` replaces every answer; `asked` keeps the requests."""
    class Service:
        hits, answer, asked = [hit(1), hit(2), hit(3)], None, []

        def handle(self, request):
            self.asked.append(request)
            if isinstance(self.answer, Exception):
                raise self.answer
            if self.answer:
                return self.answer
            return httpx.Response(200, json={"hits": self.hits}) if request.url.path == "/api/" else httpx.Response(200, content=JPEG)

    service = Service()
    service.asked = []
    client = httpx.Client(transport=httpx.MockTransport(service.handle))
    monkeypatch.setattr(photos.httpx, "get", client.get)
    monkeypatch.setattr(photos.httpx, "stream", client.stream)
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(settings, "PIXABAY_API_KEY", KEY)
    return service


@pytest.fixture
def box(tmp_path):
    return ScriptedSandbox(tmp_path / "site").create()


@pytest.fixture
def tools(box):
    return builder.Toolbox(box, RunLog("r"), planned=True, stock_photos=True)


def find(tools, query="fresh bread", shape="wide"):
    return tools._find_photo(builder.FindPhotoArgs(query=query, shape=shape)).content


def use(tools, number):
    return tools._use_photo(builder.UsePhotoArgs(id=number)).content


def test_a_photo_is_found_saved_and_listed(tools, box, pixabay):
    assert find(tools).splitlines()[0] == "1: Photo 1 (1280x960)"
    assert 'src="/images/fresh-bread-1.jpg" width={1280} height={960}' in use(tools, 1)
    assert (box.root / "public/images/fresh-bread-1.jpg").read_bytes() == JPEG
    assert json.loads(box.read_file("src/photos.json")) == [
        {"id": 1, "file": "/images/fresh-bread-1.jpg", "description": "Photo 1", "photographer": "ann",
         "page": "https://pixabay.com/photos/1/"}]
    assert tools.edit_seq == 1                                     # so `complete` needs a new check
    assert "image, not text" in tools._view(builder.ViewArgs(path="public/images/fresh-bread-1.jpg")).content


def test_search_leaves_out_used_ai_made_and_low_quality_photos(tools, pixabay):
    pixabay.hits = [hit(1), hit(2, isAiGenerated=True), hit(3, isLowQuality=True), hit(4, description=None)]
    assert find(tools).splitlines() == ["1: Photo 1 (1280x960)", "4: bread (1280x960)"]
    use(tools, 1)
    assert find(tools) == "4: bread (1280x960)"


def test_the_same_search_is_remembered_for_a_day(pixabay):
    photos.search("Fresh  Bread", "wide")
    photos.search("fresh bread", "wide")
    assert len(pixabay.asked) == 1
    photos.search("fresh bread", "tall")
    assert len(pixabay.asked) == 2 and pixabay.asked[1].url.params["orientation"] == "vertical"
    db.run("UPDATE photo_searches SET at = '2020-01-01T00:00:00+00:00'")
    photos.search("fresh bread", "wide")
    assert len(pixabay.asked) == 3


def test_only_listed_photos_and_at_most_the_limit(tools, pixabay):
    assert "did not list" in use(tools, 1)
    for number in range(1, builder.MAX_PHOTOS + 2):
        pixabay.hits = [hit(number)]
        find(tools, f"bread {number}")
        answer = use(tools, number)
    assert f"at most {builder.MAX_PHOTOS}" in answer and len(tools._photo_list()) == builder.MAX_PHOTOS
    for number in range(20):
        last = find(tools, f"cake {number}")
    assert "no photo searches are left" in last


@pytest.mark.parametrize("answer", [httpx.Response(429), httpx.Response(400, text="bad key"), httpx.Response(200, text="<html>"),
                                    httpx.ReadTimeout("slow"), httpx.ConnectError("down")])
def test_a_failed_search_is_told_without_the_key(tools, pixabay, answer, caplog):
    pixabay.answer = answer
    told = find(tools)
    assert told.startswith("Not found") and "icons" in told
    assert KEY not in told + caplog.text
    with pytest.raises(photos.PhotoError) as error:
        photos.search("bread", "wide")
    assert KEY not in str(error.value) and error.value.__suppress_context__ | (error.value.__context__ is None)


def test_saving_waits_for_the_plan_and_asks_for_the_credit_once(tools, box, pixabay):
    tools.planned = False
    find(tools)
    assert "call plan first" in use(tools, 1) and tools.edit_seq == 0
    tools.planned = True
    assert "no photo credit yet" in use(tools, 1)
    box.write_file("src/components/Footer.tsx", '<a href="https://pixabay.com/">Photos from Pixabay</a>')
    assert "credit" not in use(tools, 2)


@pytest.mark.parametrize("config, steps", [(AgenticConfig(), 2 + builder.PHOTO_STEPS), (single_agent(), 2)])
def test_a_turn_with_photos_has_more_steps(box, monkeypatch, pixabay, config, steps):
    script = [say("", PLAN)] + [say("", ("search", {"query": f"word {n}"})) for n in range(20)]
    outcome, _, _ = _run(box, monkeypatch, *script, config=config, max_steps=2)
    assert outcome.steps == steps


def test_nothing_found(tools, pixabay):
    pixabay.hits = []
    assert "no photo fits" in find(tools)


@pytest.mark.parametrize("answer", [httpx.Response(404), httpx.Response(302, headers={"location": "http://127.0.0.1/"}),
                                    httpx.Response(200, content=b"<html>not a photo"), httpx.ReadTimeout("slow"),
                                    httpx.Response(200, content=b"\xff\xd8\xff" + b"x" * photos.MAX_BYTES)])
def test_a_bad_download_saves_nothing(tools, box, pixabay, answer):
    find(tools)
    pixabay.answer = answer
    assert use(tools, 1).startswith("Not saved")
    assert not (box.root / "public/images").exists() and tools._photo_list() == [] and tools.edit_seq == 0


@pytest.mark.parametrize("url", ["http://pixabay.com/a.jpg", "https://pixabay.com.evil.test/a.jpg", "https://127.0.0.1/a.jpg"])
def test_downloads_only_from_pixabay(pixabay, url):
    with pytest.raises(photos.PhotoError):
        photos.download(url)
    assert pixabay.asked == []


def test_the_builder_uses_a_photo_and_never_sees_the_key(box, monkeypatch, pixabay):
    page = ("edit", {"path": "src/pages/Home.tsx", "search": "<main", "replace":
                     '<a href="https://pixabay.com/">Photos</a><img src="/images/fresh-bread-2.jpg" alt="" /><main'})
    outcome, model, log = _run(box, monkeypatch, say("", PLAN), say("", ("find_photo", {"query": "fresh bread"})),
                               say("", ("use_photo", {"id": 2})), say("", page), say("", ("check", {})),
                               say("", ("complete", {"summary": "Done.", "criteria_met": ["c1"]})), config=AgenticConfig())
    assert (box.root / "public/images/fresh-bread-2.jpg").read_bytes() == JPEG
    assert all({"find_photo", "use_photo"} <= set(offered) for offered in model.offered)     # from the first step on
    site = "".join(p.read_text(encoding="utf-8", errors="replace") for p in box.root.rglob("*") if p.is_file() and ".git" not in p.parts)
    assert KEY not in repr(model.seen) + repr(log.events) + site and "pixabay.com/get" not in repr(model.seen) + site


@pytest.mark.parametrize("off", ["key", "switch", "config", "database turn"])
def test_without_photos_nothing_changes(box, monkeypatch, pixabay, off):
    systems = []
    real = builder.gateway._agent_step
    monkeypatch.setattr(builder.gateway, "_agent_step", lambda system, *a: (systems.append(system), real(system, *a))[1])
    if off == "key":
        monkeypatch.setattr(settings, "PIXABAY_API_KEY", "")
    if off == "switch":
        monkeypatch.setattr(settings, "PHOTOS", False)
    system = prompts.BUILDER_DATABASE if off == "database turn" else prompts.BUILDER
    config = single_agent() if off == "config" else AgenticConfig()
    config.limits.builder_steps = 2
    _, model, _ = _run(box, monkeypatch, say("", PLAN), say("", ("list_files", {})), config=config, system=system)
    assert not {"find_photo", "use_photo"} & {*model.offered[0], *model.offered[1]}
    assert systems[0] == system


def test_the_prompt_changes_when_photos_are_on():
    assert prompts.BUILDER.count(prompts.NO_PHOTOS) == 1


def test_the_evaluation_runs_without_photos():
    for name in ("full", "full-backend", "single-agent"):
        assert load_config(settings.HOME / "eval" / "configs" / f"{name}.json").agents.photos is False


def test_gate_finds_a_missing_image_and_a_missing_credit(tools, box, pixabay):
    find(tools)
    use(tools, 1)
    assert gate.photo_issues(box) == []                           # saved but not shown: no credit needed
    box.write_file("src/pages/Home.tsx", '<img src="/images/fresh-bread-1.jpg" />\n<img src="/images/none.jpg" />\n')
    missing, credit = gate.photo_issues(box)
    assert (missing.file, missing.line) == ("src/pages/Home.tsx", 2) and "/images/none.jpg" in missing.message
    assert "Photos from Pixabay" in credit.message
    assert gate.run_gate(box).failed_step == "photos"
    box.write_file("src/pages/Home.tsx", '<img src="/images/fresh-bread-1.jpg" /><a href="https://pixabay.com/">Photos</a>')
    assert gate.photo_issues(box) == [] and gate.secret_issues(box) == []
    box.write_file("src/photos.json", "broken")
    assert "valid photo list" in gate.photo_issues(box)[0].message


def test_going_back_removes_a_new_photo_and_brings_an_old_one_back(tools, box, pixabay):
    before = box.head()
    find(tools)
    use(tools, 1)
    with_photo = box.commit("photo")
    file = box.root / "public/images/fresh-bread-1.jpg"
    box.restore(before, "back")
    assert not file.exists()
    box.restore(with_photo, "forward")
    assert file.read_bytes() == JPEG


def test_docker_gets_the_photo_as_bytes(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(sandboxes, "_run", lambda command, cwd, timeout, stdin=None: (
        sent.append(stdin), sandboxes.ExecResult(0, "true", 0.1))[1])
    site = sandboxes.DockerSandbox("test", tmp_path / "site")
    site.write_file("public/images/a.jpg", JPEG)
    monkeypatch.setattr(site, "list_files", lambda: ["public/images/a.jpg"])
    site._resync()
    assert sent == [JPEG, JPEG]


def test_commands_still_get_text_in_and_out(tmp_path):
    import sys
    done = sandboxes._run([sys.executable, "-c", "import sys; print(len(sys.stdin.buffer.read())); print('\\u00e9'.encode())"],
                          tmp_path, 30, JPEG)
    assert done.ok and done.output.splitlines()[0] == str(len(JPEG)) and "\r" not in done.output


def test_the_studio_shows_and_zips_the_photo(studio, tmp_path):  # noqa: F811
    sign_up(studio)
    project = studio.post("/api/projects", json={"message": "One"}).json()["project"]["id"]
    folder = settings.PROJECTS / project / "public" / "images"
    folder.mkdir(parents=True)
    (folder / "a.jpg").write_bytes(JPEG)
    (folder / "a.svg").write_text("<svg/>", encoding="utf-8")
    address = f"/api/projects/{project}/image"
    shown = studio.get(address, params={"path": "public/images/a.jpg"})
    assert shown.content == JPEG and shown.headers["content-type"] == "image/jpeg"
    assert studio.get(address, params={"path": "public/images/a.svg"}).status_code == 404
    assert studio.get(address, params={"path": "../../t.db"}).status_code == 400
    zipped = zipfile.ZipFile(io.BytesIO(studio.get(f"/api/projects/{project}/zip").content))
    assert zipped.read("public/images/a.jpg") == JPEG
    studio.post("/api/auth/logout")
    assert studio.get(address, params={"path": "public/images/a.jpg"}).status_code == 401
    sign_up(studio, "b@example.com")
    assert studio.get(address, params={"path": "public/images/a.jpg"}).status_code == 404
