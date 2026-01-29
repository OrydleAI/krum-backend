"""
Tool schemas for request/response validation.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ToolExecuteRequest(BaseModel):
    """Request to execute a tool."""
    
    tool_name: str = Field(..., description="Name of the tool to execute")
    parameters: Dict[str, Any] = Field(
        default_factory=dict,
        description="Tool parameters"
    )


class ToolResponse(BaseModel):
    """Standardized tool response."""
    
    success: bool = Field(..., description="Whether the operation succeeded")
    error: Optional[str] = Field(None, description="Error message if failed")
    data: Optional[Any] = Field(None, description="Operation result data")


class ToolInfo(BaseModel):
    """Information about a single tool."""
    
    name: str = Field(..., description="Tool name")
    description: str = Field(..., description="Tool description")
    parameters: Dict[str, Any] = Field(
        default_factory=dict,
        description="Parameter schema"
    )


class ToolListResponse(BaseModel):
    """Response containing list of available tools."""
    
    tools: List[ToolInfo] = Field(..., description="List of available tools")
    count: int = Field(..., description="Number of tools")


# File operation parameters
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


# Tool parameter mapping for validation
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


# Tool descriptions for documentation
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
