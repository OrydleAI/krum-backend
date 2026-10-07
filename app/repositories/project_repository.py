"""
Project repository for data access operations.
"""

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.infrastructure.db.models.project import ProjectModel
from app.infrastructure.db.models.project_sandbox import ProjectSandboxModel
from app.infrastructure.db.models.project_thread import ProjectThreadModel


class ProjectRepository:
    """Repository for project data access."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self,
        user_id: int,
        name: str,
        description: Optional[str] = None,
        github_owner: Optional[str] = None,
        github_repo_name: Optional[str] = None,
    ) -> ProjectModel:
        """Create a new project."""
        project = ProjectModel(
            user_id=user_id,
            name=name,
            description=description,
            status="active",
            github_owner=github_owner,
            github_repo_name=github_repo_name,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        self.db.add(project)
        await self.db.flush()
        await self.db.refresh(project)
        return project

    async def get_by_id(
        self, project_id: int, user_id: Optional[int] = None, *, for_update: bool = False
    ) -> Optional[ProjectModel]:
        """
        Get project by ID.
        
        Args:
            project_id: Project ID
            user_id: Optional user ID for ownership check
            for_update: If True, acquire a row-level lock (SELECT FOR UPDATE)
        """
        query = select(ProjectModel).where(ProjectModel.id == project_id)
        
        if user_id is not None:
            query = query.where(ProjectModel.user_id == user_id)
        
        if for_update:
            query = query.with_for_update()
        
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    async def get_by_id_with_relations(
        self, project_id: int, user_id: Optional[int] = None
    ) -> Optional[ProjectModel]:
        """Get project with threads and sandbox loaded."""
        query = (
            select(ProjectModel)
            .where(ProjectModel.id == project_id)
            .options(
                selectinload(ProjectModel.threads),
                selectinload(ProjectModel.sandbox),
            )
        )
        
        if user_id is not None:
            query = query.where(ProjectModel.user_id == user_id)
        
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    async def get_all_by_user(self, user_id: int) -> list[ProjectModel]:
        """Get all active projects for a user, ordered by most recently updated."""
        result = await self.db.execute(
            select(ProjectModel)
            .where(ProjectModel.user_id == user_id)
            .where(ProjectModel.status == "active")
            .options(
                selectinload(ProjectModel.threads),
                selectinload(ProjectModel.sandbox),
            )
            .order_by(ProjectModel.updated_at.desc())
        )
        return list(result.scalars().all())

    async def get_all_by_user_paginated(
        self, user_id: int, limit: int = 8, offset: int = 0, load_relations: bool = False
    ) -> tuple[list[ProjectModel], int]:
        """
        Get paginated active projects for a user, ordered by most recently updated.
        
        Args:
            user_id: User ID to filter by
            limit: Maximum number of projects to return (default: 8)
            offset: Number of projects to skip (default: 0)
            load_relations: If True, eager-load threads and sandbox (default: False for lightweight list)
            
        Returns:
            Tuple of (projects list, total count)
        """
        # Get total count
        count_result = await self.db.execute(
            select(func.count())
            .select_from(ProjectModel)
            .where(ProjectModel.user_id == user_id)
            .where(ProjectModel.status == "active")
        )
        total = count_result.scalar_one()
        
        # Build query with optional relation loading
        query = (
            select(ProjectModel)
            .where(ProjectModel.user_id == user_id)
            .where(ProjectModel.status == "active")
        )
        
        # Only load relations if explicitly requested (e.g., for detail views)
        # List views should use lightweight DTOs without relations
        if load_relations:
            query = query.options(
                selectinload(ProjectModel.threads),
                selectinload(ProjectModel.sandbox),
            )
        
        query = query.order_by(ProjectModel.updated_at.desc()).limit(limit).offset(offset)
        
        result = await self.db.execute(query)
        projects = list(result.scalars().all())
        
        return projects, total

    async def update(
        self, project_id: int, data: dict
    ) -> Optional[ProjectModel]:
        """Update project fields."""
        data["updated_at"] = datetime.now(timezone.utc)
        
        await self.db.execute(
            update(ProjectModel)
            .where(ProjectModel.id == project_id)
            .values(**data)
        )
        
        return await self.get_by_id(project_id)

    async def update_arch_canvas_with_version(
        self,
        project_id: int,
        user_id: int,
        arch_canvas_data: dict[str, Any],
        base_version: int,
    ) -> Optional[ProjectModel]:
        """Update arch canvas only when the current version matches base_version."""
        result = await self.db.execute(
            update(ProjectModel)
            .where(ProjectModel.id == project_id)
            .where(ProjectModel.user_id == user_id)
            .where(ProjectModel.arch_canvas_version == base_version)
            .values(
                arch_canvas_data=arch_canvas_data,
                arch_canvas_version=ProjectModel.arch_canvas_version + 1,
                updated_at=datetime.now(timezone.utc),
            )
            .returning(ProjectModel.id)
        )
        updated_project_id = result.scalar_one_or_none()
        if updated_project_id is None:
            return None

        refreshed_result = await self.db.execute(
            select(ProjectModel)
            .where(ProjectModel.id == updated_project_id)
            .where(ProjectModel.user_id == user_id)
            .execution_options(populate_existing=True)
        )
        return refreshed_result.scalar_one_or_none()

    async def force_update_arch_canvas(
        self,
        project_id: int,
        arch_canvas_data: dict[str, Any],
    ) -> Optional[ProjectModel]:
        """Force-update arch canvas without user_id or version check (agent use only)."""
        result = await self.db.execute(
            update(ProjectModel)
            .where(ProjectModel.id == project_id)
            .values(
                arch_canvas_data=arch_canvas_data,
                arch_canvas_version=ProjectModel.arch_canvas_version + 1,
                updated_at=datetime.now(timezone.utc),
            )
            .returning(ProjectModel.id)
        )
        updated_id = result.scalar_one_or_none()
        if updated_id is None:
            return None
        refreshed = await self.db.execute(
            select(ProjectModel)
            .where(ProjectModel.id == updated_id)
            .execution_options(populate_existing=True)
        )
        return refreshed.scalar_one_or_none()

    async def soft_delete(self, project_id: int) -> bool:
        """Soft delete a project by setting status to 'deleted'."""
        result = await self.db.execute(
            update(ProjectModel)
            .where(ProjectModel.id == project_id)
            .values(status="deleted", updated_at=datetime.now(timezone.utc))
        )
        return result.rowcount > 0

    async def update_latest_thread(
        self, project_id: int, langgraph_thread_id: str
    ) -> None:
        """Update project's latest thread ID."""
        await self.db.execute(
            update(ProjectModel)
            .where(ProjectModel.id == project_id)
            .values(
                latest_thread_id=langgraph_thread_id,
                updated_at=datetime.now(timezone.utc),
            )
        )

    async def increment_thread_count(self, project_id: int) -> None:
        """Increment project's thread count."""
        await self.db.execute(
            update(ProjectModel)
            .where(ProjectModel.id == project_id)
            .values(
                langgraph_thread_count=ProjectModel.langgraph_thread_count + 1,
                updated_at=datetime.now(timezone.utc),
            )
        )
