"""
Thread repository for data access operations.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.models.project_thread import ProjectThreadModel


class ThreadRepository:
    """Repository for thread data access."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self,
        project_id: int,
        langgraph_thread_id: str,
        title: Optional[str] = None,
        is_latest: bool = True,
    ) -> ProjectThreadModel:
        """Create a new thread."""
        thread = ProjectThreadModel(
            project_id=project_id,
            langgraph_thread_id=langgraph_thread_id,
            title=title or "New Conversation",
            is_latest=is_latest,
            created_at=datetime.now(timezone.utc),
            last_message_at=datetime.now(timezone.utc),
        )
        self.db.add(thread)
        await self.db.flush()
        await self.db.refresh(thread)
        return thread

    async def get_by_id(self, thread_id: int) -> Optional[ProjectThreadModel]:
        """Get thread by ID."""
        result = await self.db.execute(
            select(ProjectThreadModel).where(ProjectThreadModel.id == thread_id)
        )
        return result.scalar_one_or_none()

    async def get_by_langgraph_id(
        self, langgraph_thread_id: str
    ) -> Optional[ProjectThreadModel]:
        """Get thread by LangGraph thread ID."""
        result = await self.db.execute(
            select(ProjectThreadModel).where(
                ProjectThreadModel.langgraph_thread_id == langgraph_thread_id
            )
        )
        return result.scalar_one_or_none()

    async def get_by_project(self, project_id: int) -> list[ProjectThreadModel]:
        """Get all threads for a project, ordered by most recent."""
        result = await self.db.execute(
            select(ProjectThreadModel)
            .where(ProjectThreadModel.project_id == project_id)
            .order_by(ProjectThreadModel.last_message_at.desc())
        )
        return list(result.scalars().all())

    async def get_by_project_paginated(
        self, project_id: int, limit: int = 8, offset: int = 0
    ) -> tuple[list[ProjectThreadModel], int]:
        """
        Get paginated threads for a project, ordered by most recent.
        
        Args:
            project_id: Project ID to filter by
            limit: Maximum number of threads to return (default: 8)
            offset: Number of threads to skip (default: 0)
            
        Returns:
            Tuple of (threads list, total count)
        """
        # Get total count
        count_result = await self.db.execute(
            select(func.count())
            .select_from(ProjectThreadModel)
            .where(ProjectThreadModel.project_id == project_id)
        )
        total = count_result.scalar_one()
        
        # Get paginated results
        result = await self.db.execute(
            select(ProjectThreadModel)
            .where(ProjectThreadModel.project_id == project_id)
            .order_by(ProjectThreadModel.last_message_at.desc())
            .limit(limit)
            .offset(offset)
        )
        threads = list(result.scalars().all())
        
        return threads, total

    async def get_latest(self, project_id: int) -> Optional[ProjectThreadModel]:
        """Get the latest thread for a project."""
        result = await self.db.execute(
            select(ProjectThreadModel)
            .where(ProjectThreadModel.project_id == project_id)
            .where(ProjectThreadModel.is_latest == True)
        )
        return result.scalar_one_or_none()

    async def set_all_not_latest(self, project_id: int) -> None:
        """Set all threads in a project to not latest."""
        await self.db.execute(
            update(ProjectThreadModel)
            .where(ProjectThreadModel.project_id == project_id)
            .values(is_latest=False)
        )

    async def set_as_latest(self, thread_id: int, project_id: int) -> None:
        """Set a specific thread as latest for a project."""
        # First, set all threads to not latest
        await self.set_all_not_latest(project_id)
        
        # Then set this thread as latest
        await self.db.execute(
            update(ProjectThreadModel)
            .where(ProjectThreadModel.id == thread_id)
            .values(is_latest=True)
        )

    async def update_last_message_at(
        self, thread_id: int, timestamp: Optional[datetime] = None
    ) -> None:
        """Update thread's last message timestamp."""
        await self.db.execute(
            update(ProjectThreadModel)
            .where(ProjectThreadModel.id == thread_id)
            .values(last_message_at=timestamp or datetime.now(timezone.utc))
        )
