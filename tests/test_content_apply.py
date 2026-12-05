"""Putting the owner's business details into the site (D-260): by code, by the same content keys as the samples, with
no model call; the samples stay where the owner gave nothing."""
import asyncio
import json
import uuid

import httpx
import psycopg
import pytest
from conftest import real_image
from fastapi import FastAPI

from agents import file_store, gateway
from agents.content_merge import merge_business_facts_into_artifacts
from agents.content_merge.injector import resolve, upload_paths
from agents.frontend_generator.compiler import compile_site, owner_schedule
from test_backend_agent import salon_plan
from test_integration_checks import parts

PNG = real_image("PNG")
LOGO_ID = "1f0e2d3c-0000-4000-8000-000000000001"


def _all_text(files: dict[str, str]) -> str:
    return "\n".join(v for v in files.values() if isinstance(v, str))


def test_the_owners_values_replace_the_samples_by_key():
    plan = salon_plan()
    details = {"business_name": "Glow Salon", "logo": "/uploads/logo-1f0e2d3c.png",
               "services": [{"name": "Haircut", "price": "Rs. 1,500"}, {"name": "Colour"}]}
    sample_site, owner_site = compile_site(plan, "hair salon", "req_x"), compile_site(plan, "hair salon", "req_x",
                                                                                     details=details)
    text = _all_text(owner_site)
    assert "Glow Salon" in text and "Haircut" in text and "Rs. 1,500" in text and "Colour" in text
    assert "Your Hair Salon" in _all_text(sample_site) and "Your Hair Salon" not in text
    assert "Service 3" not in text                       # the owner gave two services: no third sample row
    assert json.loads(owner_site["content/site.json"])["sample_content"] is False      # both required details given
    partial = compile_site(plan, "hair salon", "req_x", details={})
    assert json.loads(partial["content/site.json"])["sample_content"] is True          # the name still a sample


def test_without_details_the_site_is_exactly_as_before():
    plan = salon_plan()
    assert compile_site(plan, "hair salon", "req_x", details={}) == compile_site(plan, "hair salon", "req_x")


def test_images_get_upload_paths_and_ids_become_paths():
    paths, files = upload_paths({LOGO_ID: ("logo", "image/png", PNG), "2a" * 16: ("members.avatarUrl", "image/jpeg", b"x")})
    assert paths[LOGO_ID] == "/uploads/logo-1f0e2d3c.png" and files["public/uploads/logo-1f0e2d3c.png"] == PNG
    assert any(p.startswith("public/uploads/members-avatarurl-") and p.endswith(".jpg") for p in files)
    assert resolve({"logo": LOGO_ID, "members": [{"avatarUrl": LOGO_ID, "name": LOGO_ID[:4]}]}, paths) == \
        {"logo": paths[LOGO_ID], "members": [{"avatarUrl": paths[LOGO_ID], "name": "1f0e"}]}


def test_opening_hours_become_the_week_the_hours_component_reads():
    week = owner_schedule([{"day": "Monday", "opens": "09:00", "closes": "18:00"}, {"day": "Sunday", "closed": True}])
    monday = next(d for d in week if d["day"] == "Monday")
    assert monday == {"day": "Monday", "dayIndex": 1, "isClosed": False, "openTime": "09:00", "closeTime": "18:00",
                      "displayHours": "9:00 AM - 6:00 PM"}
    assert next(d for d in week if d["day"] == "Tuesday")["isClosed"] is True        # not given: closed, not invented


def test_a_restaurant_open_from_5pm_to_2am_is_shown_as_closing_the_next_day():       # D-278 (friend test)
    week = owner_schedule([{"day": "Friday", "opens": "17:00", "closes": "02:00"}])
    friday = next(d for d in week if d["day"] == "Friday")
    assert friday["displayHours"] == "5:00 PM - 2:00 AM (next day)" and friday["closeTime"] == "02:00"


def test_putting_details_in_calls_no_model(monkeypatch):
    def no_model(*args, **kwargs):
        raise AssertionError("the owner's details must never reach a model")
    monkeypatch.setattr(gateway, "call_structured", no_model)
    monkeypatch.setattr(gateway, "call_files", no_model)
    store = file_store.MemoryFileStore()
    monkeypatch.setattr(file_store, "_active", store)
    plan = salon_plan()
    p = parts(plan)
    store.put("req_apply", {**p["database"], **p["backend"], **p["frontend"]}, "code")
    steps = []
    result = merge_business_facts_into_artifacts(
        plan, "req_apply", "hair salon", {"business_name": "Glow Salon", "logo": LOGO_ID,
                                         "services": [{"name": "Haircut", "price": "Rs. 1,500"}]},
        {LOGO_ID: ("logo", "image/png", PNG)}, {}, steps.append, build=False)
    assert result["ok"] and result["failed"] == [] and result["images"] == 1 and result["sample_banner"] is False
    saved = _all_text(store.read("req_apply"))
    assert "Glow Salon" in saved and "/uploads/logo-1f0e2d3c.png" in saved
    assert any("links checked" in s for s in steps)


