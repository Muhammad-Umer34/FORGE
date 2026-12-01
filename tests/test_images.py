"""Every uploaded picture is cleaned before it is stored (D-270): decoded and saved again as WebP in three widths,
so a phone photo's location never reaches the site, and a file that only pretends to be a picture is refused."""
import asyncio
import io

import pytest
from PIL import Image

from backend.services import images
from conftest import real_image


def test_a_phone_photo_loses_its_location_and_gets_three_widths():
    photo = real_image("JPEG", (2000, 1000), gps=True)
    assert Image.open(io.BytesIO(photo)).getexif().get(0x8825)            # the location is there before
    out = images.variants(photo)
    assert sorted(out) == [400, 800, 1600]
    for width, data in out.items():
        stored = Image.open(io.BytesIO(data))
        assert stored.format == "WEBP" and stored.width == width and not stored.getexif()


def test_small_pictures_are_never_enlarged():
    assert {Image.open(io.BytesIO(d)).width for d in images.variants(real_image("PNG", (120, 80))).values()} == {120}


@pytest.mark.parametrize("data", [b"<svg onload=alert(1)/>", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, b"MZ\x90 an exe"])
def test_anything_but_a_real_picture_is_refused(data):
    with pytest.raises(images.ImageRefused):
        images.variants(data)


def test_stored_pictures_sit_under_their_project(memory_storage):
    out = asyncio.run(images.store("proj-1", real_image()))
    assert out["url"].endswith("-1600.webp") and images.sized(out["url"], 400).endswith("-400.webp")
    assert {p for _, p in memory_storage.files} == {f"{out['path']}-{w}.webp" for w in images.SIZES}
    asyncio.run(images.remove(out["path"]))
    assert not memory_storage.files


def test_a_logo_gets_square_icons_and_the_site_a_share_card():
    logo = real_image("PNG", (300, 120))
    icons = images.icons(logo)
    assert {s: Image.open(io.BytesIO(d)).size for s, d in icons.items()} == {32: (32, 32), 180: (180, 180)}
    card = Image.open(io.BytesIO(images.share_card("Ayesha's Cakes", "Cakes for your moments", "#b45309", logo)))
    assert card.size == (1200, 630) and card.format == "PNG"
    assert images.share_card("A", "B", "not a colour")                      # a bad colour falls back, never fails


def test_the_layout_points_at_the_logo_icons_and_the_share_card():
    from agents.frontend_generator import compile_site
    from test_backend_agent import salon_plan
    base = "https://storage.test/site-images/p/abc"
    layout = compile_site(salon_plan(), "hair salon", "req_x", details={
        "logo": f"{base}-1600.webp", "share_image": "https://storage.test/site-images/p/share-1.png"})["app/layout.tsx"]
    assert f'"icon": "{base}-icon-32.png"' in layout and f'"apple": "{base}-icon-180.png"' in layout
    assert '"url": "https://storage.test/site-images/p/share-1.png"' in layout
    assert '"icons"' not in compile_site(salon_plan(), "hair salon", "req_x")["app/layout.tsx"]   # samples: none


def test_the_form_speaks_the_owners_words():
    from agents.content_merge.form_handler import item_label
    assert item_label("avatarUrl") == item_label("imageUrl") == "Photo" and item_label("authorName") == "Author name"


# ---------------------------------------------------------------- Day 3: visitors' photos, downloads, thumbnails
PROJECT = "11111111-2222-4333-8444-555555555555"


def _site():
    from backend.services.site_data import Storage
    table = {"name": "orders", "role": "submission",
             "columns": [{"name": "design", "type": "image", "label": "Design photo", "required": False}]}
    return Storage(PROJECT, "site_x", "role_x", {"tables": [table]}), table


@pytest.mark.parametrize("value", ["https://evil.example/x.png", "/visitor-files/99999999-2222-4333-8444-555555555555/"
                                   + "a" * 32, f"/visitor-files/{PROJECT}/../../etc", "/api/photos/1"])
def test_a_form_takes_only_photos_this_site_stored(value):
    from backend.services.site_data import SiteDataError, _visitor_files
    storage, table = _site()
    with pytest.raises(SiteDataError, match="upload 'Design photo' again"):
        _visitor_files(storage, table, {"design": value})
    _visitor_files(storage, table, {"design": f"/visitor-files/{PROJECT}/{'a' * 32}"})       # its own: accepted


def test_a_visitor_photo_is_private_and_needs_the_site_key(monkeypatch, memory_storage):
    import httpx
    from fastapi import FastAPI

    from backend.routes import site_data as route
    storage, _ = _site()

    async def known(session, key):
        return storage if key == "fsk_right" else None
    monkeypatch.setattr(route, "_storage", known)
    app = FastAPI()
    app.include_router(route.router)
    app.dependency_overrides[route.get_session] = lambda: None

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            send = lambda key, data: client.post("/api/site-data/visitor-files", headers={"X-Forge-Site-Key": key},  # noqa: E731
                                                 files={"file": ("d.jpg", data, "image/jpeg")})
            return await send("fsk_wrong", real_image("JPEG")), await send("fsk_right", b"<svg/>"), \
                await send("fsk_right", real_image("JPEG", gps=True))
    wrong, svg, good = asyncio.run(go())
    assert wrong.status_code == 401 and svg.status_code == 422 and good.status_code == 201
    path = good.json()["path"]
    assert path.startswith(f"/visitor-files/{PROJECT}/")
    assert {b for b, _ in memory_storage.files} == {"visitor-uploads"}               # never the public bucket


def test_the_download_is_the_site_without_packages():
    import zipfile

    from agents import build_worker
    archive = zipfile.ZipFile(io.BytesIO(build_worker.site_zip({"app/page.tsx": "export default 1",
                                                               "package.json": "tampered"})))
    names = archive.namelist()
    assert "website/app/page.tsx" in names and "website/README.txt" in names and "website/package.json" in names
    assert not any("node_modules" in n or "/.next/" in n for n in names)
    assert archive.read("website/package.json") != b"tampered"                 # the template's own stays


def test_thumbnails_open_only_forges_own_previews():
    from agents import thumbnail
    with pytest.raises(ValueError):
        thumbnail.capture("https://example.com")
