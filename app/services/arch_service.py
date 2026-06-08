"""
Arch canvas service for project-level architecture persistence.
"""

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.projects.exceptions import ArchVersionConflictError, ProjectNotFoundError
from app.infrastructure.db.models.project import ProjectModel
from app.repositories.project_repository import ProjectRepository
from app.schemas.arch import (
    DiagramManifestEntry,
    DiagramTopology,
    ManifestResponse,
    ReadDiagramResponse,
    SubmitOperationsRequest,
    SubmitOperationsResponse,
    TopologyEdge,
    TopologyNode,
)
from app.services.arch_normalization import normalize_arch_canvas_data
from app.services.arch_operations import OperationApplier, compute_orphaned_views


class ArchService:
    """Service layer for project arch canvas operations."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.project_repo = ProjectRepository(db)

    async def get_arch_canvas(self, project_id: int, user_id: int) -> ProjectModel:
        """Return project arch canvas payload/version for an owned project."""
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")
        project.arch_canvas_data = normalize_arch_canvas_data(project.arch_canvas_data)
        return project

    async def update_arch_canvas(
        self,
        project_id: int,
        user_id: int,
        arch_canvas_data: dict[str, Any],
        base_version: int,
    ) -> ProjectModel:
        """Update project arch canvas with optimistic concurrency protection."""
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        normalized_arch_canvas_data = normalize_arch_canvas_data(arch_canvas_data)

        updated_project = await self.project_repo.update_arch_canvas_with_version(
            project_id=project_id,
            user_id=user_id,
            arch_canvas_data=normalized_arch_canvas_data,
            base_version=base_version,
        )

        if not updated_project:
            current_project = await self.project_repo.get_by_id(project_id, user_id)
            if not current_project:
                raise ProjectNotFoundError(f"Project {project_id} not found")

            raise ArchVersionConflictError(
                project_id=project_id,
                current_version=current_project.arch_canvas_version,
                current_data=normalize_arch_canvas_data(current_project.arch_canvas_data),
                updated_at=current_project.updated_at,
            )

        await self.db.commit()
        updated_project.arch_canvas_data = normalize_arch_canvas_data(updated_project.arch_canvas_data)
        return updated_project

    # ------------------------------------------------------------------
    # Diagram Agent — Atomic Operations
    # ------------------------------------------------------------------

    async def _get_canvas(self, project_id: int) -> tuple[ProjectModel, dict[str, Any]]:
        """Fetch project and return normalized canvas."""
        project = await self.project_repo.get_by_id(project_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")
        canvas = normalize_arch_canvas_data(project.arch_canvas_data)
        return project, canvas

    def _node_slug_lookup(self, canvas: dict[str, Any]) -> dict[str, str]:
        """Build node slugId → internal ID mapping."""
        return {
            n.get("slugId", ""): nid
            for nid, n in canvas.get("nodes", {}).items()
            if n.get("slugId")
        }

    def _view_slug_lookup(self, canvas: dict[str, Any]) -> dict[str, str]:
        """Build view slugId → internal ID mapping."""
        return {
            v.get("slugId", ""): vid
            for vid, v in canvas.get("views", {}).items()
            if v.get("slugId")
        }

    def _compute_visible_nodes_for_view(
        self, canvas: dict[str, Any], view: dict[str, Any]
    ) -> set[str]:
        """Compute the set of internal node IDs visible in a view (from layout keys)."""
        nodes = canvas.get("nodes", {})
        layout = view.get("layout", {})
        return {nid for nid in layout if nid in nodes}

    async def get_manifest(self, project_id: int) -> ManifestResponse:
        """Build manifest of all diagrams for the agent."""
        project, canvas = await self._get_canvas(project_id)
        compute_orphaned_views(canvas)

        node_slug = self._node_slug_lookup(canvas)
        # Reverse: internal_id → slug
        node_id_to_slug = {v: k for k, v in node_slug.items()}

        n2cv = canvas.get("nodeToChildView", {})
        # Reverse: view_internal_id → node_internal_id
        view_to_linked_node: dict[str, str] = {}
        for node_internal, view_internal in n2cv.items():
            view_to_linked_node[view_internal] = node_internal

        diagrams: list[DiagramManifestEntry] = []
        for vid, v in canvas.get("views", {}).items():
            view_slug = v.get("slugId")
            linked_node_internal = view_to_linked_node.get(vid)
            linked_node_slug = (
                node_id_to_slug.get(linked_node_internal)
                if linked_node_internal
                else None
            )
            # Collect visible node slugIds
            visible_ids = self._compute_visible_nodes_for_view(canvas, v)
            node_slugs = [
                node_id_to_slug[nid]
                for nid in visible_ids
                if nid in node_id_to_slug
            ]

            diagrams.append(
                DiagramManifestEntry(
                    id=view_slug,
                    name=v.get("name", ""),
                    kind=v.get("kind", "context"),
                    linked_to_node=linked_node_slug,
                    nodes=sorted(node_slugs),
                )
            )

        return ManifestResponse(
            c4_version=project.arch_canvas_version,
            diagrams=diagrams,
        )

    async def get_diagram_topology(
        self, project_id: int, view_slugs: list[str]
    ) -> ReadDiagramResponse:
        """Return topology for requested diagrams."""
        project, canvas = await self._get_canvas(project_id)

        view_slug_map = self._view_slug_lookup(canvas)
        node_slug_map = self._node_slug_lookup(canvas)
        node_id_to_slug = {v: k for k, v in node_slug_map.items()}

        nodes_dict = canvas.get("nodes", {})
        edges_dict = canvas.get("edges", {})

        diagrams: list[DiagramTopology] = []
        for vs in view_slugs:
            vid = view_slug_map.get(vs)
            if not vid:
                # Return empty topology for unknown view slugs
                diagrams.append(
                    DiagramTopology(id=vs, name="", kind="context", nodes=[], edges=[])
                )
                continue

            view = canvas.get("views", {}).get(vid, {})
            visible_ids = self._compute_visible_nodes_for_view(canvas, view)

            topo_nodes: list[TopologyNode] = []
            for nid in visible_ids:
                node = nodes_dict.get(nid)
                if not node:
                    continue
                slug = node_id_to_slug.get(nid)
                if not slug:
                    continue
                data = node.get("data", {})
                parent_id = node.get("parentId")
                group_slug = node_id_to_slug.get(parent_id) if parent_id else None
                techs = data.get("technologies")
                topo_nodes.append(
                    TopologyNode(
                        id=slug,
                        label=data.get("label", slug),
                        type=data.get("c4Type", "system"),
                        description=data.get("description"),
                        technologies=techs if isinstance(techs, list) else None,
                        group=group_slug,
                    )
                )

            topo_edges: list[TopologyEdge] = []
            for e in edges_dict.values():
                src_id = e.get("source", {}).get("nodeId")
                dst_id = e.get("dest", {}).get("nodeId")
                if src_id in visible_ids and dst_id in visible_ids:
                    src_slug = node_id_to_slug.get(src_id)
                    dst_slug = node_id_to_slug.get(dst_id)
                    if src_slug and dst_slug:
                        topo_edges.append(
                            TopologyEdge(
                                source=src_slug,
                                target=dst_slug,
                                label=e.get("name"),
                            )
                        )

            diagrams.append(
                DiagramTopology(
                    id=vs,
                    name=view.get("name", ""),
                    kind=view.get("kind", "context"),
                    nodes=topo_nodes,
                    edges=topo_edges,
                )
            )

        return ReadDiagramResponse(
            c4_version=project.arch_canvas_version,
            diagrams=diagrams,
        )

    async def apply_operations(
        self, project_id: int, request: SubmitOperationsRequest
    ) -> SubmitOperationsResponse:
        """Apply atomic operations to a project's arch canvas."""
        project, canvas = await self._get_canvas(project_id)

        # Optimistic version check
        if project.arch_canvas_version != request.base_version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "error": "version_conflict",
                    "message": (
                        f"base_version {request.base_version} does not match "
                        f"current version {project.arch_canvas_version}. "
                        "Re-read manifest and retry."
                    ),
                    "current_version": project.arch_canvas_version,
                },
            )

        applier = OperationApplier(canvas)
        applier.apply(request.view_id, request.operations)

        # If nothing was applied and there are errors, don't persist or increment version
        if applier.applied == 0 and applier.errors:
            return SubmitOperationsResponse(
                success=False,
                new_version=project.arch_canvas_version,
                applied=0,
                errors=applier.errors,
            )

        # Recompute orphaned views after applying operations
        compute_orphaned_views(canvas)

        updated = await self.project_repo.force_update_arch_canvas(
            project_id, canvas
        )
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to persist canvas",
            )
        await self.db.commit()

        return SubmitOperationsResponse(
            success=True,
            new_version=updated.arch_canvas_version,
            applied=applier.applied,
            errors=applier.errors,
        )
