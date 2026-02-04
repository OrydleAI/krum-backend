"""
Thread request/response schemas.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class ThreadCreate(BaseModel):
    """Schema for creating a thread."""

    langgraph_thread_id: str = Field(..., min_length=1, max_length=255)
    title: Optional[str] = Field(None, max_length=255)

    model_config = {
        "json_schema_extra": {
            "example": {
                "langgraph_thread_id": "thread-abc123",
                "title": "New Conversation",
            }
        }
    }


class ThreadUpdate(BaseModel):
    """Schema for updating a thread."""

    title: Optional[str] = Field(None, max_length=255)
    is_latest: Optional[bool] = None

    model_config = {
        "json_schema_extra": {
            "example": {
                "title": "Updated Thread Title",
            }
        }
    }


class ThreadResponse(BaseModel):
    """Schema for thread response."""

    id: int
    project_id: int
    langgraph_thread_id: str
    title: Optional[str]
    is_latest: bool
    created_at: datetime
    last_message_at: datetime

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": 1,
                "project_id": 1,
                "langgraph_thread_id": "thread-abc123",
                "title": "My Thread",
                "is_latest": True,
                "created_at": "2026-01-26T10:00:00Z",
                "last_message_at": "2026-01-26T11:00:00Z",
            }
        },
    }


class ThreadListResponse(BaseModel):
    """Schema for list of threads."""

    threads: list[ThreadResponse]
    total: int
    limit: int = 8
    offset: int = 0

    model_config = {
        "json_schema_extra": {
            "example": {
                "threads": [],
                "total": 0,
                "limit": 8,
                "offset": 0,
            }
        }
    }


class UpdateLatestThreadRequest(BaseModel):
    """Schema for updating latest thread."""

    langgraph_thread_id: str = Field(..., min_length=1, max_length=255)

    model_config = {
        "json_schema_extra": {
            "example": {
                "langgraph_thread_id": "thread-abc123",
            }
        }
    }
