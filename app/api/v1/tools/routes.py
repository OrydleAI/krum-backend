"""
Tools API routes.

Provides endpoints for AI agents to execute sandbox operations.
The project_id is used to lookup the sandbox_id from cache/DB.

NOTE: These endpoints are for INTERNAL use by LangGraph agents only.
Authentication is not required as LangGraph is a trusted backend service.

Route status for current deepagents implementation:
- Active: POST /{project_id}/execute
- Active (optional middleware path): POST /{project_id}/files/download, POST /{project_id}/files/upload
- Legacy (not used by current deepagents flow): tool discovery, generic tool execute, and per-tool endpoints
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError

from app.api.deps import DBSessionDep
from app.domain.projects.exceptions import (
    ProjectNotFoundError,
    SandboxNotFoundError,
)
from app.infrastructure.db.models.command_audit import CommandAuditModel
from app.schemas.tool import (
    ToolExecuteRequest,
    ToolResponse,
    ToolListResponse,
    ToolInfo,
    TOOL_PARAMS,
    TOOL_DESCRIPTIONS,
    # DeepAgents Phase 1 schemas
    FileDownloadRequest,
    FileDownloadResponse,
    FileUploadRequest,
    FileUploadResponse,
    FileUploadItem,
    ExecuteRequest,
    ExecuteResponse,
    ArchCanvasFromAgentRequest,
)
from app.schemas.sandbox import FileTreeEntry, FullFileTreeResponse
from app.services.tools import SyncToolsService, get_sandbox_cache

logger = logging.getLogger(__name__)

router = APIRouter()

LEGACY_DEEPAGENTS_NOTE = (
    "Not used by current deepagents implementation; kept for backward compatibility."
)


def get_tools_service(db: DBSessionDep) -> SyncToolsService:
    """Dependency to get tools service."""
    return SyncToolsService(db)


async def _audit_tool_execute(
    db: DBSessionDep,
    project_id: int,
    request: ExecuteRequest,
    exit_code: Optional[int],
    duration_ms: Optional[int],
    security_decision: str,
    rule_matched: Optional[str],
) -> None:
    """Best-effort audit log for internal tool execute calls with HITL linkage."""
    try:
        checkpoint = (request.checkpoint_id or "na").replace(" ", "")
        synthetic_session = f"tool:{project_id}:{checkpoint}"[:64]
        parsed_parts = [request.command]
        if request.hitl_decision:
            parsed_parts.append(f"decision={request.hitl_decision}")
        if request.action_class:
            parsed_parts.append(f"action={request.action_class}")
        if request.risk_level:
            parsed_parts.append(f"risk={request.risk_level}")

        audit = CommandAuditModel(
            session_id=synthetic_session,
            user_id=request.user_id or 0,
            raw_command=request.command,
            parsed_command=" | ".join(parsed_parts),
            exit_code=exit_code,
            duration_ms=duration_ms,
            security_decision=security_decision,
            rule_matched=rule_matched,
            timestamp=datetime.now(timezone.utc),
        )
        db.add(audit)
        await db.commit()
    except Exception as exc:
        logger.warning("Tool execute audit logging failed (non-fatal): %s", exc)


def _log_legacy_route(route_name: str, project_id: Optional[int] = None) -> None:
    """Emit a warning when a legacy tools route is used."""
    if project_id is None:
        logger.warning("Legacy tools route called: %s. %s", route_name, LEGACY_DEEPAGENTS_NOTE)
        return

    logger.warning(
        "Legacy tools route called: %s (project_id=%s). %s",
        route_name,
        project_id,
        LEGACY_DEEPAGENTS_NOTE,
    )


# =============================================================================
# Tool Discovery
# =============================================================================


@router.get(
    "/",
    response_model=ToolListResponse,
    summary="[Legacy] List available tools",
    deprecated=True,
)
async def list_tools():
    """
    Get list of available tools and their parameter schemas.

    This endpoint helps AI agents discover what tools are available
    and how to use them.

    NOTE: This route is not used by current deepagents implementation.
    """
    _log_legacy_route("GET /api/v1/tools/")
    tools = []
    for tool_name, description in TOOL_DESCRIPTIONS.items():
        param_class = TOOL_PARAMS.get(tool_name)
        param_schema = param_class.model_json_schema() if param_class else {}

        tools.append(
            ToolInfo(
                name=tool_name,
                description=description,
                parameters=param_schema.get("properties", {}),
            )
        )

    return ToolListResponse(tools=tools, count=len(tools))


# =============================================================================
# Tool Execution
# =============================================================================


@router.post(
    "/{project_id}/tool/execute",
    response_model=ToolResponse,
    summary="[Legacy] Execute a tool by name",
    deprecated=True,
)
async def execute_tool(
    project_id: int,
    request: ToolExecuteRequest,
    service: SyncToolsService = Depends(get_tools_service),
):
    """
    Execute a tool in the sandbox associated with the project.

    The project_id is used to look up the sandbox_id from cache
    (or database on cache miss). The tool is then executed in that sandbox.

    **Available Tools:**
    - `file_read`: Read file content
    - `file_write`: Write content to file
    - `file_delete`: Delete file
    - `file_search_content`: Search file contents (grep-like)
    - `file_find`: Find files by glob pattern
    - `file_replace_content`: Search and replace in files
    - `directory_list`: List directory contents
    - `directory_create`: Create directory
    - `command_execute`: Execute shell command

    NOTE: This route is not used by current deepagents implementation.
    """
    _log_legacy_route("POST /api/v1/tools/{project_id}/tool/execute", project_id)
    tool_name = request.tool_name
    params = request.parameters

    # Validate tool exists
    if tool_name not in TOOL_PARAMS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown tool: {tool_name}. Available tools: {list(TOOL_PARAMS.keys())}",
        )

    # Validate parameters
    param_class = TOOL_PARAMS[tool_name]
    try:
        validated_params = param_class(**params)
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid parameters for {tool_name}: {e.errors()}",
        )

    # Get tool method
    tool_method = getattr(service, tool_name, None)
    if not tool_method:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Tool {tool_name} not implemented",
        )

    # Execute tool
    try:
        logger.info("Executing tool %s for project %s", tool_name, project_id)
        result = await tool_method(project_id=project_id, **validated_params.model_dump())
        return ToolResponse(**result)

    except SandboxNotFoundError as e:
        logger.error("Sandbox not found for project %s: %s", project_id, e)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No sandbox found for project {project_id}. Create one first.",
        )
    except ProjectNotFoundError as e:
        logger.error("Project not found: %s", e)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        logger.exception("Tool execution failed: %s", e)
        return ToolResponse(
            success=False,
            error=f"Tool execution failed: {str(e)}",
            data=None,
        )


# =============================================================================
# Legacy Endpoints (Not Used by Current DeepAgents Flow)
# =============================================================================


@router.post(
    "/{project_id}/file/read",
    response_model=ToolResponse,
    summary="[Legacy] Read file content",
    deprecated=True,
)
async def file_read(
    project_id: int,
    path: str,
    service: SyncToolsService = Depends(get_tools_service),
):
    """Read file content from sandbox (legacy route)."""
    _log_legacy_route("POST /api/v1/tools/{project_id}/file/read", project_id)
    try:
        result = await service.file_read(project_id=project_id, path=path)
        return ToolResponse(**result)
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/file/write",
    response_model=ToolResponse,
    summary="[Legacy] Write file content",
    deprecated=True,
)
async def file_write(
    project_id: int,
    path: str,
    content: str,
    service: SyncToolsService = Depends(get_tools_service),
):
    """Write content to file in sandbox (legacy route)."""
    _log_legacy_route("POST /api/v1/tools/{project_id}/file/write", project_id)
    try:
        result = await service.file_write(project_id=project_id, path=path, content=content)
        return ToolResponse(**result)
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.delete(
    "/{project_id}/file",
    response_model=ToolResponse,
    summary="[Legacy] Delete file",
    deprecated=True,
)
async def file_delete(
    project_id: int,
    path: str,
    recursive: bool = False,
    service: SyncToolsService = Depends(get_tools_service),
):
    """Delete file from sandbox (legacy route)."""
    _log_legacy_route("DELETE /api/v1/tools/{project_id}/file", project_id)
    try:
        result = await service.file_delete(project_id=project_id, path=path, recursive=recursive)
        return ToolResponse(**result)
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/file/search",
    response_model=ToolResponse,
    summary="[Legacy] Search file contents",
    deprecated=True,
)
async def file_search_content(
    project_id: int,
    path: str,
    pattern: str,
    service: SyncToolsService = Depends(get_tools_service),
):
    """Search file contents (grep-like, legacy route)."""
    _log_legacy_route("POST /api/v1/tools/{project_id}/file/search", project_id)
    try:
        result = await service.file_search_content(
            project_id=project_id, path=path, pattern=pattern
        )
        return ToolResponse(**result)
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/file/find",
    response_model=ToolResponse,
    summary="[Legacy] Find files by pattern",
    deprecated=True,
)
async def file_find(
    project_id: int,
    path: str,
    pattern: str,
    service: SyncToolsService = Depends(get_tools_service),
):
    """Find files by glob pattern (legacy route)."""
    _log_legacy_route("POST /api/v1/tools/{project_id}/file/find", project_id)
    try:
        result = await service.file_find(project_id=project_id, path=path, pattern=pattern)
        return ToolResponse(**result)
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get(
    "/{project_id}/directory",
    response_model=ToolResponse,
    summary="[Legacy] List directory contents",
    deprecated=True,
)
async def directory_list(
    project_id: int,
    path: str = "",
    service: SyncToolsService = Depends(get_tools_service),
):
    """List directory contents (legacy route)."""
    _log_legacy_route("GET /api/v1/tools/{project_id}/directory", project_id)
    try:
        result = await service.directory_list(project_id=project_id, path=path)
        return ToolResponse(**result)
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/directory",
    response_model=ToolResponse,
    summary="[Legacy] Create directory",
    deprecated=True,
)
async def directory_create(
    project_id: int,
    path: str,
    mode: str = "755",
    service: SyncToolsService = Depends(get_tools_service),
):
    """Create directory in sandbox (legacy route)."""
    _log_legacy_route("POST /api/v1/tools/{project_id}/directory", project_id)
    try:
        result = await service.directory_create(project_id=project_id, path=path, mode=mode)
        return ToolResponse(**result)
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/command",
    response_model=ToolResponse,
    summary="[Legacy] Execute command",
    deprecated=True,
)
async def command_execute(
    project_id: int,
    command: str,
    cwd: Optional[str] = None,
    timeout: Optional[int] = None,
    service: SyncToolsService = Depends(get_tools_service),
):
    """Execute shell command in sandbox (legacy route)."""
    _log_legacy_route("POST /api/v1/tools/{project_id}/command", project_id)
    try:
        result = await service.command_execute(
            project_id=project_id,
            command=command,
            cwd=cwd,
            timeout=timeout,
        )
        return ToolResponse(**result)
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


# =============================================================================
# DeepAgents Integration Endpoints (Phase 1)
# =============================================================================


@router.post(
    "/{project_id}/files/download",
    response_model=List[FileDownloadResponse],
    summary="Batch download files",
)
async def batch_download_files(
    project_id: int,
    request: FileDownloadRequest,
    service: SyncToolsService = Depends(get_tools_service),
):
    """
    Batch download files from sandbox.

    Returns base64-encoded file content for JSON transport.
    This endpoint is for FUTURE middleware support (SummarizationMiddleware).
    Currently, all file operations go through execute() via BaseSandbox methods.
    """
    try:
        results = await service.download_files(project_id=project_id, paths=request.paths)
        return [FileDownloadResponse(**r) for r in results]
    except Exception as e:
        logger.exception("Batch download failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Batch download failed: {str(e)}",
        )


@router.post(
    "/{project_id}/files/upload",
    response_model=List[FileUploadResponse],
    summary="Batch upload files",
)
async def batch_upload_files(
    project_id: int,
    request: FileUploadRequest,
    service: SyncToolsService = Depends(get_tools_service),
):
    """
    Batch upload files to sandbox.

    Expects base64-encoded file content in JSON request.
    This endpoint is for FUTURE middleware support (SkillsMiddleware, MemoryMiddleware).
    Currently, all file operations go through execute() via BaseSandbox methods.
    """
    try:
        file_items = [{"path": f.path, "content": f.content} for f in request.files]
        results = await service.upload_files(project_id=project_id, files=file_items)
        return [FileUploadResponse(**r) for r in results]
    except Exception as e:
        logger.exception("Batch upload failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Batch upload failed: {str(e)}",
        )


@router.post(
    "/{project_id}/execute",
    response_model=ExecuteResponse,
    summary="Execute shell command",
)
async def execute_command(
    project_id: int,
    request: ExecuteRequest,
    db: DBSessionDep,
    service: SyncToolsService = Depends(get_tools_service),
):
    """
    Execute shell command in sandbox (DeepAgents-compatible).

    This is the PRIMARY endpoint used by KrumDaytonaBackend.execute().
    All file operations from BaseSandbox methods (read, write, edit, ls, grep, glob)
    route through this endpoint.
    """
    started_at = datetime.now(timezone.utc)
    try:
        result = await service.execute(project_id=project_id, command=request.command)
        finished_at = datetime.now(timezone.utc)
        duration_ms = int((finished_at - started_at).total_seconds() * 1000)
        await _audit_tool_execute(
            db=db,
            project_id=project_id,
            request=request,
            exit_code=result.get("exit_code"),
            duration_ms=duration_ms,
            security_decision="ALLOWED",
            rule_matched=(
                f"hitl:{request.hitl_decision}" if request.hitl_decision else None
            ),
        )
        return ExecuteResponse(**result)
    except Exception as e:
        finished_at = datetime.now(timezone.utc)
        duration_ms = int((finished_at - started_at).total_seconds() * 1000)
        await _audit_tool_execute(
            db=db,
            project_id=project_id,
            request=request,
            exit_code=None,
            duration_ms=duration_ms,
            security_decision="BLOCKED",
            rule_matched=(
                f"hitl:{request.hitl_decision}" if request.hitl_decision else "execute_error"
            ),
        )
        logger.exception("Execute failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Execute failed: {str(e)}",
        )


# =============================================================================
# Full File Tree (single-shot find — DeepAgents execute)
# =============================================================================

# Directories to prune from the file tree scan
_PRUNE_DIRS = [
    "node_modules",
    ".git",
    ".next",
    ".venv",
    "venv",
    ".turbo",
    ".cache",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
]
_prune_expr = " -o ".join(f'-name "{d}"' for d in _PRUNE_DIRS)

# fmt: off
_FIND_COMMAND = (
    "find /home/krum "
    f"\\( {_prune_expr} \\) "
    "-prune -printf 'd\\t0\\t0\\t%P\\n' "
    "-o -printf '%y\\t%s\\t%T@\\t%P\\n' "
    "2>/dev/null"
)
# fmt: on


def _parse_find_output(output: str, work_dir: str) -> list[FileTreeEntry]:
    """
    Parse tab-separated `find` output into a flat list of FileTreeEntry.

    Each line format:  type\\tsize\\tmtime\\trelative_path
      type  : 'f' (file) or 'd' (directory)
      size  : bytes (0 for pruned dirs)
      mtime : Unix epoch float (0 for pruned dirs)
      path  : relative to work_dir, no leading slash

    Pruned dirs appear as: d\\t0\\t0\\trelative_path
    """
    entries: list[FileTreeEntry] = []

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        parts = line.split("\t", 3)
        if len(parts) != 4:
            continue

        type_char, size_str, mtime_str, rel_path = parts

        # Skip the root itself (empty or ".")
        if rel_path in ("", "."):
            continue

        if type_char not in ("f", "d"):
            continue

        full_path = f"{work_dir}/{rel_path}"
        name = rel_path.split("/")[-1]
        node_type = "file" if type_char == "f" else "folder"

        size: Optional[int] = None
        try:
            size = int(size_str)
        except ValueError:
            pass

        modified: Optional[float] = None
        try:
            mtime_float = float(mtime_str)
            if mtime_float > 0:
                modified = mtime_float
        except ValueError:
            pass

        entries.append(
            FileTreeEntry(
                name=name,
                path=full_path,
                type=node_type,
                size=size,
                modified=modified,
            )
        )

    return entries


@router.get(
    "/{project_id}/files/tree/full",
    response_model=FullFileTreeResponse,
    summary="Get full recursive file tree via find",
)
async def get_full_file_tree(
    project_id: int,
    service: SyncToolsService = Depends(get_tools_service),
):
    """
    Return a complete recursive file tree for the project sandbox in a single
    round-trip, using `find` executed via SyncToolsService.execute().

    Heavy directories (node_modules, .git, .next, etc.) are included as empty
    folder nodes — identical behaviour to the shallow per-folder API, but in
    one call.

    NOTE: Internal endpoint — no authentication required (LangGraph trusted network).
    """
    work_dir = "/home/krum"

    result = await service.execute(project_id=project_id, command=_FIND_COMMAND)

    output: str = result.get("output", "")
    exit_code: int = result.get("exit_code", 1)

    # If the command failed with no output at all, surface the error
    if exit_code != 0 and not output.strip():
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"find command failed (exit_code={exit_code})",
        )

    entries = _parse_find_output(output, work_dir)
    file_count = sum(1 for e in entries if e.type == "file")
    folder_count = sum(1 for e in entries if e.type == "folder")

    return FullFileTreeResponse(
        work_dir=work_dir,
        entries=entries,
        file_count=file_count,
        folder_count=folder_count,
    )


# =============================================================================
# Cache Management
# =============================================================================


@router.get(
    "/cache/stats",
    summary="Get cache statistics (operational utility, not used by current deepagents flow)",
)
async def get_cache_stats():
    """Get sandbox cache statistics for diagnostics/operations."""
    cache = get_sandbox_cache()
    return cache.get_stats()


@router.post(
    "/cache/invalidate/{project_id}",
    summary="Invalidate cache for project (operational utility, not used by current deepagents flow)",
)
async def invalidate_cache(project_id: int):
    """Invalidate sandbox cache for a specific project."""
    cache = get_sandbox_cache()
    cache.invalidate(project_id)
    return {"message": f"Cache invalidated for project {project_id}"}


# =============================================================================
# Architecture Canvas (Agent-driven)
# =============================================================================

@router.post(
    "/{project_id}/update_arch_canvas",
    summary="Update architecture canvas from agent (with smart merge)",
)
async def update_arch_canvas_from_agent(
    project_id: int,
    request: ArchCanvasFromAgentRequest,
    db: DBSessionDep,
):
    """Merge agent-generated WorkflowJSON into the project's arch canvas."""
    from app.repositories.project_repository import ProjectRepository
    from app.services.arch_normalization import normalize_arch_canvas_data
    from app.services.arch_merge import merge_arch_canvas

    repo = ProjectRepository(db)
    project = await repo.get_by_id(project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    current_canvas = normalize_arch_canvas_data(project.arch_canvas_data)
    incoming_canvas = normalize_arch_canvas_data(request.arch_canvas_data)
    merged = merge_arch_canvas(current_canvas, incoming_canvas)

    # Extract merge metadata before persisting
    merge_meta = merged.pop("_merge_meta", {})

    updated = await repo.force_update_arch_canvas(project_id, merged)
    if not updated:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to update canvas")

    await db.commit()

    # Build stats from merge_meta (nodes_added, nodes_removed, nodes_updated)
    stats = {
        k: v for k, v in merge_meta.items()
        if k not in ("strategy", "similarity")
    }

    return {
        "success": True,
        "new_version": updated.arch_canvas_version,
        "merge_strategy": merge_meta.get("strategy", "unknown"),
        "similarity": merge_meta.get("similarity", 0.0),
        "stats": stats,
    }
