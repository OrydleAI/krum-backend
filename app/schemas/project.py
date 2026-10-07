"""
Project request/response schemas.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, model_validator


class ProjectCreate(BaseModel):
    """Schema for creating a project."""

    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    github_owner: Optional[str] = Field(
        None, 
        min_length=1, 
        max_length=255,
        pattern=r"^[a-zA-Z0-9](?:[a-zA-Z0-9._-]*[a-zA-Z0-9])?$",
        description="GitHub repository owner (alphanumeric with dots, dashes, underscores)"
    )
    github_repo_name: Optional[str] = Field(
        None, 
        min_length=1, 
        max_length=255,
        pattern=r"^[a-zA-Z0-9._-]+$",
        description="GitHub repository name (alphanumeric with dots, dashes, underscores)"
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "name": "My Awesome Project",
                "description": "A project to build something amazing",
                "github_owner": "reactjs",
                "github_repo_name": "react",
            }
        }
    }

    @model_validator(mode="after")
    def validate_github_repo(self) -> "ProjectCreate":
        """Validate that github_owner and github_repo_name are provided together."""
        has_owner = self.github_owner is not None
        has_repo = self.github_repo_name is not None
        if has_owner != has_repo:
            raise ValueError(
                "Both github_owner and github_repo_name must be provided together, or both must be None"
            )
        return self


class ProjectSandboxResponse(BaseModel):
    """Schema for sandbox information in project response."""

    id: int
    sandbox_id: str
    sandbox_state: str
    workspace_path: str
    resources: Optional[dict] = None
    error_message: Optional[str] = None

    model_config = {"from_attributes": True}


class ProjectThreadResponse(BaseModel):
    """Schema for thread information in project response."""

    id: int
    langgraph_thread_id: str
    title: Optional[str]
    is_latest: bool
    created_at: datetime
    last_message_at: datetime

    model_config = {"from_attributes": True}


class ProjectResponse(BaseModel):
    """Schema for project response."""

    id: int
    name: str
    description: Optional[str]
    status: str
    user_id: int
    sandbox_id: Optional[str]
    latest_thread_id: Optional[str]
    langgraph_thread_count: int
    created_at: datetime
    updated_at: datetime
    github_owner: Optional[str] = None
    github_repo_name: Optional[str] = None
    sandbox: Optional[ProjectSandboxResponse] = None
    threads: list[ProjectThreadResponse] = []

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": 1,
                "name": "My Project",
                "description": "A sample project",
                "status": "active",
                "user_id": 1,
                "sandbox_id": "sandbox-123",
                "latest_thread_id": "thread-456",
                "langgraph_thread_count": 3,
                "github_owner": "reactjs",
                "github_repo_name": "react",
                "created_at": "2026-01-26T10:00:00Z",
                "updated_at": "2026-01-26T10:00:00Z",
                "threads": [],
            }
        },
    }


class ProjectListResponse(BaseModel):
    """Schema for list of projects."""

    projects: list[ProjectResponse]
    total: int
    limit: int = 8
    offset: int = 0

    model_config = {
        "json_schema_extra": {
            "example": {
                "projects": [],
                "total": 0,
                "limit": 8,
                "offset": 0,
            }
        }
    }
