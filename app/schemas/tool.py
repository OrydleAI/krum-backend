"""
Tool schemas for request/response validation.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ToolExecuteRequest(BaseModel):
    """
    Request to execute a tool.

    Legacy schema: used by /api/v1/tools/{project_id}/tool/execute, which is
    not used by current deepagents implementation.
    """
    
    tool_name: str = Field(..., description="Name of the tool to execute")
    parameters: Dict[str, Any] = Field(
        default_factory=dict,
        description="Tool parameters"
    )


class ToolResponse(BaseModel):
    """
    Standardized tool response.

    Legacy schema: primarily used by per-tool legacy routes.
    """
    
    success: bool = Field(..., description="Whether the operation succeeded")
    error: Optional[str] = Field(None, description="Error message if failed")
    data: Optional[Any] = Field(None, description="Operation result data")


class ToolInfo(BaseModel):
    """
    Information about a single tool.

    Legacy schema: exposed via /api/v1/tools/ discovery route, which is not
    used by current deepagents implementation.
    """
    
    name: str = Field(..., description="Tool name")
    description: str = Field(..., description="Tool description")
    parameters: Dict[str, Any] = Field(
        default_factory=dict,
        description="Parameter schema"
    )


class ToolListResponse(BaseModel):
    """
    Response containing list of available tools.

    Legacy schema: used by discovery route not used by current deepagents flow.
    """
    
    tools: List[ToolInfo] = Field(..., description="List of available tools")
    count: int = Field(..., description="Number of tools")


# Legacy generic-tool route parameters
class FileReadParams(BaseModel):
    """Parameters for file_read tool."""
    path: str = Field(..., description="File path relative to workspace")


class FileWriteParams(BaseModel):
    """Parameters for file_write tool."""
    path: str = Field(..., description="File path relative to workspace")
    content: str = Field(..., description="Content to write")


class FileDeleteParams(BaseModel):
    """Parameters for file_delete tool."""
    path: str = Field(..., description="File path relative to workspace")
    recursive: bool = Field(False, description="Delete directories recursively")


class FileSearchContentParams(BaseModel):
    """Parameters for file_search_content tool."""
    path: str = Field(..., description="Directory or file path to search")
    pattern: str = Field(..., description="Search pattern to match")


class FileFindParams(BaseModel):
    """Parameters for file_find tool."""
    path: str = Field(..., description="Root directory to search from")
    pattern: str = Field(..., description="Glob pattern (e.g., '*.py')")


class FileReplaceContentParams(BaseModel):
    """Parameters for file_replace_content tool."""
    files: List[str] = Field(..., description="List of file paths to modify")
    pattern: str = Field(..., description="Pattern to search for")
    new_value: str = Field(..., description="Replacement text")


class DirectoryListParams(BaseModel):
    """Parameters for directory_list tool."""
    path: str = Field("", description="Directory path relative to workspace")


class DirectoryCreateParams(BaseModel):
    """Parameters for directory_create tool."""
    path: str = Field(..., description="Directory path to create")
    mode: str = Field("755", description="Permissions in octal format")


class CommandExecuteParams(BaseModel):
    """Parameters for command_execute tool."""
    command: str = Field(..., description="Shell command to execute")
    cwd: Optional[str] = Field(None, description="Working directory")
    env: Optional[Dict[str, str]] = Field(None, description="Environment variables")
    timeout: Optional[int] = Field(None, description="Timeout in seconds")


# Legacy tool parameter mapping for /tool/execute validation
TOOL_PARAMS = {
    "file_read": FileReadParams,
    "file_write": FileWriteParams,
    "file_delete": FileDeleteParams,
    "file_search_content": FileSearchContentParams,
    "file_find": FileFindParams,
    "file_replace_content": FileReplaceContentParams,
    "directory_list": DirectoryListParams,
    "directory_create": DirectoryCreateParams,
    "command_execute": CommandExecuteParams,
}


# Legacy tool descriptions for discovery endpoint documentation
TOOL_DESCRIPTIONS = {
    "file_read": "Read file content from sandbox",
    "file_write": "Write content to file in sandbox",
    "file_delete": "Delete file from sandbox",
    "file_search_content": "Search file contents (grep-like)",
    "file_find": "Find files by glob pattern",
    "file_replace_content": "Search and replace in multiple files",
    "directory_list": "List directory contents",
    "directory_create": "Create directory in sandbox",
    "command_execute": "Execute shell command in sandbox",
}


# =============================================================================
# DeepAgents Integration Schemas (Phase 1)
# =============================================================================

class FileDownloadResponse(BaseModel):
    """Response for batch file download (matches deepagents FileDownloadResponse)."""
    
    path: str = Field(..., description="File path")
    content: Optional[str] = Field(None, description="Base64-encoded file content")
    error: Optional[str] = Field(None, description="Error message if failed")


class FileDownloadRequest(BaseModel):
    """Request for batch file download."""
    
    paths: List[str] = Field(..., description="List of file paths to download")


class FileUploadResponse(BaseModel):
    """Response for batch file upload (matches deepagents FileUploadResponse)."""
    
    path: str = Field(..., description="File path")
    error: Optional[str] = Field(None, description="Error message if failed")


class FileUploadItem(BaseModel):
    """Single file upload item."""
    
    path: str = Field(..., description="File path")
    content: str = Field(..., description="Base64-encoded file content")


class FileUploadRequest(BaseModel):
    """Request for batch file upload."""
    
    files: List[FileUploadItem] = Field(..., description="List of files to upload")


class ExecuteResponse(BaseModel):
    """Response for shell command execution (matches deepagents ExecuteResponse)."""
    
    output: str = Field(..., description="Command output (stdout + stderr)")
    exit_code: int = Field(..., description="Exit code")
    truncated: bool = Field(False, description="Whether output was truncated")


class ExecuteRequest(BaseModel):
    """Request for shell command execution."""
    
    command: str = Field(..., description="Shell command to execute")
    checkpoint_id: Optional[str] = Field(
        None,
        description="Optional HITL checkpoint ID associated with this command.",
    )
    hitl_decision: Optional[str] = Field(
        None,
        description="Optional decision label (approve/edit/reject/escalate/request_changes).",
    )
    hitl_feedback: Optional[str] = Field(
        None,
        description="Optional human feedback captured during HITL decision.",
    )
    action_class: Optional[str] = Field(
        None,
        description="Optional HITL action class (READ/WRITE/EDIT/EXECUTE/NETWORK/DELETE/DELEGATE).",
    )
    risk_level: Optional[str] = Field(
        None,
        description="Optional HITL risk level (low/medium/high/critical).",
    )
    user_id: Optional[int] = Field(
        None,
        description="Optional originating user identifier from trusted internal caller.",
    )


class ArchCanvasFromAgentRequest(BaseModel):
    """Request for agent-driven arch canvas update (Mermaid C4 already converted to WorkflowJSON)."""

    arch_canvas_data: Dict[str, Any] = Field(..., description="WorkflowJSON payload from the agent")
