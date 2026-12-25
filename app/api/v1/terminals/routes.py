"""REST and WebSocket routes for interactive terminal sessions."""

import json
import logging
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, DBSessionDep
from app.core.config import get_settings
from app.domain.projects.exceptions import ProjectNotFoundError, SandboxNotFoundError
from app.infrastructure.db.session import get_db_session
from app.schemas.terminal import (
    ResourceLimitsResponse,
    TerminalCreateRequest,
    TerminalEventsResponse,
    TerminalInputRequest,
    TerminalKillRequest,
    TerminalSessionListResponse,
    TerminalSessionResponse,
)
from app.services.terminal_service import (
    TerminalClosedError,
    TerminalLimitError,
    TerminalNotFoundError,
    TerminalRateLimitError,
    TerminalService,
)
from app.services.terminal_security import CommandSecurityError

logger = logging.getLogger(__name__)

router = APIRouter()


def get_terminal_service(db: DBSessionDep) -> TerminalService:
    """Dependency to build TerminalService."""
    return TerminalService(db)


def _build_resource_limits() -> ResourceLimitsResponse:
    """Build resource limits from current settings."""
    settings = get_settings()
    return ResourceLimitsResponse(
        cpu_default=settings.sandbox_cpu_default,
        cpu_max=settings.sandbox_cpu_max,
        memory_default_mb=settings.sandbox_memory_default_mb,
        memory_max_mb=settings.sandbox_memory_max_mb,
        disk_default_gb=settings.sandbox_disk_default_gb,
        disk_max_gb=settings.sandbox_disk_max_gb,
        plan_tier=settings.sandbox_plan_tier,
    )


# =========================================================================
# REST endpoints
# =========================================================================


@router.post(
    "/{project_id}",
    response_model=TerminalSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create terminal session",
)
async def create_terminal(
    project_id: int,
    request: TerminalCreateRequest,
    current_user: CurrentUser,
    service: TerminalService = Depends(get_terminal_service),
):
    """Create a new interactive terminal session for a project."""
    try:
        result = await service.create_session(
            project_id=project_id,
            user_id=current_user.id,
            title=request.title or "Terminal",
            shell=request.shell or "/bin/bash",
            cols=request.cols or 120,
            rows=request.rows or 24,
        )
        result["resource_limits"] = _build_resource_limits()
        return TerminalSessionResponse(**result)
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except SandboxNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except TerminalLimitError as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(e)
        )


@router.get(
    "/{project_id}",
    response_model=TerminalSessionListResponse,
    summary="List terminal sessions",
)
async def list_terminals(
    project_id: int,
    current_user: CurrentUser,
    status_filter: Optional[str] = Query(
        default=None, alias="status", description="Filter by status (active|closed)"
    ),
    service: TerminalService = Depends(get_terminal_service),
):
    """List terminal sessions for a project."""
    try:
        sessions = await service.list_sessions(
            project_id=project_id,
            user_id=current_user.id,
            status=status_filter,
        )
        return TerminalSessionListResponse(
            sessions=[TerminalSessionResponse(**s) for s in sessions],
            total=len(sessions),
        )
    except ProjectNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get(
    "/{project_id}/{session_id}",
    response_model=TerminalSessionResponse,
    summary="Get terminal session",
)
async def get_terminal(
    project_id: int,
    session_id: str,
    current_user: CurrentUser,
    service: TerminalService = Depends(get_terminal_service),
):
    """Get metadata for a terminal session."""
    try:
        result = await service.get_session(
            session_id=session_id, user_id=current_user.id
        )
        return TerminalSessionResponse(**result)
    except TerminalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.delete(
    "/{project_id}/{session_id}",
    response_model=TerminalSessionResponse,
    summary="Close terminal session",
)
async def close_terminal(
    project_id: int,
    session_id: str,
    current_user: CurrentUser,
    service: TerminalService = Depends(get_terminal_service),
):
    """Close an active terminal session."""
    try:
        result = await service.close_session(
            session_id=session_id, user_id=current_user.id
        )
        return TerminalSessionResponse(**result)
    except TerminalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{project_id}/{session_id}/input",
    summary="Send input to terminal (REST fallback)",
)
async def send_input(
    project_id: int,
    session_id: str,
    request: TerminalInputRequest,
    current_user: CurrentUser,
    service: TerminalService = Depends(get_terminal_service),
):
    """Execute a command in the terminal session. Prefer WebSocket for real-time."""
    try:
        result = await service.execute_command(
            session_id=session_id,
            user_id=current_user.id,
            command=request.data,
            timeout=request.timeout,
        )
        return result
    except TerminalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except TerminalClosedError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except TerminalRateLimitError as e:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(e))
    except CommandSecurityError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))


