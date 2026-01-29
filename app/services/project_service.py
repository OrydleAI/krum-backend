"""
Project service for business logic.
"""

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.projects.exceptions import ProjectNotFoundError, ProjectAccessDeniedError
from app.infrastructure.db.models.project import ProjectModel
from app.repositories.project_repository import ProjectRepository
from app.repositories.sandbox_repository import SandboxRepository


class ProjectService:
    """Service for project operations."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.project_repo = ProjectRepository(db)
        self.sandbox_repo = SandboxRepository(db)

    async def create_project(
        self,
        user_id: int,
        name: str,
        description: Optional[str] = None,
        create_sandbox: bool = True,
    ) -> ProjectModel:
        """
        Create a new project with optional sandbox.
        
        This performs a transaction to:
        1. Create project in database
        2. Optionally create sandbox record (actual Daytona creation handled separately)
        """
        # Create project
        project = await self.project_repo.create(
            user_id=user_id, name=name, description=description
        )

        # Note: Actual Daytona sandbox creation will be handled by Daytona service
        # For now, just create the project. Sandbox creation will be added in Phase 4.
        
        await self.db.commit()
        
        # Refresh with relationships loaded
        await self.db.refresh(project, attribute_names=['sandbox', 'threads'])
        
        return project

    async def get_user_projects(self, user_id: int) -> list[ProjectModel]:
        """Get all active projects for a user."""
        return await self.project_repo.get_all_by_user(user_id)

    async def get_project(self, project_id: int, user_id: int) -> ProjectModel:
        """Get a single project with ownership verification."""
        project = await self.project_repo.get_by_id_with_relations(
            project_id, user_id
        )
        
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")
        
        return project

    async def delete_project(self, project_id: int, user_id: int) -> bool:
        """Soft delete a project with ownership verification and sandbox deletion."""
        # Verify ownership
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        # Soft delete project immediately (fast response)
        success = await self.project_repo.soft_delete(project_id)
        await self.db.commit()

        # Delete associated sandbox in background (fire-and-forget)
        # This doesn't block the API response
        if project.sandbox_id:
            try:
                from app.services.sandbox_service import SandboxService
                import asyncio
                sandbox_service = SandboxService(self.db)
                # Schedule background deletion without awaiting
                asyncio.create_task(
                    self._delete_sandbox_background(sandbox_service, project_id, user_id)
                )
            except Exception as e:
                print(f"Warning: Failed to schedule sandbox deletion for project {project_id}: {e}")

        return success
    
    async def _delete_sandbox_background(self, sandbox_service, project_id: int, user_id: int) -> None:
        """Background task to delete sandbox without blocking API response."""
        try:
            await sandbox_service.delete_sandbox(project_id, user_id)
        except Exception as e:
            print(f"Background sandbox deletion failed for project {project_id}: {e}")

    async def update_project(
        self, project_id: int, user_id: int, data: dict
    ) -> ProjectModel:
        """Update a project with ownership verification."""
        # Verify ownership
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        # Update
        updated_project = await self.project_repo.update(project_id, data)
        if not updated_project:
            raise ProjectNotFoundError(f"Project {project_id} not found after update")
        
        return updated_project
