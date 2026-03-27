"""
Sandbox API routes.

Provides endpoints for sandbox lifecycle management, file operations,
and command execution.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, DBSessionDep
from app.infrastructure.db.session import get_db_session
from app.infrastructure.db.models.user import UserModel
from app.domain.projects.exceptions import (
    ProjectNotFoundError,
    SandboxNotFoundError,
)
from app.schemas.sandbox import (
    SandboxCreateRequest,
    SandboxResponse,
    SandboxStatusResponse,
    FileWriteRequest,
    FileDeleteRequest,
    FolderCreateRequest,
    FileListResponse,
    FileContentResponse,
    FileInfo,
    CommandExecuteRequest,
    CodeRunRequest,
    CommandResponse,
    PreviewLinkResponse,
)
from app.schemas.sandbox_file import (
    FileMetadataRequest,
    FilePromoteRequest,
    FilePromoteResponse,
    SandboxFileResponse,
)
from app.services.sandbox_service import SandboxService
from app.services.file_metadata_service import FileMetadataService

router = APIRouter()


def get_sandbox_service(db: DBSessionDep) -> SandboxService:
    """Dependency to get sandbox service."""
    return SandboxService(db)


# =============================================================================
# Lookup by Sandbox ID (for BFF backward compatibility)
# =============================================================================

@router.get(
    "/by-sandbox-id/{sandbox_id}",
    response_model=SandboxStatusResponse,
    summary="Lookup sandbox by Daytona sandbox ID",
)
async def get_sandbox_by_sandbox_id(
    sandbox_id: str,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
):
    """
    Look up sandbox by Daytona sandbox ID.
    
    This endpoint allows the BFF to maintain backward compatibility
    with frontend routes that use sandbox_id instead of project_id.
    """
    try:
        sandbox = await service.get_sandbox_by_sandbox_id(
            sandbox_id=sandbox_id,
            user_id=current_user.id,
        )
        return SandboxStatusResponse(
            project_id=sandbox.project_id,
            sandbox_id=sandbox.sandbox_id,
            sandbox_state=sandbox.sandbox_state,
            resources=sandbox.resources,
            workspace_path=sandbox.workspace_path,
            last_accessed_at=sandbox.last_accessed_at,
            created_at=sandbox.created_at,
            updated_at=sandbox.updated_at,
        )
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


# =============================================================================
# Sandbox Lifecycle
# =============================================================================

@router.post(
    "/{project_id}",
    response_model=SandboxStatusResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create sandbox for project",
)
async def create_sandbox(
    project_id: int,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
    request: Optional[SandboxCreateRequest] = None,
):
    """
    Create a new sandbox for a project.
    
    Creates a Daytona sandbox and stores metadata in database.
    """
    try:
        request = request or SandboxCreateRequest()
        sandbox = await service.create_sandbox_for_project(
            project_id=project_id,
            user_id=current_user.id,
            resources=request.resources,
        )
        return SandboxStatusResponse(
            project_id=sandbox.project_id,
            sandbox_id=sandbox.sandbox_id,
            sandbox_state=sandbox.sandbox_state,
            resources=sandbox.resources,
            workspace_path=sandbox.workspace_path,
            last_accessed_at=sandbox.last_accessed_at,
            created_at=sandbox.created_at,
            updated_at=sandbox.updated_at,
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create sandbox: {str(e)}",
        )


@router.get(
    "/{project_id}",
    response_model=SandboxStatusResponse,
    summary="Get sandbox status",
)
async def get_sandbox_status(
    project_id: int,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
):
    """Get sandbox status for a project."""
    try:
        sandbox = await service.get_sandbox(
            project_id=project_id,
            user_id=current_user.id,
        )
        return SandboxStatusResponse(
            project_id=sandbox.project_id,
            sandbox_id=sandbox.sandbox_id,
            sandbox_state=sandbox.sandbox_state,
            resources=sandbox.resources,
            workspace_path=sandbox.workspace_path,
            last_accessed_at=sandbox.last_accessed_at,
            created_at=sandbox.created_at,
            updated_at=sandbox.updated_at,
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get(
    "/{project_id}/info",
    response_model=SandboxResponse,
    summary="Get detailed sandbox info",
)
async def get_sandbox_info(
    project_id: int,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
):
    """Get detailed sandbox information from Daytona API."""
    try:
        info = await service.get_sandbox_info(
            project_id=project_id,
            user_id=current_user.id,
        )
        return SandboxResponse(**info)
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/start",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Start sandbox",
)
async def start_sandbox(
    project_id: int,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
):
    """Start a stopped sandbox."""
    try:
        await service.start_sandbox(
            project_id=project_id,
            user_id=current_user.id,
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/stop",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Stop sandbox",
)
async def stop_sandbox(
    project_id: int,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
):
    """Stop a running sandbox."""
    try:
        await service.stop_sandbox(
            project_id=project_id,
            user_id=current_user.id,
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete sandbox",
)
async def delete_sandbox(
    project_id: int,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
):
    """Delete sandbox for a project."""
    try:
        await service.delete_sandbox(
            project_id=project_id,
            user_id=current_user.id,
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


# =============================================================================
# File System Operations
# =============================================================================

@router.get(
    "/{project_id}/files",
    response_model=FileListResponse,
    summary="List files",
)
async def list_files(
    project_id: int,
    current_user: CurrentUser,
    path: str = Query(default="", description="Directory path"),
    service: SandboxService = Depends(get_sandbox_service),
):
    """List files in sandbox directory."""
    try:
        result = await service.list_files(
            project_id=project_id,
            user_id=current_user.id,
            path=path,
        )
        return FileListResponse(
            path=result["path"],
            work_dir=result["work_dir"],
            files=[FileInfo(**f) for f in result["files"]],
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get(
    "/{project_id}/files/read",
    response_model=FileContentResponse,
    summary="Read file",
)
async def read_file(
    project_id: int,
    current_user: CurrentUser,
    path: str = Query(..., description="File path"),
    service: SandboxService = Depends(get_sandbox_service),
):
    """Read file content from sandbox."""
    try:
        content = await service.read_file(
            project_id=project_id,
            user_id=current_user.id,
            path=path,
        )
        return FileContentResponse(path=path, content=content)
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/files/write",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Write file",
)
async def write_file(
    project_id: int,
    request: FileWriteRequest,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
):
    """Write content to file in sandbox."""
    try:
        await service.write_file(
            project_id=project_id,
            user_id=current_user.id,
            path=request.path,
            content=request.content,
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.delete(
    "/{project_id}/files",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete file",
)
async def delete_file(
    project_id: int,
    current_user: CurrentUser,
    path: str = Query(..., description="File path"),
    recursive: bool = Query(default=False, description="Delete recursively"),
    service: SandboxService = Depends(get_sandbox_service),
):
    """Delete file from sandbox."""
    try:
        await service.delete_file(
            project_id=project_id,
            user_id=current_user.id,
            path=path,
            recursive=recursive,
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/files/folder",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Create folder",
)
async def create_folder(
    project_id: int,
    request: FolderCreateRequest,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
):
    """Create folder in sandbox."""
    try:
        await service.create_folder(
            project_id=project_id,
            user_id=current_user.id,
            path=request.path,
            mode=request.mode,
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


# =============================================================================
# Process Execution
# =============================================================================

@router.post(
    "/{project_id}/execute",
    response_model=CommandResponse,
    summary="Execute command",
)
async def execute_command(
    project_id: int,
    request: CommandExecuteRequest,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
):
    """Execute command in sandbox."""
    try:
        result = await service.execute_command(
            project_id=project_id,
            user_id=current_user.id,
            command=request.command,
            cwd=request.cwd,
            timeout=request.timeout,
        )
        return CommandResponse(**result)
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/run-code",
    response_model=CommandResponse,
    summary="Run code",
)
async def run_code(
    project_id: int,
    request: CodeRunRequest,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
):
    """Execute code in sandbox."""
    try:
        result = await service.run_code(
            project_id=project_id,
            user_id=current_user.id,
            code=request.code,
            timeout=request.timeout,
        )
        return CommandResponse(**result)
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


# =============================================================================
# Preview
# =============================================================================

@router.get(
    "/{project_id}/preview/{port}",
    response_model=PreviewLinkResponse,
    summary="Get preview link",
)
async def get_preview_link(
    project_id: int,
    port: int,
    current_user: CurrentUser,
    service: SandboxService = Depends(get_sandbox_service),
):
    """Get preview link for sandbox port."""
    try:
        result = await service.get_preview_link(
            project_id=project_id,
            user_id=current_user.id,
            port=port,
        )
        return PreviewLinkResponse(**result)
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


# =============================================================================
# File Metadata
# =============================================================================


def get_file_metadata_service(db: DBSessionDep) -> FileMetadataService:
    """Dependency to get file metadata service."""
    return FileMetadataService(db)


@router.post(
    "/{project_id}/files/metadata",
    response_model=SandboxFileResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register or update file metadata",
)
async def upsert_file_metadata(
    project_id: int,
    body: FileMetadataRequest,
    current_user: CurrentUser,
    sandbox_service: SandboxService = Depends(get_sandbox_service),
    file_service: FileMetadataService = Depends(get_file_metadata_service),
):
    """Register a file as temporary or persistent."""
    try:
        sandbox_record = await sandbox_service.get_sandbox(
            project_id=project_id, user_id=current_user.id
        )
        record = await file_service.mark_file(
            project_id=project_id,
            sandbox_id=sandbox_record.id,
            path=body.path,
            file_type=body.file_type,
        )
        return record
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.patch(
    "/{project_id}/files/promote",
    response_model=FilePromoteResponse,
    summary="Promote file to persistent",
)
async def promote_file(
    project_id: int,
    body: FilePromoteRequest,
    current_user: CurrentUser,
    sandbox_service: SandboxService = Depends(get_sandbox_service),
    file_service: FileMetadataService = Depends(get_file_metadata_service),
):
    """Promote a file from temporary to persistent."""
    try:
        sandbox_record = await sandbox_service.get_sandbox(
            project_id=project_id, user_id=current_user.id
        )
        record = await file_service.promote_to_persistent(
            sandbox_id=sandbox_record.id, path=body.path
        )
        return record
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
