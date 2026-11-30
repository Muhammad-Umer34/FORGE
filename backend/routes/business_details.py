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
import uuid
from collections import defaultdict

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from agents.backend_generator.site_lists import owner_fields
from agents.content_merge import filled, form_view, merge_business_facts_into_artifacts, validate
from agents.state import BuildPlan, ContentField
from backend.core.config import settings
from backend.core.deps import get_verified_user_id
from backend.db.session import get_session
from backend.db.tables import BusinessDetails, Project, SiteAsset

router = APIRouter(prefix="/api/projects/{project_id}/details", tags=["Business details"])
MAX_IMAGES = 20
# PNG, JPEG and WebP, told by their first bytes, never by the file name. No SVG: it can carry scripts.
_SIGNATURES = [(b"\x89PNG\r\n\x1a\n", "image/png", "png"), (b"\xff\xd8\xff", "image/jpeg", "jpg")]


def _refused(status: int, message: str, field: str | None = None, **extra) -> JSONResponse:
    return JSONResponse(status_code=status, content={"ok": False, "message": message, "field": field, **extra})


def image_type(data: bytes) -> tuple[str, str] | None:
    """(mime, extension) of a PNG, JPEG or WebP, else None."""
    for signature, mime, ext in _SIGNATURES:
        if data.startswith(signature):
            return mime, ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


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


@router.get("")
async def get_details(project_id: uuid.UUID, user_id: uuid.UUID = Depends(get_verified_user_id),
                      session: AsyncSession = Depends(get_session)):
    plan, refused = await _context(session, project_id, user_id)
    if refused:
        return refused
    fields, values = _fields(plan), await _values(session, project_id)
    done, total = filled(fields, values)
    return {"ok": True, "groups": form_view(fields, plan.get("sample_content") or {}),
            "values": {f.key: values[f.key] for f in fields if f.key in values},
            "images": await _images(session, project_id), "required_filled": done, "required_total": total}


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
    kind = image_type(data)
    if not kind:
        return _refused(422, "Please upload a PNG, JPEG or WebP image.", key)
    count = await session.scalar(select(func.count()).select_from(SiteAsset).where(SiteAsset.project_id == project_id))
    if count >= MAX_IMAGES:
        return _refused(422, f"A site can keep at most {MAX_IMAGES} pictures. Remove one first.", key)
    asset = SiteAsset(project_id=project_id, key=key, filename=(file.filename or "image")[:200], mime=kind[0],
                      bytes=data, sha256=hashlib.sha256(data).hexdigest())
    session.add(asset)
    await session.commit()
    return {"ok": True, "id": str(asset.id), "key": key, "mime": kind[0], "size": len(data)}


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
    return Response(asset.bytes, media_type=asset.mime, headers={"Cache-Control": "private, max-age=3600",
                                                                 "X-Content-Type-Options": "nosniff"})


@router.delete("/images/{image_id}")
async def delete_image(project_id: uuid.UUID, image_id: uuid.UUID, user_id: uuid.UUID = Depends(get_verified_user_id),
                       session: AsyncSession = Depends(get_session)):
    asset = await _asset(session, project_id, user_id, image_id)
    if not asset:
        return _refused(404, "Picture not found.")
    await session.delete(asset)
    await session.commit()
    return {"ok": True}



async def site_images(session: AsyncSession, project_id) -> dict[str, bytes]:
    """The owner's images as the site's files (public/uploads/...), at the paths the pages point to (D-260)."""
    from agents.content_merge.injector import upload_paths
    rows = (await session.scalars(select(SiteAsset).where(SiteAsset.project_id == project_id))).all()
    return upload_paths({str(a.id): (a.key, a.mime, a.bytes) for a in rows})[1]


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
    assets = {str(a.id): (a.key, a.mime, a.bytes) for a in (await session.scalars(
        select(SiteAsset).where(SiteAsset.project_id == project_id))).all()}
    steps: list[str] = []
    async with _applying[project_id]:
        result = await asyncio.to_thread(merge_business_facts_into_artifacts, BuildPlan.model_validate(plan),
                                         request_id, business_type, values, assets, files, steps.append,
                                         settings.FORGE_BUILD_GATE)
    if not result["ok"]:
        return _refused(500, "Your details could not be put into the site. This is a FORGE bug, not yours: the team "
                             "has the error.", steps=steps, **{k: v for k, v in result.items() if k != "ok"})
    return {"ok": True, "steps": steps, **{k: v for k, v in result.items() if k != "ok"}}

