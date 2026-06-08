"""
Schemas for project-level arch canvas routes.
"""

from datetime import datetime
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


def _default_arch_canvas_data() -> dict[str, Any]:
    return {
        "version": 2,
        "config": {
            "includeContextNeighbors": False,
        },
        "nodeToChildView": {},
        "nodes": {},
        "edges": {},
        "views": {
            "view_default": {
                "id": "view_default",
                "name": "Context View",
                "kind": "context",
                "parentViewId": None,
                "scopeNodeId": None,
                "membership": {},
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


# ============================================================================
# Diagram Agent — Atomic Operations Schemas
# ============================================================================


class OperationType(str, Enum):
    ADD_NODE = "add_node"
    REMOVE_NODE = "remove_node"
    UPDATE_NODE = "update_node"
    ADD_EDGE = "add_edge"
    REMOVE_EDGE = "remove_edge"
    UPDATE_EDGE = "update_edge"
    ADD_GROUP = "add_group"
    REMOVE_GROUP = "remove_group"
    UPDATE_GROUP = "update_group"
    MOVE_TO_GROUP = "move_to_group"
    CREATE_DIAGRAM = "create_diagram"
    REMOVE_DIAGRAM = "remove_diagram"


class DiagramOperation(BaseModel):
    op: OperationType
    params: dict[str, Any]


class SubmitOperationsRequest(BaseModel):
    view_id: str = Field(..., description="Target diagram view slugId")
    operations: list[DiagramOperation] = Field(..., min_length=1, max_length=50)
    base_version: int = Field(..., ge=0, description="Optimistic lock")


class SubmitOperationsResponse(BaseModel):
    success: bool
    new_version: int
    applied: int
    errors: list[str]


class DiagramManifestEntry(BaseModel):
    id: str
    name: str
    kind: str
    linked_to_node: Optional[str] = None
    nodes: list[str]


class ManifestResponse(BaseModel):
    c4_version: int
    diagrams: list[DiagramManifestEntry]


class TopologyNode(BaseModel):
    id: str
    label: str
    type: str
    description: Optional[str] = None
    technologies: Optional[list[str]] = None
    group: Optional[str] = None


class TopologyEdge(BaseModel):
    source: str
    target: str
    label: Optional[str] = None


class DiagramTopology(BaseModel):
    id: str
    name: str
    kind: str
    nodes: list[TopologyNode]
    edges: list[TopologyEdge]


class ReadDiagramRequest(BaseModel):
    view_ids: list[str] = Field(..., min_length=1, max_length=10,
                                description="View slugIds to read")


class ReadDiagramResponse(BaseModel):
    c4_version: int
    diagrams: list[DiagramTopology]
