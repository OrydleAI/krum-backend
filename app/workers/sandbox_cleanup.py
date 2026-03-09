"""
Sandbox cleanup worker.

Periodically finds sandboxes that have been idle longer than their
configured auto-stop interval and stops them via the Daytona API.
Also retries deletion of sandboxes stuck in ``pending_deletion`` state.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.infrastructure.db.models.project_sandbox import ProjectSandboxModel
from app.infrastructure.db.session import get_session_maker
from app.infrastructure.daytona.client import get_async_daytona_client
from app.workers.base import PeriodicWorker

logger = logging.getLogger(__name__)


class SandboxCleanupWorker(PeriodicWorker):
    """Stops idle sandboxes and retries failed deletions."""

    def __init__(
        self,
        interval_seconds: int = 300,
        idle_timeout_minutes: int = 60,
        max_retries: int = 3,
        retry_delay_seconds: int = 30,
    ) -> None:
        super().__init__(
            name="sandbox-cleanup",
            interval_seconds=interval_seconds,
            max_retries=max_retries,
            retry_delay_seconds=retry_delay_seconds,
        )
        self.idle_timeout_minutes = idle_timeout_minutes

    async def execute(self) -> None:
        session_maker = get_session_maker()
        async with session_maker() as session:
            await self._stop_idle_sandboxes(session)
            await self._retry_pending_deletions(session)

    # ------------------------------------------------------------------
    # Idle sandbox cleanup
    # ------------------------------------------------------------------

    async def _stop_idle_sandboxes(self, session) -> None:
        """Find running sandboxes idle beyond threshold and stop them."""
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=self.idle_timeout_minutes)

        result = await session.execute(
            select(ProjectSandboxModel).where(
                ProjectSandboxModel.sandbox_state == "started",
                ProjectSandboxModel.last_accessed_at < cutoff,
            )
        )
        idle_sandboxes = result.scalars().all()

        if not idle_sandboxes:
            return

        logger.info("Found %d idle sandbox(es) to stop", len(idle_sandboxes))
        daytona = await get_async_daytona_client()

        for sb in idle_sandboxes:
            try:
                sandbox = await daytona.get(sb.sandbox_id)
                await daytona.stop(sandbox, timeout=15.0)
                
                sb.sandbox_state = "stopped"
                sb.updated_at = datetime.now(timezone.utc)
                logger.info("Stopped idle sandbox %s (project %d)", sb.sandbox_id, sb.project_id)

                # Close any active terminal sessions tied to this sandbox
                from app.services.terminal_service import TerminalService
                terminal_svc = TerminalService(session)
                await terminal_svc.close_all_for_sandbox(sb.sandbox_id)
            except Exception as exc:
                logger.warning(
                    "Failed to stop sandbox %s: %s", sb.sandbox_id, exc
                )

        await session.commit()

    # ------------------------------------------------------------------
    # Retry pending deletions
    # ------------------------------------------------------------------

    async def _retry_pending_deletions(self, session) -> None:
        """Retry deletion of sandboxes stuck in pending_deletion state."""
        from app.repositories.project_repository import ProjectRepository
        from app.repositories.sandbox_repository import SandboxRepository

        result = await session.execute(
            select(ProjectSandboxModel).where(
                ProjectSandboxModel.sandbox_state == "pending_deletion",
            )
        )
        pending = result.scalars().all()

        if not pending:
            return

        logger.info("Found %d sandbox(es) pending deletion", len(pending))
        daytona = await get_async_daytona_client()
        sandbox_repo = SandboxRepository(session)
        project_repo = ProjectRepository(session)

        for sb in pending:
            try:
                sandbox = await daytona.get(sb.sandbox_id)
                await daytona.delete(sandbox, timeout=15.0)
            except Exception as exc:
                # If Daytona says not found, treat as already deleted
                if "not found" not in str(exc).lower():
                    logger.warning(
                        "Still cannot delete sandbox %s: %s", sb.sandbox_id, exc
                    )
                    continue

            try:
                await project_repo.update(sb.project_id, {"sandbox_id": None})
                await session.flush()
                await sandbox_repo.delete(sb.sandbox_id)
                await session.commit()
                logger.info("Cleaned up pending sandbox %s", sb.sandbox_id)
            except Exception as exc:
                await session.rollback()
                logger.error("DB cleanup failed for sandbox %s: %s", sb.sandbox_id, exc)
