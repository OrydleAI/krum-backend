"""
Projects API routes.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.domain.projects.exceptions import (
    ProjectAccessDeniedError,
    ProjectNotFoundError,
    ThreadNotFoundError,
)
from app.infrastructure.db.session import get_db_session
from app.schemas.project import ProjectCreate, ProjectListResponse, ProjectResponse
from app.schemas.thread import (
    ThreadCreate,
    ThreadListResponse,
    ThreadResponse,
    UpdateLatestThreadRequest,
)
from app.services.project_service import ProjectService
from app.services.thread_service import ThreadService

router = APIRouter(prefix="/projects", tags=["projects"])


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


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project",
    description="Soft delete a project (sets status to 'deleted').",
)
async def delete_project(
    project_id: int,
    background_tasks: BackgroundTasks,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session),
) -> None:
    """Delete a project (soft delete)."""
    try:
        project_service = ProjectService(db)
        await project_service.delete_project(project_id, current_user.id, background_tasks)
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