@router.post(
    "/{project_id}/{session_id}/kill",
    summary="Kill a process in the terminal session",
)
async def kill_process(
    project_id: int,
    session_id: str,
    request: TerminalKillRequest,
    current_user: CurrentUser,
    service: TerminalService = Depends(get_terminal_service),
):
    """Send SIGTERM to a process running inside the terminal's sandbox.

    The platform sends SIGKILL after a 3-second grace period if the
    process does not exit.
    """
    try:
        # Use execute_command to run kill in the sandbox
        result = await service.execute_command(
            session_id=session_id,
            user_id=current_user.id,
            command=f"kill -TERM {request.pid} 2>/dev/null; "
                    f"sleep 3; "
                    f"kill -9 {request.pid} 2>/dev/null; "
                    f"echo 'Process {request.pid} terminated'",
        )
        return {
            "pid": request.pid,
            "exit_code": result["exit_code"],
            "output": result["output"],
        }
    except TerminalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except TerminalClosedError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))


@router.get(
    "/{project_id}/{session_id}/events",
    response_model=TerminalEventsResponse,
    summary="Replay terminal events",
)
async def get_events(
    project_id: int,
    session_id: str,
    current_user: CurrentUser,
    after_seq: int = Query(default=0, ge=0, description="Return events after this seq"),
    limit: int = Query(default=1000, ge=1, le=5000, description="Max events to return"),
    service: TerminalService = Depends(get_terminal_service),
):
    """Fetch terminal events for replay / reconnect."""
    try:
        result = await service.get_events(
            session_id=session_id,
            user_id=current_user.id,
            after_seq=after_seq,
            limit=limit,
        )
        return TerminalEventsResponse(**result)
    except TerminalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


# =========================================================================
# WebSocket endpoint
# =========================================================================


