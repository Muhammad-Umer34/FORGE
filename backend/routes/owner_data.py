# D:\FYP\FORGE-1\backend\routes\owner_data.py
"""
The owner's dashboard (D-250): a signed-in owner sees what visitors sent to their site, moves its status, and keeps
their own lists (services, stylists, opening hours). Only their own projects; everything runs through the site data
service, so the same checks and plain messages apply.
"""
import asyncio
import uuid

import hashlib

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.deps import get_verified_user_id
from backend.db.session import get_session
from backend.core.config import settings
from backend.db.tables import Project, SiteAsset, SiteStorage
from backend.services import site_data
from backend.services.site_data import SiteDataError, Storage

router = APIRouter(prefix="/api/projects/{project_id}/data", tags=["Site data (owner)"])
NO_STORAGE = SiteDataError(404, "This site keeps no data yet. It is set up when the site is built with storage on.")


async def owned_storage(project_id: uuid.UUID, user_id: uuid.UUID = Depends(get_verified_user_id),
                        session: AsyncSession = Depends(get_session)) -> Storage:
    row = await session.scalar(select(SiteStorage).join(Project, Project.id == SiteStorage.project_id)
                               .where(SiteStorage.project_id == project_id, Project.owner_id == user_id))
    if not row:
        raise NO_STORAGE
    return Storage(str(row.project_id), row.schema_name, row.role_name, row.contract)


def _refused(error: SiteDataError) -> JSONResponse:
    return JSONResponse(status_code=error.status, content={"ok": False, "message": error.message, "field": error.field})


async def _run(fn, *args) -> JSONResponse:
    try:
        return JSONResponse(content={"ok": True, **((await asyncio.to_thread(fn, *args)) or {})})
    except SiteDataError as error:
        return _refused(error)


async def _storage_or_refusal(project_id, user_id, session):
    try:
        return await owned_storage(project_id, user_id, session), None
    except SiteDataError as error:
        return None, _refused(error)


@router.get("")
async def lists(project_id: uuid.UUID, user_id: uuid.UUID = Depends(get_verified_user_id),
                session: AsyncSession = Depends(get_session)):
    storage, refused = await _storage_or_refusal(project_id, user_id, session)
    return refused or await _run(lambda s: {"tables": site_data.owner_summary(s)}, storage)


@router.get("/visitor-file")
async def visitor_file(project_id: uuid.UUID, path: str = Query(..., max_length=200), width: int = Query(800),
                       user_id: uuid.UUID = Depends(get_verified_user_id), session: AsyncSession = Depends(get_session)):
    """A signed link, valid for ten minutes, to a photo a visitor sent to this owner's site (D-270)."""
    from backend.services import storage as files
    from backend.services.site_data import VISITOR_FILE
    _, refused = await _storage_or_refusal(project_id, user_id, session)
    if refused:
        return refused
    found = VISITOR_FILE.match(path)
    if not found or found.group(1) != str(project_id) or width not in (400, 800, 1600):
        return _refused(SiteDataError(404, "That photo is not part of this site."))
    store = files.active()
    if store is None:
        return _refused(SiteDataError(503, "Photos cannot be opened right now."))
    try:
        link = await store.signed_url(files.VISITOR_FILES, f"{path.removeprefix('/visitor-files/')}-{width}.webp", 600)
    except files.StorageError:
        return _refused(SiteDataError(503, "Photos cannot be opened right now."))
    return {"ok": True, "url": link}


@router.get("/{table}")
async def rows(project_id: uuid.UUID, table: str, page: int = Query(0, ge=0, le=10_000),
               user_id: uuid.UUID = Depends(get_verified_user_id), session: AsyncSession = Depends(get_session)):
    storage, refused = await _storage_or_refusal(project_id, user_id, session)
    return refused or await _run(site_data.owner_rows, storage, table, page)


@router.patch("/{table}/{row_id}")
async def change(project_id: uuid.UUID, table: str, row_id: str, request: Request,
                 user_id: uuid.UUID = Depends(get_verified_user_id), session: AsyncSession = Depends(get_session)):
    storage, refused = await _storage_or_refusal(project_id, user_id, session)
    return refused or await _run(site_data.owner_update, storage, table, row_id, await request.json())


MAX_DATA_PHOTOS = 200        # photos of the owner's items (H3, D-268), apart from the business details' 20
PHOTO_KEY = "data:photo"     # site_assets.key of a Site data photo; the site may read only these with its key


@router.post("/photo-uploads")             # a hyphen: never a table name, so it cannot hide a table's route
async def upload_photo(project_id: uuid.UUID, file: UploadFile = File(...),
                       user_id: uuid.UUID = Depends(get_verified_user_id), session: AsyncSession = Depends(get_session)):
    """A photo for one of the owner's items. The row keeps "/api/photos/<id>", which the site serves (D-268)."""
    from backend.services import images
    from backend.services.storage import StorageError
    _, refused = await _storage_or_refusal(project_id, user_id, session)
    if refused:
        return refused
    data = await file.read(settings.MAX_IMAGE_UPLOAD_BYTES + 1)
    if len(data) > settings.MAX_IMAGE_UPLOAD_BYTES:
        return _refused(SiteDataError(413, f"Please use a photo under {settings.MAX_IMAGE_UPLOAD_BYTES // 1_048_576} MB."))
    count = await session.scalar(select(func.count()).select_from(SiteAsset).where(
        SiteAsset.project_id == project_id, SiteAsset.key == PHOTO_KEY))
    if count >= MAX_DATA_PHOTOS:
        return _refused(SiteDataError(422, f"A site can keep at most {MAX_DATA_PHOTOS} item photos."))
    try:                                         # cleaned, three widths, Supabase Storage (D-270)
        stored = await images.store(str(project_id), data)
    except images.ImageRefused as error:
        return _refused(SiteDataError(422, str(error)))
    except StorageError:
        return _refused(SiteDataError(503, "Photos cannot be saved right now. Please try again in a minute."))
    asset = SiteAsset(project_id=project_id, key=PHOTO_KEY, filename=(file.filename or "photo")[:200],
                      mime="image/webp", url=stored["url"], path=stored["path"], sha256=hashlib.sha256(data).hexdigest())
    session.add(asset)
    await session.commit()
    # the row keeps the 800 px link: list items are small; the site reads it straight from Storage's CDN
    return {"ok": True, "id": str(asset.id), "url": images.sized(stored["url"], 800)}


@router.post("/clear-samples")
async def clear(project_id: uuid.UUID, user_id: uuid.UUID = Depends(get_verified_user_id),
                session: AsyncSession = Depends(get_session)):
    storage, refused = await _storage_or_refusal(project_id, user_id, session)
    return refused or await _run(site_data.clear_samples, storage)


@router.post("/{table}")
async def add(project_id: uuid.UUID, table: str, request: Request,
              user_id: uuid.UUID = Depends(get_verified_user_id), session: AsyncSession = Depends(get_session)):
    storage, refused = await _storage_or_refusal(project_id, user_id, session)
    return refused or await _run(site_data.owner_add, storage, table, await request.json())


@router.delete("/{table}/{row_id}")
async def remove(project_id: uuid.UUID, table: str, row_id: str,
                 user_id: uuid.UUID = Depends(get_verified_user_id), session: AsyncSession = Depends(get_session)):
    storage, refused = await _storage_or_refusal(project_id, user_id, session)
    return refused or await _run(site_data.owner_delete, storage, table, row_id)
