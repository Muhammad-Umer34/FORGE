"""The business details API (D-259) on the test database: only the owner reads or writes; the form follows the latest
built plan; images are checked by their bytes; deleting the project removes everything."""
import asyncio
import uuid

import httpx
import psycopg
import pytest
from conftest import real_image
from fastapi import FastAPI

from agents.database_generator.provision import plain_url
from backend.core.config import settings
from backend.core.deps import get_verified_user_id
from backend.db.session import get_session
from backend.routes import owner_data
from backend.routes.business_details import MAX_IMAGES, router
from backend.services.images import image_type
from pg_support import migrate_test_database, new_engine, requires_db, session_dependency
from test_backend_agent import salon_plan

pytestmark = requires_db
PNG = real_image("PNG")
JPEG = real_image("JPEG")
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 64
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def _url() -> str:
    return plain_url(settings.TEST_DATABASE_URL or "")


@pytest.fixture
def project():
    migrate_test_database()
    with psycopg.connect(_url(), autocommit=True) as conn:
        user = conn.execute("INSERT INTO users (email, password_hash, display_name) VALUES (%s, 'x', 'B') RETURNING id",
                            (f"b{uuid.uuid4().hex[:8]}@example.com",)).fetchone()[0]
        pid = conn.execute("INSERT INTO projects (owner_id, name) VALUES (%s, 'Salon') RETURNING id", (user,)).fetchone()[0]
    yield {"user": user, "project": pid}
    with psycopg.connect(_url(), autocommit=True) as conn:
        conn.execute("DELETE FROM users WHERE id = %s", (user,))


def _built(project_id) -> None:
    rid = f"req_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(_url(), autocommit=True) as conn:
        conn.execute("INSERT INTO requests (id, project_id, prompt, status) VALUES (%s, %s, 'salon', 'planned')",
                     (rid, project_id))
        conn.execute("INSERT INTO generated_files (request_id, path, sha256, content, written_by) "
                     "VALUES (%s, 'forge/plan.json', 'x', %s, 'code')", (rid, salon_plan().model_dump_json()))


def run(scenario):
    async def go():
        engine = new_engine()
        app = FastAPI()
        app.include_router(router)
        app.include_router(owner_data.router)
        app.dependency_overrides[get_session] = session_dependency(engine)
        who = {"id": None}
        app.dependency_overrides[get_verified_user_id] = lambda: who["id"]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            try:
                return await scenario(client, who)
            finally:
                await engine.dispose()
    return asyncio.run(go())


def test_images_are_told_by_their_bytes():
    assert image_type(PNG) == "image/png" and image_type(JPEG) == "image/jpeg"
    assert image_type(WEBP) == "image/webp"
    assert image_type(SVG) is None and image_type(b"MZ\x90\x00 an exe renamed .png") is None


def test_the_form_needs_a_built_site_and_follows_its_plan(project):
    base = f"/api/projects/{project['project']}/details"

    async def scenario(client, who):
        who["id"] = project["user"]
        before = await client.get(base)
        _built(project["project"])
        after = await client.get(base)
        return before, after

    before, after = run(scenario)
    assert before.status_code == 404 and "Build your site first" in before.json()["message"]
    body = after.json()
    keys = {f["key"] for g in body["groups"] for f in g["fields"]}
    # the services list and its categories are kept in Site data, so the form does not ask for them (D-268)
    assert keys == {"business_name", "logo", "photos"}
    assert (body["required_filled"], body["required_total"]) == (0, 1) and body["values"] == {"business_name": "Salon"}   # the project name until changed


def test_saving_checks_each_field_and_keeps_partial_answers(project):
    base = f"/api/projects/{project['project']}/details"
    _built(project["project"])

    async def scenario(client, who):
        who["id"] = project["user"]
        bad = await client.put(base, json={"values": {"business_name": "x" * 300}})
        ok = await client.put(base, json={"values": {"business_name": "Glow Salon"}})
        more = await client.put(base, json={"values": {"services": [{"name": "Cut", "price": "Rs. 1500"}]}})
        got = await client.get(base)
        return bad, ok, more, got

    bad, ok, more, got = run(scenario)
    assert bad.status_code == 422 and bad.json()["field"] == "business_name" and "under 200" in bad.json()["message"]
    assert ok.json()["required_filled"] == 1 and more.json()["required_filled"] == 1
    assert got.json()["values"] == {"business_name": "Glow Salon"}       # services live in Site data (D-268)


