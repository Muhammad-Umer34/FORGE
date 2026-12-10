# D:\FYP\FORGE-1\backend\routes\business_details.py
"""
The business details form (D-259): the owner's real name, logo, phone, links, photos and lists for their site.
Only the project's owner reads or changes them. The form comes from the latest built plan (`forge/plan.json`), so it
asks only for what the site uses. Values are stored in `business_details`, images in `site_assets`; neither is ever
sent to a model.
"""
import asyncio
import hashlib
import json
import logging
import uuid
from collections import defaultdict

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from agents.backend_generator.site_lists import owner_fields, site_lists
from agents.content_merge import filled, form_view, merge_business_facts_into_artifacts, validate
from agents.state import BuildPlan, ContentField
from backend.core.config import settings
from backend.core.deps import get_verified_user_id
from backend.db.session import get_session
from backend.db.tables import BusinessDetails, Project, SiteAsset, SiteStorage
from backend.services import images, site_data
from backend.services.storage import StorageError

STORAGE_DOWN = "Pictures cannot be saved right now. Please try again in a minute."

router = APIRouter(prefix="/api/projects/{project_id}/details", tags=["Business details"])
MAX_IMAGES = 60            # a gallery list holds up to 30 photos, plus the logo and main picture


logger = logging.getLogger(__name__)


def _refused(status: int, message: str, field: str | None = None, **extra) -> JSONResponse:
    return JSONResponse(status_code=status, content={"ok": False, "message": message, "field": field, **extra})


