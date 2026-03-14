"""
Projects API routes.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.domain.projects.exceptions import (
    ArchVersionConflictError,
    ProjectAccessDeniedError,
    ProjectNotFoundError,
    ThreadNotFoundError,
)
from app.infrastructure.db.models.project import ProjectModel
from app.infrastructure.db.session import get_db_session
from app.schemas.arch import (
    ArchCanvasResponse,
    ArchCanvasUpdateRequest,
    ArchVersionConflictResponse,
)
from app.schemas.project import ProjectCreate, ProjectListResponse, ProjectResponse
from app.schemas.thread import (
    ThreadCreate,
    ThreadListResponse,
    ThreadResponse,
    UpdateLatestThreadRequest,
)
from app.services.arch_service import ArchService
from app.services.arch_normalization import normalize_arch_canvas_data
from app.services.project_service import ProjectService
from app.services.thread_service import ThreadService

router = APIRouter(prefix="/projects", tags=["projects"])


def _arch_etag(project_id: int, version: int) -> str:
    """Build weak ETag for arch canvas responses."""
    return f'W/"arch-{project_id}-{version}"'


def _build_arch_response(project: ProjectModel) -> ArchCanvasResponse:
    """Map project model fields to arch canvas response schema."""
    return ArchCanvasResponse(
        project_id=project.id,
        arch_canvas_data=normalize_arch_canvas_data(project.arch_canvas_data),
        arch_canvas_version=project.arch_canvas_version,
        updated_at=project.updated_at,
    )


@router.post(
    "",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new project",
    description="Creates a new project for the authenticated user. Sandbox creation is handled separately.",
)
async def create_project(
    project_data: ProjectCreate,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
) -> ProjectResponse:
    """Create a new project."""
    try:
        project_service = ProjectService(db)
        project = await project_service.create_project(
            user_id=current_user.id,
            name=project_data.name,
            description=project_data.description,
        )
        return ProjectResponse.model_validate(project)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create project: {str(e)}",
        )


@router.get(
    "",
    response_model=ProjectListResponse,
    summary="List user's projects",
    description="Get all active projects for the authenticated user.",
)
async def list_projects(
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
    limit: int = Query(default=8, ge=1, le=100, description="Number of projects to return"),
    offset: int = Query(default=0, ge=0, description="Number of projects to skip"),
) -> ProjectListResponse:
    """List all projects for the current user with pagination."""
    project_service = ProjectService(db)
    projects, total = await project_service.get_user_projects_paginated(
        current_user.id, limit=limit, offset=offset, load_relations=True
    )
    
    return ProjectListResponse(
        projects=[ProjectResponse.model_validate(p) for p in projects],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{project_id}",
    response_model=ProjectResponse,
    summary="Get a single project",
    description="Get detailed information about a specific project.",
)
async def get_project(
    project_id: int,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
) -> ProjectResponse:
    """Get a single project by ID."""
    try:
        project_service = ProjectService(db)
        project = await project_service.get_project(project_id, current_user.id)
        return ProjectResponse.model_validate(project)
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ProjectAccessDeniedError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))


@router.get(
    "/{project_id}/arch",
    response_model=ArchCanvasResponse,
    summary="Get project arch canvas",
    description="Get project-level arch canvas payload and optimistic concurrency version.",
)
async def get_project_arch(
    project_id: int,
    response: Response,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
) -> ArchCanvasResponse:
    """Get arch canvas payload/version for a project."""
    try:
        arch_service = ArchService(db)
        project = await arch_service.get_arch_canvas(project_id, current_user.id)
        response.headers["ETag"] = _arch_etag(project.id, project.arch_canvas_version)
        return _build_arch_response(project)
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.put(
    "/{project_id}/arch",
    response_model=ArchCanvasResponse,
    responses={
        status.HTTP_409_CONFLICT: {
            "model": ArchVersionConflictResponse,
            "description": "Version conflict. Request base_version is stale.",
        }
    },
    summary="Update project arch canvas",
    description="Update project-level arch canvas using optimistic version precondition.",
)
async def update_project_arch(
    project_id: int,
    request_data: ArchCanvasUpdateRequest,
    response: Response,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
) -> ArchCanvasResponse | JSONResponse:
    """Update arch canvas with base_version precondition."""
    try:
        arch_service = ArchService(db)
        project = await arch_service.update_arch_canvas(
            project_id=project_id,
            user_id=current_user.id,
            arch_canvas_data=request_data.arch_canvas_data,
            base_version=request_data.base_version,
        )
        response.headers["ETag"] = _arch_etag(project.id, project.arch_canvas_version)
        return _build_arch_response(project)
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ArchVersionConflictError as e:
        conflict_response = ArchVersionConflictResponse(
            message=(
                "Arch canvas update rejected because base_version is stale. "
                "Reload latest state and retry once."
            ),
            project_id=e.project_id,
            current_version=e.current_version,
            current_data=normalize_arch_canvas_data(e.current_data),
            updated_at=e.updated_at,
        )
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=conflict_response.model_dump(mode="json"),
        )


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project",
    description="Soft delete a project and queue sandbox for deletion (requires explicit approval).",
)
async def delete_project(
    project_id: int,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
) -> None:
    """Delete a project (soft delete). Sandbox requires separate approval hit."""
    try:
        project_service = ProjectService(db)
        await project_service.delete_project(project_id, current_user.id)
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

@router.post(
    "/{project_id}/sandbox/approve-deletion",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Explicitly approve and execute sandbox deletion for a soft-deleted project.",
)
async def approve_sandbox_deletion(
    project_id: int,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
) -> None:
    try:
        project_service = ProjectService(db)
        success = await project_service.approve_sandbox_deletion(project_id, current_user.id)
        if not success:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sandbox not found.")
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get(
    "/{project_id}/threads",
    response_model=ThreadListResponse,
    summary="Get project threads",
    description="Get all threads for a specific project.",
)
async def get_project_threads(
    project_id: int,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
    limit: int = Query(default=8, ge=1, le=100, description="Number of threads to return"),
    offset: int = Query(default=0, ge=0, description="Number of threads to skip"),
) -> ThreadListResponse:
    """Get all threads for a project with pagination."""
    try:
        thread_service = ThreadService(db)
        threads, total = await thread_service.get_project_threads_paginated(
            project_id, current_user.id, limit=limit, offset=offset
        )
        
        return ThreadListResponse(
            threads=[ThreadResponse.model_validate(t) for t in threads],
            total=total,
            limit=limit,
            offset=offset,
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/threads",
    response_model=ThreadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a thread in project",
    description="Create a new thread and set it as the latest for the project.",
)
async def create_thread(
    project_id: int,
    thread_data: ThreadCreate,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
) -> ThreadResponse:
    """Create a new thread in a project."""
    try:
        thread_service = ThreadService(db)
        thread = await thread_service.create_thread(
            project_id=project_id,
            user_id=current_user.id,
            langgraph_thread_id=thread_data.langgraph_thread_id,
            title=thread_data.title,
        )
        return ThreadResponse.model_validate(thread)
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create thread: {str(e)}",
        )


@router.put(
    "/{project_id}/threads/latest",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Update latest thread",
    description="Set a specific thread as the latest for the project.",
)
async def update_latest_thread(
    project_id: int,
    request_data: UpdateLatestThreadRequest,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
) -> None:
    """Update which thread is the latest for a project."""
    try:
        thread_service = ThreadService(db)
        await thread_service.update_latest_thread(
            project_id=project_id,
            user_id=current_user.id,
            langgraph_thread_id=request_data.langgraph_thread_id,
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ThreadNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.patch(
    "/{project_id}/threads/{langgraph_thread_id}/activity",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Touch thread activity",
    description="Update a thread's last_message_at timestamp to now.",
)
async def touch_thread_activity(
    project_id: int,
    langgraph_thread_id: str,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
) -> None:
    """Touch a thread's last_message_at so it sorts to the top."""
    try:
        thread_service = ThreadService(db)
        await thread_service.touch_thread_activity(
            project_id=project_id,
            user_id=current_user.id,
            langgraph_thread_id=langgraph_thread_id,
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ThreadNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
