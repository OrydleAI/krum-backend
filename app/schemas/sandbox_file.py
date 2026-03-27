"""
Sandbox file metadata request and response schemas.
"""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field


# =============================================================================
# Request Schemas
# =============================================================================


class FileMetadataRequest(BaseModel):
    """Request to register file metadata."""

    path: str = Field(..., description="File path relative to workspace")
    file_type: str = Field(
        default="temporary",
        description="File type: 'temporary' or 'persistent'",
    )


class FilePromoteRequest(BaseModel):
    """Request to promote a file from temporary to persistent."""

    path: str = Field(..., description="File path relative to workspace")


# =============================================================================
# Response Schemas
# =============================================================================


class SandboxFileResponse(BaseModel):
    """Single sandbox file metadata response."""

    id: UUID
    project_id: int
    sandbox_id: int
    path: str
    file_type: str
    created_at: datetime
    promoted_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class FilePromoteResponse(BaseModel):
    """Response after promoting a file."""

    path: str
    file_type: str = "persistent"
    promoted_at: datetime

    model_config = {"from_attributes": True}