# ---------------------------------------------------------------- the route, on the test database
from pg_support import migrate_test_database, new_engine, requires_db, session_dependency  # noqa: E402


@requires_db
def test_update_my_site_through_the_api(monkeypatch):
    from agents.database_generator.provision import plain_url
    from backend.core.config import settings
    from backend.core.deps import get_verified_user_id
    from backend.db.session import get_session
    from backend.routes.business_details import router

    migrate_test_database()
    url = plain_url(settings.TEST_DATABASE_URL)
    store = file_store.MemoryFileStore()
    monkeypatch.setattr(file_store, "_active", store)
    plan, rid = salon_plan(), f"req_{uuid.uuid4().hex[:12]}"
    p = parts(plan)
    store.put(rid, {**p["database"], **p["backend"], **p["frontend"]}, "code")
    with psycopg.connect(url, autocommit=True) as conn:
        user = conn.execute("INSERT INTO users (email, password_hash, display_name) VALUES (%s, 'x', 'A') RETURNING id",
                            (f"a{uuid.uuid4().hex[:8]}@example.com",)).fetchone()[0]
        pid = conn.execute("INSERT INTO projects (owner_id, name) VALUES (%s, 'Salon') RETURNING id", (user,)).fetchone()[0]
        conn.execute("INSERT INTO requests (id, project_id, prompt, status) VALUES (%s, %s, 'salon', 'planned')", (rid, pid))
        for path, content in (("forge/plan.json", plan.model_dump_json()),
                              ("forge/build.json", json.dumps({"business_type": "hair salon"}))):
            conn.execute("INSERT INTO generated_files (request_id, path, sha256, content, written_by) "
                         "VALUES (%s, %s, 'x', %s, 'code')", (rid, path, content))

    async def go():
        engine = new_engine()
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_session] = session_dependency(engine)
        app.dependency_overrides[get_verified_user_id] = lambda: user
        base = f"/api/projects/{pid}/details"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=120) as c:
            uploaded = (await c.post(f"{base}/images", params={"key": "logo"},
                                     files={"file": ("logo.png", PNG, "image/png")})).json()
            image, url_of["logo"] = uploaded["id"], uploaded["url"]
            await c.put(base, json={"values": {"business_name": "Glow Salon", "logo": image,
                                               "services": [{"name": "Haircut", "price": "Rs. 1,500"}]}})
            applied = await c.post(f"{base}/apply")
        await engine.dispose()
        return applied, image, url_of

    url_of = {}
    try:
        applied, image, _ = asyncio.run(go())
    finally:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("DELETE FROM users WHERE id = %s", (user,))
    body = applied.json()
    assert applied.status_code == 200 and body["ok"] and body["sample_banner"] is False and body["images"] == 1
    assert any("links checked" in s for s in body["steps"])
    saved = _all_text(store.read(rid))
    assert "Glow Salon" in saved and url_of["logo"] in saved          # the Storage link, not a copied file (D-270)


def test_the_sample_banner_in_the_layout_follows_the_required_details():
    """Live check (journal #38): the layout printed the banner always; only site.json's flag changed."""
    plan = salon_plan()
    full = {"business_name": "Glow Salon", "services": [{"name": "Haircut", "price": "Rs. 1,500"}]}
    assert "Sample content:" in compile_site(plan, "hair salon", "req_x")["app/layout.tsx"]
    # services are kept in Site data (D-268): the name is the only required detail
    assert "Sample content:" not in compile_site(plan, "hair salon", "req_x", details={"business_name": "G"})["app/layout.tsx"]
    assert "Sample content:" not in compile_site(plan, "hair salon", "req_x", details=full)["app/layout.tsx"]


def test_a_kept_logo_is_in_the_first_build_before_any_other_detail():     # D-281
    plan = salon_plan()
    url = "https://example.supabase.co/storage/v1/object/public/site-images/p/logo-1600.webp"
    built = compile_site(plan, "hair salon", "req_x", details={"logo": url})
    assert url in _all_text(built) and "Sample content:" in built["app/layout.tsx"]    # the rest is still a sample
    assert url not in _all_text(compile_site(plan, "hair salon", "req_x"))
