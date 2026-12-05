# D:\FYP\FORGE-1\backend\routes\projects.py
"""
Projects API (D-174): list, create (at most 3 per user) and delete for good. All work happens in
backend/services/projects.py; this file only maps its results to HTTP answers. Deleting a project
also deletes its website requests and their paused runs (D-180).
"""
import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import settings
from backend.core.deps import get_current_user_id, get_verified_user_id
from backend.db.session import get_session
from backend.models.projects import CreateProject, ProjectOut
from backend.services import call_records
from backend.services import projects as service
from backend.services import requests as request_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/projects", tags=["Projects"])


def _problem(code: int, kind: str, message: str, headers: dict | None = None) -> HTTPException:
    return HTTPException(code, detail={"code": kind, "message": message}, headers=headers)


@router.get("", response_model=list[ProjectOut])
async def list_projects(user_id: uuid.UUID = Depends(get_current_user_id),
                        session: AsyncSession = Depends(get_session)):
    return await service.list_projects(session, user_id)


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(body: CreateProject, user_id: uuid.UUID = Depends(get_verified_user_id),
                         session: AsyncSession = Depends(get_session)):
    try:
        return await service.create_project(session, user_id, body.name, body.description)
    except service.ProjectLimitReached:
        raise _problem(status.HTTP_409_CONFLICT, "project_limit_reached",
                       f"You can have up to {service.MAX_PROJECTS_PER_USER} projects. Delete one to create another.")
    except service.ProjectNameTaken:
        raise _problem(status.HTTP_409_CONFLICT, "project_name_taken", "You already have a project with this name.")
    except service.UserNotFound:
        raise _problem(status.HTTP_404_NOT_FOUND, "user_not_found", "Your account was not found. Please sign in again.")
    except service.ProjectBusy:
        raise _problem(status.HTTP_503_SERVICE_UNAVAILABLE, "busy",
                       "Another change to your projects is still running. Please try again.", {"Retry-After": "1"})


@router.get("/{project_id}/costs")
async def project_costs(project_id: uuid.UUID, user_id: uuid.UUID = Depends(get_current_user_id),
                        session: AsyncSession = Depends(get_session)):
    """What the project's model calls cost: the total, and each run with its status, tokens and models (D-273).
    Cancelled and failed runs are included; their calls were billed too."""
    costs = await call_records.project_costs(session, user_id, project_id)
    if costs is None:
        raise _problem(status.HTTP_404_NOT_FOUND, "project_not_found", "Project not found.")
    return costs


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: uuid.UUID, http: Request, user_id: uuid.UUID = Depends(get_current_user_id),
                         session: AsyncSession = Depends(get_session)):
    request_ids = await service.delete_project(session, user_id, project_id)
    if request_ids is None:
        raise _problem(status.HTTP_404_NOT_FOUND, "project_not_found", "Project not found.")
    await request_service.delete_runs(http.app.state.forge_graph.checkpointer, request_ids)
    if settings.FORGE_DATABASE:                          # the site's own storage goes with it (D-243)
        try:
            from agents.database_generator import provision
            await asyncio.to_thread(provision.drop, settings.SUPABASE_DB_URL, str(project_id))
        except Exception:                                # the project is gone either way; the schema can be dropped later
            logger.exception("Could not drop the storage of project %s", project_id)
    from backend.services import storage                 # its pictures, visitors' files and downloads (D-270)
    if store := storage.active():
        for bucket in (storage.IMAGES, storage.VISITOR_FILES, storage.DOWNLOADS):
            try:
                await store.delete_prefix(bucket, str(project_id))
            except storage.StorageError:
                logger.exception("Could not remove the %s files of project %s", bucket, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{project_id}/download")
async def download_site(project_id: uuid.UUID, user_id: uuid.UUID = Depends(get_current_user_id),
                        session: AsyncSession = Depends(get_session)):
    """"Download my website" (D-270): the latest built site as a zip in private storage, opened through a link that
    works for one hour."""
    from sqlalchemy import select as _select

    from agents import build_worker
    from agents.file_store import active_store
    from backend.db.tables import Project
    from backend.routes.business_details import latest_build
    from backend.services import storage
    if not await session.scalar(_select(Project.id).where(Project.id == project_id, Project.owner_id == user_id)):
        raise _problem(status.HTTP_404_NOT_FOUND, "project_not_found", "Project not found.")
    built = await latest_build(session, project_id)
    if not built:
        raise _problem(status.HTTP_404_NOT_FOUND, "not_built", "Build your site first, then download it.")
    store = storage.active()
    if store is None:
        raise _problem(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_off", "Downloads are not available right now.")
    request_id = built[1]
    files = {p: c for p, c in (await asyncio.to_thread(active_store().read, request_id)).items()
             if not p.startswith("forge/")}               # FORGE's own notes stay with FORGE
    archive = await asyncio.to_thread(build_worker.site_zip, files)
    path = f"{project_id}/website-{request_id}.zip"
    try:
        await store.put(storage.DOWNLOADS, path, archive, "application/zip")
        link = await store.signed_url(storage.DOWNLOADS, path, 3600)
    except storage.StorageError:
        logger.exception("Download of project %s failed", project_id)
        raise _problem(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_failed", "The download could not be made. Please try again.")
    return {"url": link, "size": len(archive)}

