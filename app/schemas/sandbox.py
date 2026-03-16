"""
Sandbox request and response schemas.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


# =============================================================================
# Request Schemas
# =============================================================================


class SandboxCreateRequest(BaseModel):
    """Request to create sandbox for project."""

    resources: Optional[dict] = Field(
        default=None,
        description="Optional resource config with cpu, memory, disk",
        examples=[{"cpu": 2, "memory": 4, "disk": 20}],
    )
    instruction: Optional[str] = Field(
        default=None,
        description="Optional task instruction for the agent (defaults to project name)",
        min_length=1,
    )


class FileWriteRequest(BaseModel):
    """Request to write file content."""

    path: str = Field(..., description="File path relative to workspace")
    content: str = Field(..., description="File content")


class FileDeleteRequest(BaseModel):
    """Request to delete file."""

    path: str = Field(..., description="File path relative to workspace")
    recursive: bool = Field(default=False, description="Delete recursively")


class FolderCreateRequest(BaseModel):
    """Request to create folder."""

    path: str = Field(..., description="Folder path relative to workspace")
    mode: str = Field(default="755", description="Folder permissions")


class CommandExecuteRequest(BaseModel):
    """Request to execute command."""

    command: str = Field(..., description="Command to execute")
    cwd: Optional[str] = Field(default=None, description="Working directory relative to workspace")
    timeout: Optional[int] = Field(default=None, description="Timeout in seconds")


class CodeRunRequest(BaseModel):
    """Request to run code."""

    code: str = Field(..., description="Code to execute")
    timeout: Optional[int] = Field(default=None, description="Timeout in seconds")


# =============================================================================
# Response Schemas
# =============================================================================


class SandboxResponse(BaseModel):
    """Sandbox details response."""

    id: str
    name: Optional[str] = None
    state: str
    cpu: Optional[int] = None
    memory: Optional[int] = None
    disk: Optional[int] = None
    work_dir: Optional[str] = None
    user_home_dir: Optional[str] = None
    labels: Optional[dict] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    auto_stop_interval: Optional[int] = None

    model_config = {"from_attributes": True}


class SandboxStatusResponse(BaseModel):
    """Sandbox status response."""

    project_id: int
    sandbox_id: str
    sandbox_state: str
    resources: Optional[dict] = None
    workspace_path: Optional[str] = None
    last_accessed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class FileInfo(BaseModel):
    """File information."""

    name: str
    is_dir: bool
    size: Optional[int] = None
    mode: Optional[str] = None
    mod_time: Optional[str] = None


class FileListResponse(BaseModel):
    """Response for file listing."""

    path: str
    files: list[FileInfo]
    work_dir: Optional[str] = Field(
        default=None, description="Absolute workspace directory path in sandbox"
    )


class FileContentResponse(BaseModel):
    """Response for file content."""

    path: str
    content: str


class CommandResponse(BaseModel):
    """Response for command execution."""

    exit_code: int
    result: str
    stdout: Optional[str] = None


class PreviewLinkResponse(BaseModel):
    """Response for preview link."""

    url: str
    token: Optional[str] = None


# =============================================================================
# Full File Tree (single-shot find)
# =============================================================================


class FileTreeEntry(BaseModel):
    """A single file or folder entry from the full file tree scan."""

    name: str = Field(..., description="File or folder name")
    path: str = Field(..., description="Absolute path in sandbox")
    type: str = Field(..., description="'file' or 'folder'")
    size: Optional[int] = Field(default=None, description="Size in bytes (files only)")
    modified: Optional[float] = Field(
        default=None, description="Last modified time as Unix epoch float"
    )


class FullFileTreeResponse(BaseModel):
    """Response for a full recursive file tree scan via find."""

    work_dir: str = Field(..., description="Sandbox working directory root")
    entries: list[FileTreeEntry] = Field(..., description="Flat list of all entries")
    file_count: int = Field(..., description="Total number of files")
    folder_count: int = Field(..., description="Total number of folders")


# =============================================================================
# Completion Callback (Internal API)
# =============================================================================


class CompletionCallbackRequest(BaseModel):
    """Request from LangGraph to notify FastAPI of agent completion.
    
    ARCHITECTURAL REQUIREMENT: The agent MUST report which branch it worked on
    via the agent_branch field. This enforces:
    - Agent autonomy: agent decides and communicates its strategy
    - Backend trust: backend doesn't assume or guess branch names
    - Correctness: PR creation uses agent's actual decision, not fallback
    
    This preserves User → Agent → System design:
    - User specifies intent (instruction)
    - Agent decides execution strategy (branch, tasks, commits)
    - Agent reports outcomes (agent_branch, exit_code, output)
    - Backend processes results using agent's reported values (no guessing)
    """

    sandbox_id: str = Field(
        ...,
        min_length=1,
        description="Daytona sandbox ID where agent executed",
    )
    exit_code: int = Field(
        ...,
        description="Agent execution exit code (0=success, non-zero=failure)",
    )
    agent_branch: str = Field(
        ...,
        description="REQUIRED: Git branch where agent pushed work. Must be decided and reported by the agent (e.g., 'krum/agent/sandbox-123', 'feature/auth', or other strategy). Backend does NOT assume or fallback.",
        min_length=1,
    )
    agent_output: Optional[str] = Field(
        default=None,
        description="Agent logs or summary output (optional)",
    )


class CompletionCallbackResponse(BaseModel):
    """Response from FastAPI after handling agent completion."""

    completion_status: str = Field(
        ...,
        examples=["success", "failure", "success_no_pr"],
        description="Final sandbox completion status",
    )
    pr_url: Optional[str] = Field(
        default=None,
        description="GitHub PR URL if created, None if creation skipped or failed",
    )
    message: str = Field(
        ...,
        description="Human-readable status message",
    )
