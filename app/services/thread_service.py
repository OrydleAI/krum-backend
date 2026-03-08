"""
Thread service for business logic.
"""

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.projects.exceptions import ProjectNotFoundError, ThreadNotFoundError
from app.infrastructure.db.models.project_thread import ProjectThreadModel
from app.repositories.project_repository import ProjectRepository
from app.repositories.thread_repository import ThreadRepository


class ThreadService:
    """Service for thread operations."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.thread_repo = ThreadRepository(db)
        self.project_repo = ProjectRepository(db)

    async def create_thread(
        self,
        project_id: int,
        user_id: int,
        langgraph_thread_id: str,
        title: Optional[str] = None,
    ) -> ProjectThreadModel:
        """
        Create a new thread in a project.
        
        Uses SELECT FOR UPDATE on the project row to serialize concurrent
        thread creation, ensuring only one thread has is_latest=True.
        
        Steps (atomic within a single transaction):
        1. Lock the project row (SELECT FOR UPDATE)
        2. Set all existing threads to not latest
        3. Create new thread as latest
        4. Update project's latest_thread_id and increment count
        5. Commit
        """
        # Lock the project row to prevent concurrent thread creation races.
        # SELECT FOR UPDATE serializes any other transaction that tries to
        # create a thread or change the latest thread for the same project.
        project = await self.project_repo.get_by_id(project_id, user_id, for_update=True)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        # Set all existing threads to not latest
        await self.thread_repo.set_all_not_latest(project_id)

        # Create new thread as latest
        thread = await self.thread_repo.create(
            project_id=project_id,
            langgraph_thread_id=langgraph_thread_id,
            title=title,
            is_latest=True,
        )

        # Update project's latest thread and increment count
        await self.project_repo.update_latest_thread(project_id, langgraph_thread_id)
        await self.project_repo.increment_thread_count(project_id)

        await self.db.commit()
        return thread

    async def get_project_threads(
        self, project_id: int, user_id: int
    ) -> list[ProjectThreadModel]:
        """Get all threads for a project."""
        # Verify project exists and user owns it
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        return await self.thread_repo.get_by_project(project_id)

    async def get_project_threads_paginated(
        self, project_id: int, user_id: int, limit: int = 8, offset: int = 0
    ) -> tuple[list[ProjectThreadModel], int]:
        """
        Get paginated threads for a project.
        
        Args:
            project_id: Project ID to filter by
            user_id: User ID for ownership verification
            limit: Maximum number of threads to return (default: 8)
            offset: Number of threads to skip (default: 0)
            
        Returns:
            Tuple of (threads list, total count)
        """
        # Verify project exists and user owns it
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        return await self.thread_repo.get_by_project_paginated(project_id, limit, offset)

    async def update_latest_thread(
        self, project_id: int, user_id: int, langgraph_thread_id: str
    ) -> None:
        """Update which thread is the latest for a project.
        
        Uses SELECT FOR UPDATE on the project row to prevent concurrent
        updates from leaving multiple threads as is_latest=True.
        """
        # Lock the project row to serialize latest-thread updates
        project = await self.project_repo.get_by_id(project_id, user_id, for_update=True)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        # Get thread by LangGraph ID
        thread = await self.thread_repo.get_by_langgraph_id(langgraph_thread_id)
        if not thread or thread.project_id != project_id:
            raise ThreadNotFoundError(f"Thread {langgraph_thread_id} not found")

        # Set this thread as latest
        await self.thread_repo.set_as_latest(thread.id, project_id)
        
        # Update project's latest thread ID
        await self.project_repo.update_latest_thread(project_id, langgraph_thread_id)

        await self.db.commit()

    async def touch_thread_activity(
        self, project_id: int, user_id: int, langgraph_thread_id: str
    ) -> None:
        """Update a thread's last_message_at to now."""
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        thread = await self.thread_repo.get_by_langgraph_id(langgraph_thread_id)
        if not thread or thread.project_id != project_id:
            raise ThreadNotFoundError(f"Thread {langgraph_thread_id} not found")

        await self.thread_repo.update_last_message_at(thread.id)
        await self.db.commit()