async def _owned(session: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return bool(await session.scalar(select(Project.id).where(Project.id == project_id, Project.owner_id == user_id)))


async def latest_build(session: AsyncSession, project_id: uuid.UUID) -> tuple[dict, str] | None:
    """(plan, request id) of the project's latest built site, as stored by the Frontend Agent."""
    row = (await session.execute(text(
        "SELECT g.content, g.request_id FROM generated_files g JOIN requests r ON r.id = g.request_id "
        "WHERE r.project_id = :p AND g.path = 'forge/plan.json' ORDER BY g.updated_at DESC LIMIT 1"),
        {"p": project_id})).first()
    return (json.loads(row[0]), row[1]) if row else None


def _fields(plan: dict) -> list[ContentField]:
    """What the owner is asked for: lists kept in Site data are left out (D-268)."""
    return owner_fields(BuildPlan.model_validate(plan))


async def _values(session: AsyncSession, project_id: uuid.UUID) -> dict:
    row = await session.get(BusinessDetails, project_id)
    return dict(row.values) if row else {}


async def _images(session: AsyncSession, project_id: uuid.UUID) -> list[dict]:
    rows = (await session.execute(select(SiteAsset.id, SiteAsset.key, SiteAsset.filename, SiteAsset.mime,
                                         func.length(SiteAsset.bytes))
                                  .where(SiteAsset.project_id == project_id).order_by(SiteAsset.created_at))).all()
    return [{"id": str(r[0]), "key": r[1], "filename": r[2], "mime": r[3], "size": r[4]} for r in rows]


async def _context(session, project_id, user_id):
    """(plan, refusal): the refusal when the project is not the user's or has no built site yet."""
    if not await _owned(session, project_id, user_id):
        return None, _refused(404, "Project not found.")
    built = await latest_build(session, project_id)
    if not built:
        return None, _refused(404, "Build your site first: the form asks for what your site uses.")
    return built[0], None


QUICK_ADD = ("name", "title", "price", "category", "description")     # asked even when optional; photos stay in Site data


async def _kept_in_site_data(session: AsyncSession, project_id: uuid.UUID, plan: dict) -> dict:
    """What the site keeps on the Site data page (D-268): the lists of things for sale, with how many items each
    holds now and the columns a quick add asks for, and the names of everything the owner keeps there."""
    p = BuildPlan.model_validate(plan)
    tables = {e.name: e for e in p.data_entities}
    counts: dict[str, int] = {}
    stored = await session.scalar(select(SiteStorage).where(SiteStorage.project_id == project_id))
    if stored:
        try:
            summary = await asyncio.to_thread(site_data.owner_summary, site_data.Storage(
                str(project_id), stored.schema_name, stored.role_name, stored.contract))
            counts = {t["name"]: t["rows"] for t in summary}
        except Exception:                                  # the count is a nicety: the form must still open
            counts = {}
    lists = [{"table": name, "label": tables[name].label or name.replace("_", " ").capitalize(),
              "rows": counts.get(name),
              "columns": [{"name": f.name, "label": f.label or f.name.replace("_", " ").capitalize(), "type": f.type,
                           "required": f.required, "options": f.options}
                          for f in tables[name].fields if f.type not in ("image", "reference")
                          and (f.required or f.name in QUICK_ADD)]}
             for name in dict.fromkeys(site_lists(p).values())]
    names = [e.label or e.name.replace("_", " ").capitalize() for e in p.data_entities if e.role != "submission"]
    return {"site_lists": lists, "site_data_names": names}


from agents.database_generator.owner_rows import stated_hours  # noqa: E402  (D-299)


@router.get("")
async def get_details(project_id: uuid.UUID, user_id: uuid.UUID = Depends(get_verified_user_id),
                      session: AsyncSession = Depends(get_session)):
    plan, refused = await _context(session, project_id, user_id)
    if refused:
        return refused
    fields, values = _fields(plan), await _values(session, project_id)
    done, total = filled(fields, values)
    shown = {f.key: values[f.key] for f in fields if f.key in values}
    if "business_name" not in shown and any(f.key == "business_name" for f in fields):
        project = await session.get(Project, project_id)         # the project's name is the business's name until changed
        if project and project.name.strip():
            shown["business_name"] = project.name.strip()
    said = stated_hours(plan)
    if said and "hours" not in shown and any(f.key == "hours" for f in fields):
        shown["hours"] = said                                      # what the owner typed in the request (D-299)
    return {"ok": True, "groups": form_view(fields, plan.get("sample_content") or {}),
            "values": shown,
            "images": await _images(session, project_id), "required_filled": done, "required_total": total,
            **await _kept_in_site_data(session, project_id, plan)}


@router.put("")
async def save_details(project_id: uuid.UUID, request: Request, user_id: uuid.UUID = Depends(get_verified_user_id),
                       session: AsyncSession = Depends(get_session)):
    plan, refused = await _context(session, project_id, user_id)
    if refused:
        return refused
    try:
        body = await request.json()
    except ValueError:
        return _refused(422, "The form could not be read. Please try again.")
    sent = body.get("values") if isinstance(body, dict) else None
    if not isinstance(sent, dict):
        return _refused(422, "The form could not be read. Please try again.")
    fields = _fields(plan)
    assets = {i["id"] for i in await _images(session, project_id)}
    cleaned, problems = validate(fields, sent, assets)
    if problems:
        first = next(iter(problems))
        return _refused(422, problems[first], first, problems=dict(problems))
    row = await session.get(BusinessDetails, project_id)
    kept = dict(row.values) if row else {}                 # fields the site no longer uses are kept, not shown
    for key in (f.key for f in fields if f.key in sent):
        kept.pop(key, None)
    kept.update({k: v for k, v in cleaned.items() if v is not None})
    if row:
        row.values, row.updated_at = kept, func.now()
    else:
        session.add(BusinessDetails(project_id=project_id, values=kept))
    await session.commit()
    done, total = filled(fields, kept)
    return {"ok": True, "required_filled": done, "required_total": total}


@router.post("/images")
async def upload_image(project_id: uuid.UUID, key: str = Query(..., max_length=80), file: UploadFile = File(...),
                       user_id: uuid.UUID = Depends(get_verified_user_id), session: AsyncSession = Depends(get_session)):
    plan, refused = await _context(session, project_id, user_id)
    if refused:
        return refused
    known = {f.key for f in _fields(plan)} | {f"{f.key}.{i.name}" for f in _fields(plan) for i in f.item_fields}
    if key not in known:
        return _refused(422, "This site has no such picture.", key)
    data = await file.read(settings.MAX_IMAGE_UPLOAD_BYTES + 1)
    if len(data) > settings.MAX_IMAGE_UPLOAD_BYTES:
        return _refused(413, f"Please use an image under {settings.MAX_IMAGE_UPLOAD_BYTES // 1_048_576} MB.", key)
    count = await session.scalar(select(func.count()).select_from(SiteAsset).where(
        SiteAsset.project_id == project_id, SiteAsset.key != "data:photo"))
    if count >= MAX_IMAGES:
        return _refused(422, f"A site can keep at most {MAX_IMAGES} pictures. Remove one first.", key)
    try:                                         # cleaned and stored in three widths in Supabase Storage (D-270)
        stored = await images.store(str(project_id), data, with_icons=key == "logo")
    except images.ImageRefused as error:
        return _refused(422, str(error), key)
    except StorageError:
        return _refused(503, STORAGE_DOWN, key)
    asset = SiteAsset(project_id=project_id, key=key, filename=(file.filename or "image")[:200], mime="image/webp",
                      url=stored["url"], path=stored["path"], sha256=hashlib.sha256(data).hexdigest())
    session.add(asset)
    await session.commit()
    return {"ok": True, "id": str(asset.id), "key": key, "mime": "image/webp", "size": len(data), "url": stored["url"]}


async def _asset(session, project_id, user_id, image_id) -> SiteAsset | None:
    if not await _owned(session, project_id, user_id):
        return None
    asset = await session.get(SiteAsset, image_id)
    return asset if asset and asset.project_id == project_id else None


@router.get("/images/{image_id}")
async def get_image(project_id: uuid.UUID, image_id: uuid.UUID, user_id: uuid.UUID = Depends(get_verified_user_id),
                    session: AsyncSession = Depends(get_session)):
    asset = await _asset(session, project_id, user_id, image_id)
    if not asset:
        return _refused(404, "Picture not found.")
    if asset.url:                                # public in Storage: the studio shows the small width
        return RedirectResponse(images.sized(asset.url, 400))
    return Response(asset.bytes, media_type=asset.mime, headers={"Cache-Control": "private, max-age=3600",
                                                                 "X-Content-Type-Options": "nosniff"})


@router.delete("/images/{image_id}")
async def delete_image(project_id: uuid.UUID, image_id: uuid.UUID, user_id: uuid.UUID = Depends(get_verified_user_id),
                       session: AsyncSession = Depends(get_session)):
    asset = await _asset(session, project_id, user_id, image_id)
    if not asset:
        return _refused(404, "Picture not found.")
    path = asset.path
    await session.delete(asset)
    await session.commit()
    try:
        await images.remove(path)
    except StorageError:                         # the row is gone; a stray file costs only space
        pass
    return {"ok": True}



async def site_images(session: AsyncSession, project_id) -> dict[str, bytes]:
    """The owner's images as the site's files (public/uploads/...), at the paths the pages point to (D-260)."""
    from agents.content_merge.injector import upload_paths
    rows = (await session.scalars(select(SiteAsset).where(SiteAsset.project_id == project_id))).all()
    return upload_paths({str(a.id): (a.key, a.mime, a.url or a.bytes) for a in rows})[1]


async def keep_logo(session: AsyncSession, project_id: uuid.UUID, data: bytes, filename: str) -> str | None:
    """The logo the owner gave for the theme colours becomes the site's logo (D-270), unless the project has one:
    stored like any picture, and filled in on the business details form. Returns the picture's id, or None."""
    if await session.scalar(select(SiteAsset.id).where(SiteAsset.project_id == project_id, SiteAsset.key == "logo")):
        return None
    try:
        stored = await images.store(str(project_id), data, with_icons=True)
    except (images.ImageRefused, StorageError):
        return None                              # the colours still work; the owner can upload a logo later
    asset = SiteAsset(project_id=project_id, key="logo", filename=filename[:200], mime="image/webp",
                      url=stored["url"], path=stored["path"], sha256=hashlib.sha256(data).hexdigest())
    session.add(asset)
    await session.flush()
    row = await session.get(BusinessDetails, project_id)
    if row is None:
        session.add(BusinessDetails(project_id=project_id, values={"logo": str(asset.id)}))
    elif not row.values.get("logo"):
        row.values, row.updated_at = {**row.values, "logo": str(asset.id)}, func.now()
    await session.commit()
    return str(asset.id)


async def save_thumbnail(session: AsyncSession, project_id: uuid.UUID, picture: bytes) -> str | None:
    """The projects list's picture of the site (D-270): stored like any picture; the previous one is removed."""
    try:
        stored = await images.store(str(project_id), picture)
    except (images.ImageRefused, StorageError):
        return None
    old = (await session.scalars(select(SiteAsset).where(SiteAsset.project_id == project_id,
                                                         SiteAsset.key == "thumbnail"))).all()
    for row in old:
        await session.delete(row)
    session.add(SiteAsset(project_id=project_id, key="thumbnail", filename="home.png", mime="image/webp",
                          url=stored["url"], path=stored["path"], sha256=hashlib.sha256(picture).hexdigest()))
    await session.commit()
    for row in old:
        try:
            await images.remove(row.path)
        except StorageError:
            pass
    return stored["url"]


async def _share_card(project_id: uuid.UUID, plan: dict, values: dict, rows: list[SiteAsset]) -> str | None:
    """The card a shared link shows, from the owner's logo, name and headline (D-270); None when storage is off."""
    import httpx
    name = values.get("business_name") or (plan.get("sample_content") or {}).get("business_name") or "Our business"
    headline = next((t.get("text") or "" for t in plan.get("texts") or [] if t.get("slot_id") == "home.hero.headline"), "")
    colour = (((plan.get("theme") or {}).get("tokens") or {}).get("light") or {}).get("primary") or "#9a3412"
    logo_row = next((a for a in rows if str(a.id) == values.get("logo")), None)
    logo = None
    try:
        if logo_row and logo_row.bytes:
            logo = logo_row.bytes
        elif logo_row and logo_row.url:
            async with httpx.AsyncClient(timeout=15) as client:
                logo = (await client.get(images.sized(logo_row.url, 400))).content
        card = await asyncio.to_thread(images.share_card, name, headline.replace("{business_name}", name), colour, logo)
        return await images.store_share_card(str(project_id), card)
    except (StorageError, httpx.HTTPError):
        return None


_applying: dict[uuid.UUID, asyncio.Lock] = defaultdict(asyncio.Lock)   # one "Update my site" per project at a time


@router.post("/apply")
async def apply_details(project_id: uuid.UUID, user_id: uuid.UUID = Depends(get_verified_user_id),
                        session: AsyncSession = Depends(get_session)):
    """Put the saved details into the site, by code (D-260): pages compiled again, the preview updated, the
    integration checks and (when the build gate is on) the production build run. Answers with each step's line."""
    if not await _owned(session, project_id, user_id):
        return _refused(404, "Project not found.")
    built = await latest_build(session, project_id)
    if not built:
        return _refused(404, "Build your site first: the form asks for what your site uses.")
    plan, request_id = built
    files = dict((await session.execute(text(
        "SELECT path, content FROM generated_files WHERE request_id = :r AND (written_by = 'model' "
        "OR path = 'forge/build.json')"), {"r": request_id})).all())
    business_type = json.loads(files.pop("forge/build.json", "{}")).get("business_type")
    values = await _values(session, project_id)
    rows = (await session.scalars(select(SiteAsset).where(SiteAsset.project_id == project_id))).all()
    assets = {str(a.id): (a.key, a.mime, a.url or a.bytes) for a in rows}
    if share := await _share_card(project_id, plan, values, rows):
        values = {**values, "share_image": share}
    work = (BuildPlan.model_validate(plan), request_id, business_type, values, assets, files)
    if settings.FORGE_ASYNC_STEPS:            # answers at once; the steps and the result come on .../events (D-404)
        return await _apply_in_background(project_id, work)
    steps: list[str] = []
    async with _applying[project_id]:
        result = await asyncio.to_thread(merge_business_facts_into_artifacts, *work, steps.append,
                                         settings.FORGE_BUILD_GATE)
    return _applied(result, steps)


def _applied(result: dict, steps: list[str]):
    if not result["ok"]:
        return _refused(500, "Your details could not be put into the site. This is a FORGE bug, not yours: the team "
                             "has the error.", steps=steps, **{k: v for k, v in result.items() if k != "ok"})
    return {"ok": True, "steps": steps, **{k: v for k, v in result.items() if k != "ok"}}


APPLY_STEPS = 4      # details into pages, preview, link checks, type check or build


async def _apply_in_background(project_id: uuid.UUID, work: tuple):
    """"Update my site" without the request waiting (contract 6.5). Each step is a progress event of stage "update"
    on GET .../requests/{request_id}/events; the last event is {"type": "result", ...} with what the plain call
    would have answered. 409 when the site's request is busy."""
    from agents.orchestrator.progress import progress_event
    from backend.routes.requests import _background
    from backend.services import progress_log
    from backend.services import requests as service
    request_id = work[1]
    held = service.one_step_at_a_time(request_id)
    try:
        await held.__aenter__()
    except service.RunInProgress:
        return _refused(409, "Your site is still being updated. Please wait for it to finish.")
    loop, steps = asyncio.get_running_loop(), []
    progress_log.fresh(request_id)

    def say(line: str) -> None:              # called from the worker thread
        steps.append(line)
        event = progress_event("update", f"step_{len(steps)}", line, len(steps), max(APPLY_STEPS, len(steps)))
        loop.call_soon_threadsafe(progress_log.add, request_id, event)

    async def go() -> None:
        try:
            async with _applying[project_id]:
                result = await asyncio.to_thread(merge_business_facts_into_artifacts, *work, say,
                                                 settings.FORGE_BUILD_GATE)
            answer = _applied(result, steps)
            body = json.loads(answer.body) if isinstance(answer, JSONResponse) else answer
        except Exception:                    # logged; the studio gets a plain failure as the result
            logger.exception("Update my site failed for %s", request_id)
            body = {"ok": False, "message": "Your details could not be put into the site. This is a FORGE bug, not "
                                            "yours: the team has the error.", "steps": steps}
        try:
            progress_log.add(request_id, {"type": "result", **body})    # before the lock goes: readers see it first
        finally:
            await held.__aexit__(None, None, None)
            progress_log.ended(request_id)

    task = asyncio.create_task(go())
    _background.add(task)
    task.add_done_callback(_background.discard)
    return {"ok": True, "status": "processing", "request_id": request_id, "steps": []}

