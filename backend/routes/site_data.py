# D:\FYP\FORGE-1\backend\routes\site_data.py
"""
The site data API (D-247): a few fixed routes that every generated site's server calls with its secret key, whatever
the site keeps. The key says which project; the project's contract says which tables and fields exist. Answers are
{"ok": true, ...} or {"ok": false, "message", "field"} with the HTTP status, so the site can show the message as is.
"""
import asyncio
import hashlib
import logging
import time
from collections import defaultdict, deque
from datetime import timedelta

import uuid

from fastapi import APIRouter, Depends, File, Header, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import settings
from agents.database_generator.routes import allows, recipe_named
from backend.db.session import get_session
from backend.db.tables import SiteAsset, SiteStorage
from agents.database_generator.slots import slot_pick_contract
from backend.services.site_data import (SiteDataError, Storage, availability, free_slots, list_public, run_recipe,
                                        submit, taken)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/site-data", tags=["Site data"])
WINDOW = timedelta(minutes=10)


def _answer(http_status: int, **body) -> JSONResponse:
    return JSONResponse(status_code=http_status, content=body)


def _refused(error: SiteDataError) -> JSONResponse:
    return _answer(error.status, ok=False, message=error.message, field=error.field)


async def _storage(session: AsyncSession, key: str | None) -> Storage | None:
    if not key or len(key) > 200:
        return None
    digest = hashlib.sha256(key.encode()).hexdigest()
    cached = _known.get(digest)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    row = await session.scalar(select(SiteStorage).where(
        or_(SiteStorage.key_hash == digest, SiteStorage.preview_key_hash == digest)))
    storage = Storage(str(row.project_id), row.schema_name, row.role_name, row.contract) if row else None
    if storage:                                          # unknown keys are not cached: a new build's key works at once
        _known[digest] = (time.monotonic() + KEY_CACHE_SECONDS, storage)
    return storage


# Live (journal #34): a new connection to FORGE's database took about 7 s, so a key lookup and a rate-limit count per
# request could pass the site's 10 s timeout. Keys are remembered for a minute; rate limits are counted in memory.
# shortcut: in-memory, so per server process; move to a shared store when FORGE runs on several servers.
KEY_CACHE_SECONDS = 60
_known: dict[str, tuple[float, Storage]] = {}
_hits: dict[str, deque] = defaultdict(deque)


def _limited(storage: Storage, kind: str, limit: int) -> JSONResponse | None:
    now, window = time.monotonic(), WINDOW.total_seconds()
    hits = _hits[f"{kind}:{storage.project_id}"]
    while hits and hits[0] <= now - window:
        hits.popleft()
    if len(hits) >= limit:
        return _answer(429, ok=False, message="Too many requests right now. Please try again in a few minutes.")
    hits.append(now)
    return None


def _not_listed(storage: Storage, kind: str, table: str | None, message: str) -> JSONResponse | None:
    """Deny by default: a call that is not in this site's own route list is refused, with the same plain message the
    site always got for a call it cannot make (a site stored before the list existed is judged by its tables)."""
    return None if allows(storage.contract, kind, table) else _answer(404, ok=False, message=message)


_NO_KEY = SiteDataError(401, "This site is not connected to FORGE.")


@router.post("/visitor-files")                # a hyphen: never a table name, so it cannot hide a table's route
async def upload_visitor_file(file: UploadFile = File(...), x_forge_site_key: str | None = Header(default=None),
                              session: AsyncSession = Depends(get_session)):
    """A photo a visitor attaches to a form (D-270): cleaned like every picture, kept private; the form then sends
    the returned path, and only the owner opens it, through a signed link."""
    from backend.services import images
    from backend.services.storage import VISITOR_FILES, StorageError
    storage = await _storage(session, x_forge_site_key)
    if not storage:
        return _refused(_NO_KEY)
    if refused := _not_listed(storage, "upload", None, "This site does not take photos."):
        return refused
    if busy := _limited(storage, "upload", settings.LIMIT_SITE_UPLOADS_PER_10MIN):
        return busy
    data = await file.read(settings.MAX_IMAGE_UPLOAD_BYTES + 1)
    if len(data) > settings.MAX_IMAGE_UPLOAD_BYTES:
        return _answer(413, ok=False, message="Please use a photo under 2 MB.")
    try:
        stored = await images.store(storage.project_id, data, bucket=VISITOR_FILES)
    except images.ImageRefused as error:
        return _answer(422, ok=False, message=str(error))
    except StorageError:
        logger.exception("Visitor upload for %s failed", storage.project_id)
        return _answer(503, ok=False, message="Photos cannot be sent right now. Please try again in a minute.")
    return _answer(201, ok=True, path=f"/visitor-files/{stored['path']}")


@router.post("/{table}")
async def post_row(table: str, request: Request, x_forge_site_key: str | None = Header(default=None),
                   session: AsyncSession = Depends(get_session)):
    """Save what a visitor sent (a booking, a message, an order with its items)."""
    storage = await _storage(session, x_forge_site_key)
    if not storage:
        return _refused(_NO_KEY)
    if refused := _not_listed(storage, "submit", table, "This site does not take that form."):
        return refused
    if busy := _limited(storage, "write", settings.LIMIT_SITE_WRITES_PER_10MIN):
        return busy
    if (t := storage.table(table)) and t.get("public_status") and (
            busy := _limited(storage, f"write:{table}", settings.LIMIT_SITE_REVIEWS_PER_10MIN)):
        return busy                                  # reviews are public text: their own, smaller allowance
    try:
        payload = await request.json()
    except ValueError:
        return _refused(SiteDataError(422, "The form could not be read. Please try again."))
    try:
        saved = await asyncio.to_thread(submit, storage, table, payload)
    except SiteDataError as error:
        if error.status >= 500:
            logger.error("Site data: %s %s failed: %s", storage.project_id, table, error.__cause__)
        return _refused(error)
    return _answer(201, ok=True, **saved)


