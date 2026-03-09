"""
Project deletion worker.

Processes projects that were soft-deleted but still have associated
sandbox resources.  Runs periodically and tears down Daytona sandboxes
for deleted projects, then cleans up the sandbox DB records.
"""

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.infrastructure.db.models.project import ProjectModel
from app.infrastructure.db.models.project_sandbox import ProjectSandboxModel
from app.infrastructure.db.session import get_session_maker
from app.infrastructure.daytona.client import get_async_daytona_client
from app.repositories.project_repository import ProjectRepository
from app.repositories.sandbox_repository import SandboxRepository
from app.workers.base import PeriodicWorker

logger = logging.getLogger(__name__)


class ProjectDeletionWorker(PeriodicWorker):
    """Tears down sandboxes for soft-deleted projects."""

    def __init__(
        self,
        interval_seconds: int = 60,
        max_retries: int = 3,
        retry_delay_seconds: int = 30,
    ) -> None:
        super().__init__(
            name="project-deletion",
            interval_seconds=interval_seconds,
            max_retries=max_retries,
            retry_delay_seconds=retry_delay_seconds,
        )

    async def execute(self) -> None:
        session_maker = get_session_maker()
        async with session_maker() as session:
            await self._process_deleted_projects(session)

    async def _process_deleted_projects(self, session) -> None:
        """Find soft-deleted projects with remaining sandboxes and clean them up."""
        result = await session.execute(
            select(ProjectModel).where(
                ProjectModel.status == "deleted",
                ProjectModel.sandbox_id.isnot(None),
            )
        )
        projects = result.scalars().all()

        if not projects:
            return

        logger.info("Found %d deleted project(s) with orphan sandboxes", len(projects))
        daytona = await get_async_daytona_client()
        project_repo = ProjectRepository(session)
        sandbox_repo = SandboxRepository(session)

        for project in projects:
            sandbox_record = await sandbox_repo.get_by_project_id(project.id)
            if not sandbox_record:
                # No sandbox record — just clear the FK
                await project_repo.update(project.id, {"sandbox_id": None})
                await session.commit()
                continue

            # Try to delete from Daytona
            try:
                sandbox = await daytona.get(sandbox_record.sandbox_id)
                await daytona.delete(sandbox, timeout=15.0)
            except Exception as exc:
                if "not found" not in str(exc).lower():
                    logger.warning(
                        "Cannot delete Daytona sandbox %s for project %d: %s",
                        sandbox_record.sandbox_id,
                        project.id,
                        exc,
                    )
                    continue

            # Clean up DB records
            try:
                await project_repo.update(project.id, {"sandbox_id": None})
                await session.flush()
                await sandbox_repo.delete(sandbox_record.sandbox_id)
                await session.commit()
                logger.info(
                    "Cleaned up sandbox for deleted project %d", project.id
                )
            except Exception as exc:
                await session.rollback()
                logger.error(
                    "DB cleanup failed for project %d sandbox: %s",
                    project.id,
                    exc,
                )
