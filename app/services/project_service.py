"""
Project service for business logic.
"""

from typing import Optional

from fastapi import BackgroundTasks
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
        github_owner: Optional[str] = None,
        github_repo_name: Optional[str] = None,
        create_sandbox: bool = True,
    ) -> ProjectModel:
        """
        Create a new project with optional GitHub repository.
        
        Args:
            user_id: User ID
            name: Project name
            description: Project description
            github_owner: GitHub repository owner (must be paired with github_repo_name)
            github_repo_name: GitHub repository name (must be paired with github_owner)
            create_sandbox: Whether to create sandbox (handled separately)
        
        Raises:
            ValueError: If only one of github_owner/github_repo_name is provided
        """
        # Validate repo parameters
        if (github_owner is None) != (github_repo_name is None):
            raise ValueError(
                "Both github_owner and github_repo_name must be provided together, or both must be None"
            )
        
        # Create project
        project = await self.project_repo.create(
            user_id=user_id,
            name=name,
            description=description,
            github_owner=github_owner,
            github_repo_name=github_repo_name,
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

    async def get_user_projects_paginated(
        self, user_id: int, limit: int = 8, offset: int = 0, load_relations: bool = False
    ) -> tuple[list[ProjectModel], int]:
        """
        Get paginated active projects for a user.
        
        Args:
            user_id: User ID to filter by
            limit: Maximum number of projects to return (default: 8)
            offset: Number of projects to skip (default: 0)
            load_relations: If True, eager-load threads and sandbox (default: False)
            
        Returns:
            Tuple of (projects list, total count)
        """
        return await self.project_repo.get_all_by_user_paginated(
            user_id, limit, offset, load_relations
        )

    async def get_project(self, project_id: int, user_id: int) -> ProjectModel:
        """Get a single project with ownership verification."""
        project = await self.project_repo.get_by_id_with_relations(
            project_id, user_id
        )
        
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")
        
        return project

    async def delete_project(
        self, project_id: int, user_id: int, background_tasks: BackgroundTasks
    ) -> bool:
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
            # Schedule background deletion with its own DB session
            background_tasks.add_task(
                self._delete_sandbox_background, project_id, user_id
            )

        return success
    
    async def _delete_sandbox_background(self, project_id: int, user_id: int) -> None:
        """
        Background task to delete sandbox without blocking API response.
        
        IMPORTANT: This runs in a background task, so it creates its own DB session
        to avoid using the request-scoped session which will be closed.
        """
        from app.infrastructure.db.session import get_session_maker
        from app.services.sandbox_service import SandboxService
        
        session_maker = get_session_maker()
        async with session_maker() as session:
            try:
                sandbox_service = SandboxService(session)
                await sandbox_service.delete_sandbox(project_id, user_id)
                await session.commit()
            except Exception as e:
                await session.rollback()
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
        
        await self.db.commit()
        return updated_project
