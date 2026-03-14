"""Pydantic schemas for terminal sessions."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


# ============= REQUEST SCHEMAS =============


class TerminalCreateRequest(BaseModel):
    """Request to create a new terminal session."""

    title: Optional[str] = Field(
        default="Terminal",
        description="Display name for the terminal tab",
        max_length=255,
    )
    shell: Optional[str] = Field(
        default="/bin/bash",
        description="Shell to spawn",
    )
    cols: Optional[int] = Field(default=120, description="Terminal columns", ge=20, le=500)
    rows: Optional[int] = Field(default=24, description="Terminal rows", ge=5, le=200)


class TerminalResizeRequest(BaseModel):
    """Request to resize a terminal."""

    cols: int = Field(..., description="New column count", ge=20, le=500)
    rows: int = Field(..., description="New row count", ge=5, le=200)


class TerminalInputRequest(BaseModel):
    """Request to send input to a terminal (REST fallback)."""

    data: str = Field(..., description="Input data to send to the shell")
    timeout: Optional[int] = Field(
        default=None,
        description="Per-command timeout in seconds (default 30, max 300)",
        ge=1,
        le=300,
    )


class TerminalKillRequest(BaseModel):
    """Request to kill a process in a terminal session."""

    pid: int = Field(..., description="Process ID to terminate")


# ============= RESPONSE SCHEMAS =============


class ResourceLimitsResponse(BaseModel):
    """Sandbox resource limits (informational — enforced by cgroups)."""

    cpu_default: float = 0.5
    cpu_max: float = 2.0
    memory_default_mb: int = 512
    memory_max_mb: int = 2048
    disk_default_gb: int = 1
    disk_max_gb: int = 5
    execution_timeout_default: int = 30
    execution_timeout_max: int = 300
    plan_tier: str = "pro"


class TerminalSessionResponse(BaseModel):
    """Terminal session metadata."""

    session_id: str
    project_id: int
    title: str
    shell: str
    cwd: str
    status: str
    cols: int
    rows: int
    started_at: datetime
    last_activity_at: datetime
    ended_at: Optional[datetime] = None
    exit_code: Optional[int] = None
    resource_limits: Optional[ResourceLimitsResponse] = None

    model_config = {"from_attributes": True}


class TerminalSessionListResponse(BaseModel):
    """List of terminal sessions."""

    sessions: list[TerminalSessionResponse]
    total: int


class TerminalEventResponse(BaseModel):
    """A single terminal event for replay."""

    seq: int
    event_type: str
    stream: str
    data: str
    created_at: datetime

    model_config = {"from_attributes": True}


class TerminalEventsResponse(BaseModel):
    """Paginated terminal events for replay."""

    session_id: str
    events: list[TerminalEventResponse]
    has_more: bool


# ============= WEBSOCKET MESSAGE SCHEMAS =============


class WsClientMessage(BaseModel):
    """Message from client to server over WebSocket.

    type values:
      - input: keyboard / paste data
      - resize: terminal dimensions changed
      - signal: send signal to process (not yet implemented)
      - ping: keep-alive
    """

    type: str = Field(..., description="input | resize | signal | ping")
    data: Optional[str] = Field(default=None, description="Payload for input/signal")
    cols: Optional[int] = Field(default=None, description="For resize")
    rows: Optional[int] = Field(default=None, description="For resize")


class WsServerMessage(BaseModel):
    """Message from server to client over WebSocket.

    type values:
      - output: terminal stdout/stderr chunk
      - status: session status change
      - error: error message
      - pong: keep-alive response
    """

    type: str
    data: Optional[str] = None
    stream: Optional[str] = None  # stdout | stderr | system
    status: Optional[str] = None  # For status messages
    seq: Optional[int] = None  # Event sequence for replay sync