def test_uploads_are_checked_and_only_the_owner_reaches_them(project, memory_storage):
    base = f"/api/projects/{project['project']}/details"
    _built(project["project"])

    async def scenario(client, who):
        who["id"] = project["user"]
        up = lambda data, name="a.png", key="logo": client.post(f"{base}/images", params={"key": key},  # noqa: E731
                                                                files={"file": (name, data, "image/png")})
        good = await up(PNG)
        svg = await up(SVG, "logo.svg")
        renamed = await up(b"MZ\x90\x00 not an image", "photo.png")
        unknown = await up(PNG, key="not_a_field")
        huge = await up(PNG + b"\x00" * settings.MAX_IMAGE_UPLOAD_BYTES)
        image_id = good.json()["id"]
        saved = await client.put(base, json={"values": {"logo": image_id}})
        mine = await client.get(f"{base}/images/{image_id}")
        who["id"] = uuid.uuid4()                                             # someone else
        theirs = await client.get(f"{base}/images/{image_id}")
        theirs_form = await client.get(base)
        who["id"] = project["user"]
        for _ in range(MAX_IMAGES - 1):
            await up(JPEG, "p.jpg", "photos")
        over = await up(JPEG, "p.jpg", "photos")
        gone = await client.delete(f"{base}/images/{image_id}")
        return good, svg, renamed, unknown, huge, saved, mine, theirs, theirs_form, over, gone

    good, svg, renamed, unknown, huge, saved, mine, theirs, theirs_form, over, gone = run(scenario)
    assert good.status_code == 200 and good.json()["mime"] == "image/webp"          # cleaned and stored (D-270)
    stored = [path for (bucket, path) in memory_storage.files if bucket == "site-images"]
    assert stored and all(path.startswith(f"{project['project']}/") for path in stored)
    assert svg.status_code == 422 and renamed.status_code == 422 and "PNG, JPEG or WebP" in svg.json()["message"]
    assert unknown.status_code == 422 and huge.status_code == 413
    assert saved.status_code == 200 and mine.status_code == 307 and mine.headers["location"].endswith("-400.webp")
    assert theirs.status_code == 404 and theirs_form.status_code == 404
    assert over.status_code == 422 and f"at most {MAX_IMAGES}" in over.json()["message"] and gone.json()["ok"]


def test_deleting_the_project_removes_details_and_images(project):
    base = f"/api/projects/{project['project']}/details"
    _built(project["project"])

    async def scenario(client, who):
        who["id"] = project["user"]
        await client.put(base, json={"values": {"business_name": "Glow"}})
        await client.post(f"{base}/images", params={"key": "logo"}, files={"file": ("a.png", PNG, "image/png")})

    run(scenario)
    with psycopg.connect(_url(), autocommit=True) as conn:
        conn.execute("DELETE FROM projects WHERE id = %s", (project["project"],))
        left = [conn.execute(f"SELECT count(*) FROM {t} WHERE project_id = %s", (project["project"],)).fetchone()[0]
                for t in ("business_details", "site_assets")]
    assert left == [0, 0]


def test_the_theme_logo_becomes_the_site_logo_once(project, memory_storage):     # D-270
    from backend.db.session import make_sessionmaker
    from backend.routes.business_details import keep_logo

    async def go():
        engine = new_engine()
        try:
            async with make_sessionmaker(engine)() as session:
                first = await keep_logo(session, project["project"], PNG, "logo.png")
                again = await keep_logo(session, project["project"], PNG, "other.png")
            return first, again
        finally:
            await engine.dispose()

    first, again = asyncio.run(go())
    assert first and again is None                                    # an existing logo is never replaced
    with psycopg.connect(_url(), autocommit=True) as conn:
        values = conn.execute("SELECT values FROM business_details WHERE project_id = %s", (project["project"],)).fetchone()[0]
    assert values["logo"] == first
    assert any(path.endswith("-icon-180.png") for _, path in memory_storage.files)


def test_the_form_names_the_list_kept_in_site_data_and_quick_add_counts(project):     # friend test: menu not found
    from agents.database_generator import provision
    from backend.services import site_data
    plan = salon_plan()
    _built(project["project"])
    pid = str(project["project"])
    site_data.use_pool(None)
    site_data.pool(_url())
    made = provision.provision(plan.data_entities, _url(), pid)
    provision.register(_url(), pid, made, "req_details")
    base = f"/api/projects/{pid}"

    async def scenario(client, who):
        who["id"] = project["user"]
        before = (await client.get(f"{base}/details")).json()
        (services,) = before["site_lists"]
        assert services["table"] == "services" and services["label"] == "Services"
        assert {c["name"] for c in services["columns"]} >= {"name", "duration", "price"}
        assert "photo" not in {c["name"] for c in services["columns"]}
        assert "Stylists" in before["site_data_names"] and "Appointments" not in before["site_data_names"]
        # the quick add posts to the same owner-data endpoint the Site data page uses
        added = await client.post(f"{base}/data/services", json={"name": "Blow dry", "duration": 30, "price": 15})
        assert added.status_code == 200 and added.json()["ok"]
        after = (await client.get(f"{base}/details")).json()
        assert after["site_lists"][0]["rows"] == services["rows"] + 1
        who["id"] = uuid.uuid4()                             # somebody else's project stays closed
        assert (await client.get(f"{base}/details")).status_code == 404

    try:
        run(scenario)
    finally:
        provision.drop(_url(), pid)
        site_data.pool().close()
        site_data.use_pool(None)
