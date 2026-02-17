"""
Arch canvas service for project-level architecture persistence.
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.projects.exceptions import ArchVersionConflictError, ProjectNotFoundError
from app.infrastructure.db.models.project import ProjectModel
from app.repositories.project_repository import ProjectRepository
from app.services.arch_normalization import normalize_arch_canvas_data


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