@router.websocket("/{project_id}/{session_id}/ws")
async def terminal_ws(
    websocket: WebSocket,
    project_id: int,
    session_id: str,
):
    """Bidirectional WebSocket for interactive terminal I/O.

    Authentication: X-User-ID header or query param ``user_id``.

    Client → Server messages (JSON):
      { "type": "input",  "data": "<command>\\n" }
      { "type": "resize", "cols": 120, "rows": 40 }
      { "type": "ping" }

    Server → Client messages (JSON):
            { "type": "terminal.output", "data": "...", "stream": "stdout", "seq": N }
            { "type": "terminal.exit",   "exitCode": 0, "durationMs": 12, "cwd": "/home/krum" }
      { "type": "status",         "status": "connected" | "closed" }
      { "type": "error",          "data": "..." }
      { "type": "filter.blocked", "data": "..." }
      { "type": "session.error",  "data": "...", "retryable": bool }
      { "type": "pong" }
    """
    # Extract user identity from headers or query
    user_id_raw = (
        websocket.headers.get("x-user-id")
        or websocket.query_params.get("user_id")
    )
    if not user_id_raw:
        await websocket.close(code=4001, reason="Authentication required")
        return
    try:
        user_id = int(user_id_raw)
    except (ValueError, TypeError):
        await websocket.close(code=4001, reason="Invalid user ID")
        return

    await websocket.accept()

    # Build service with a fresh DB session
    from app.infrastructure.db.session import get_session_maker

    async with get_session_maker()() as db:
        service = TerminalService(db)

        # Validate session ownership
        try:
            session_data = await service.get_session(session_id, user_id)
        except TerminalNotFoundError:
            await websocket.send_json(
                {"type": "error", "data": "Terminal session not found"}
            )
            await websocket.close(code=4004)
            return

        if session_data["status"] != "active":
            await websocket.send_json(
                {"type": "status", "status": "closed"}
            )
            await websocket.close(code=4002, reason="Session is closed")
            return

        # Build resource limits for session context
        settings = get_settings()
        resource_limits = {
            "cpu": f"{settings.sandbox_cpu_default} vCPU (max {settings.sandbox_cpu_max})",
            "memory": f"{settings.sandbox_memory_default_mb} MB (max {settings.sandbox_memory_max_mb})",
            "disk": f"{settings.sandbox_disk_default_gb} GB (max {settings.sandbox_disk_max_gb})",
            "timeout": f"{30}s default, {300}s max",
            "rate_limit": f"{settings.terminal_rate_limit_per_minute}/min, {settings.terminal_rate_limit_per_hour}/hr",
            "plan_tier": settings.sandbox_plan_tier,
        }

        # Send ready signal with session info for prompt rendering
        await websocket.send_json(
            {
                "type": "status",
                "status": "connected",
                "data": session_data["cwd"],
                "shell": session_data.get("shell", "/bin/bash"),
                "resource_limits": resource_limits,
            }
        )

        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    msg = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    await websocket.send_json(
                        {"type": "error", "data": "Invalid JSON"}
                    )
                    continue

                msg_type = msg.get("type", "")

                if msg_type == "ping":
                    await websocket.send_json({"type": "pong"})

                elif msg_type == "input":
                    command = msg.get("data", "").rstrip("\n")
                    if not command:
                        continue
                    try:
                        result = await service.execute_command(
                            session_id=session_id,
                            user_id=user_id,
                            command=command,
                        )
                        # Get updated session for current cwd
                        updated = await service.get_session(session_id, user_id)
                        cwd = updated.get("cwd", "~")
                        await websocket.send_json(
                            {
                                "type": "terminal.output",
                                "data": result["output"],
                                "stream": "stdout",
                                "seq": result["seq_end"],
                            }
                        )
                        await websocket.send_json(
                            {
                                "type": "terminal.exit",
                                "exitCode": result["exit_code"],
                                "durationMs": result.get("duration_ms", 0),
                                "cwd": cwd,
                            }
                        )
                    except CommandSecurityError as exc:
                        # filter.blocked — security filter blocked this command
                        try:
                            current = await service.get_session(session_id, user_id)
                            cwd = current.get("cwd", "~")
                        except Exception:
                            cwd = "~"
                        await websocket.send_json(
                            {
                                "type": "filter.blocked",
                                "data": f"Blocked: {exc.reason}.",
                                "cwd": cwd,
                                "security_event": exc.event.to_dict() if exc.event else None,
                            }
                        )
                    except TerminalRateLimitError as exc:
                        try:
                            current = await service.get_session(session_id, user_id)
                            cwd = current.get("cwd", "~")
                        except Exception:
                            cwd = "~"
                        await websocket.send_json(
                            {
                                "type": "error",
                                "data": str(exc),
                                "cwd": cwd,
                            }
                        )
                    except TerminalClosedError:
                        await websocket.send_json(
                            {"type": "status", "status": "closed"}
                        )
                        break
                    except Exception as exc:
                        logger.exception("Terminal exec error: %s", exc)
                        await websocket.send_json(
                            {
                                "type": "session.error",
                                "data": str(exc),
                                "retryable": True,
                            }
                        )

                elif msg_type == "resize":
                    # Informational only — stored for UI reconnect
                    pass

                else:
                    await websocket.send_json(
                        {"type": "error", "data": f"Unknown message type: {msg_type}"}
                    )

        except WebSocketDisconnect:
            logger.info("WebSocket disconnected for terminal %s", session_id)
        except Exception as exc:
            logger.exception("WebSocket error for terminal %s: %s", session_id, exc)
            try:
                await websocket.send_json(
                    {
                        "type": "session.error",
                        "data": "Internal server error",
                        "retryable": False,
                    }
                )
            except Exception:
                pass
