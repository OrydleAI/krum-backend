"""
Schemas for project-level arch canvas routes.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


def _default_arch_canvas_data() -> dict[str, Any]:
    return {
        "version": 2,
        "config": {
            "defaultMode": "derived",
            "includeContextNeighbors": False,
        },
        "nodeToChildView": {},
        "nodes": {},
        "edges": {},
        # Legacy compatibility only; canonical sticky notes are view-scoped.
        "stickyNotes": {},
        "views": {
            "view_default": {
                "id": "view_default",
                "name": "Context View",
                "kind": "context",
                "parentViewId": None,
                "scopeNodeId": None,
                "membership": {"mode": "derived"},
                "stickyNotes": {},
                "layout": {},
                "groupState": {},
                "meta": {
                    "canvas": {
                        "zoom": 1,
                        "pan": {"x": 0, "y": 0},
                    }
                },
            }
        },
        "activeViewId": "view_default",
    }


class ArchCanvasUpdateRequest(BaseModel):
    """Request schema for arch canvas update."""

    arch_canvas_data: dict[str, Any] = Field(...)
    base_version: int = Field(..., ge=0)


class ArchCanvasResponse(BaseModel):
    """Response schema for arch canvas read/write."""

    project_id: int
    arch_canvas_data: dict[str, Any] = Field(default_factory=_default_arch_canvas_data)
    arch_canvas_version: int = Field(..., ge=0)
    updated_at: datetime


class ArchVersionConflictResponse(BaseModel):
    """Conflict response schema when base_version is stale."""

    error: Literal["version_conflict"] = "version_conflict"
    message: str
    project_id: int
    current_version: int = Field(..., ge=0)
    current_data: dict[str, Any] = Field(default_factory=_default_arch_canvas_data)
    updated_at: datetime
