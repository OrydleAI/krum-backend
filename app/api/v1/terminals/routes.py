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
from app.domain.projects.exceptions import ProjectNotFoundError, SandboxNotFoundError
from app.infrastructure.db.session import get_db_session
from app.schemas.terminal import (
    TerminalCreateRequest,
    TerminalEventsResponse,
    TerminalInputRequest,
    TerminalSessionListResponse,
    TerminalSessionResponse,
)
from app.services.terminal_service import (
    TerminalClosedError,
    TerminalLimitError,
    TerminalNotFoundError,
    TerminalService,
)
from app.services.terminal_security import CommandSecurityError

logger = logging.getLogger(__name__)

router = APIRouter()


def get_terminal_service(db: DBSessionDep) -> TerminalService:
    """Dependency to build TerminalService."""
    return TerminalService(db)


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
        )
        return result
    except TerminalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except TerminalClosedError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except CommandSecurityError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))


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
      { "type": "output", "data": "...", "stream": "stdout", "seq": N }
      { "type": "status", "status": "closed" }
      { "type": "error",  "data": "..." }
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

        # Send ready signal with session info for prompt rendering
        await websocket.send_json(
            {
                "type": "status",
                "status": "connected",
                "data": session_data["cwd"],
                "shell": session_data.get("shell", "/bin/bash"),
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
                                "type": "output",
                                "data": result["output"],
                                "stream": "stdout",
                                "exit_code": result["exit_code"],
                                "cwd": cwd,
                                "seq": result["seq_end"],
                            }
                        )
                    except CommandSecurityError as exc:
                        # Get current cwd for prompt even on blocked commands
                        try:
                            current = await service.get_session(session_id, user_id)
                            cwd = current.get("cwd", "~")
                        except Exception:
                            cwd = "~"
                        await websocket.send_json(
                            {
                                "type": "output",
                                "data": f"\033[31m{exc}\033[0m\n",
                                "stream": "stderr",
                                "exit_code": 1,
                                "cwd": cwd,
                                "seq": -1,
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
                            {"type": "error", "data": str(exc)}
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
                    {"type": "error", "data": "Internal server error"}
                )
            except Exception:
                pass