@router.post("/call/{name}")                   # "call" is never a table name: tables are checked first for every other route
async def run_call(name: str, request: Request, x_forge_site_key: str | None = Header(default=None),
                   session: AsyncSession = Depends(get_session)):
    """A call the site's own list describes with a recipe (track my order, cancel my booking, ...)."""
    storage = await _storage(session, x_forge_site_key)
    if not storage:
        return _refused(_NO_KEY)
    recipe = recipe_named(storage.contract, name)
    if recipe is None:
        return _answer(404, ok=False, message="This site has no way to do that.")
    if busy := _limited(storage, "recipe", settings.LIMIT_SITE_RECIPES_PER_10MIN):
        return busy
    try:
        payload = await request.json()
    except ValueError:
        return _refused(SiteDataError(422, "Please fill in everything asked for."))
    try:
        found = await asyncio.to_thread(run_recipe, storage, recipe, payload)
    except SiteDataError as error:
        return _refused(error)
    return _answer(200, ok=True, **found)


@router.get("/{table}/availability")
async def get_free_times(table: str, request: Request, x_forge_site_key: str | None = Header(default=None),
                         session: AsyncSession = Depends(get_session)):
    """Free start times on ?date=YYYY-MM-DD for a booking form; the visitor's picks (e.g. ?staff_id=, ?service_id=)
    narrow them."""
    storage = await _storage(session, x_forge_site_key)
    if not storage:
        return _refused(_NO_KEY)
    if refused := _not_listed(storage, "times", table, "This form has no times to choose from."):
        return refused
    if busy := _limited(storage, "read", settings.LIMIT_SITE_READS_PER_10MIN):
        return busy
    picks = {k: v for k, v in request.query_params.items() if k != "date"}
    try:
        if slot_pick_contract(storage.contract["tables"], table):      # a day's free slots of a list, by id
            slots = await asyncio.to_thread(free_slots, storage, table, request.query_params.get("date", ""), picks)
            return _answer(200, ok=True, slots=slots)
        times = await asyncio.to_thread(availability, storage, table, request.query_params.get("date", ""), picks)
    except SiteDataError as error:
        return _refused(error)
    return _answer(200, ok=True, times=times)


@router.get("/{table}/taken")
async def get_taken(table: str, request: Request, x_forge_site_key: str | None = Header(default=None),
                    session: AsyncSession = Depends(get_session)):
    """?field=car and the visitor's other picks (?slot=...): the options of that field already taken (data blocks)."""
    storage = await _storage(session, x_forge_site_key)
    if not storage:
        return _refused(_NO_KEY)
    if refused := _not_listed(storage, "taken", table, "This form has nothing to check."):
        return refused
    if busy := _limited(storage, "read", settings.LIMIT_SITE_READS_PER_10MIN):
        return busy
    picks = {k: v for k, v in request.query_params.items() if k != "field" and len(v) <= 64}
    try:
        ids = await asyncio.to_thread(taken, storage, table, request.query_params.get("field", ""), picks)
    except SiteDataError as error:
        return _refused(error)
    return _answer(200, ok=True, taken=ids)


@router.get("/photos/{photo_id}")
async def get_photo(photo_id: uuid.UUID, x_forge_site_key: str | None = Header(default=None),
                    session: AsyncSession = Depends(get_session)):
    """A photo of one of the owner's items (D-268): only this site's, only Site data photos, never other uploads."""
    from backend.routes.owner_data import PHOTO_KEY
    storage = await _storage(session, x_forge_site_key)
    if not storage:
        return _refused(_NO_KEY)
    if refused := _not_listed(storage, "photo", None, "Photo not found."):
        return refused
    if busy := _limited(storage, "read", settings.LIMIT_SITE_READS_PER_10MIN):
        return busy
    asset = await session.get(SiteAsset, photo_id)
    if not asset or str(asset.project_id) != storage.project_id or asset.key != PHOTO_KEY:
        return _answer(404, ok=False, message="Photo not found.")
    if asset.url:                                        # moved to Storage (D-270): rows from before still work
        from fastapi.responses import RedirectResponse
        from backend.services.images import sized
        return RedirectResponse(sized(asset.url, 800))
    return Response(asset.bytes, media_type=asset.mime, headers={"Cache-Control": "public, max-age=86400",
                                                                 "X-Content-Type-Options": "nosniff"})


@router.get("/{table}")
async def get_rows(table: str, x_forge_site_key: str | None = Header(default=None),
                   session: AsyncSession = Depends(get_session)):
    """A public list the site shows or offers in a form (services, stylists, class times)."""
    storage = await _storage(session, x_forge_site_key)
    if not storage:
        return _refused(_NO_KEY)
    if refused := _not_listed(storage, "list", table, "This site has no such list."):
        return refused
    if busy := _limited(storage, "read", settings.LIMIT_SITE_READS_PER_10MIN):
        return busy
    try:
        return _answer(200, ok=True, rows=await asyncio.to_thread(list_public, storage, table))
    except SiteDataError as error:
        return _refused(error)
