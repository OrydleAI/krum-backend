"""
Sandbox cleanup worker.

Periodically finds sandboxes that have been idle longer than their
configured auto-stop interval and stops them via the Daytona API.
Also retries deletion of sandboxes stuck in ``pending_deletion`` state.
"""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, func

from app.infrastructure.db.models.project_sandbox import ProjectSandboxModel
from app.infrastructure.db.models.terminal_session import TerminalSessionModel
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
        now = datetime.now(timezone.utc)

        # 1. Fetch running sandboxes
        result = await session.execute(
            select(ProjectSandboxModel).where(
                ProjectSandboxModel.sandbox_state == "started",
            )
        )
        sandboxes = result.scalars().all()

        if not sandboxes:
            return

        # 2. Fetch max terminal activity per sandbox in one pass
        sandbox_ids = [sb.sandbox_id for sb in sandboxes]
        term_result = await session.execute(
            select(
                TerminalSessionModel.sandbox_id,
                func.max(TerminalSessionModel.last_activity_at).label("max_activity_at"),
            )
            .where(TerminalSessionModel.sandbox_id.in_(sandbox_ids))
            .group_by(TerminalSessionModel.sandbox_id)
        )
        terminal_activities = {
            row[0]: self._ensure_utc(row[1]) or datetime.min.replace(tzinfo=timezone.utc)
            for row in term_result.all()
        }

        daytona = await get_async_daytona_client()
        stopped = 0
        skipped_active = 0
        errored = 0

        for sb in sandboxes:
            db_last_accessed = self._ensure_utc(sb.last_accessed_at) or self._ensure_utc(sb.updated_at)
            if db_last_accessed is None:
                db_last_accessed = datetime.min.replace(tzinfo=timezone.utc)

            # Max of sandbox.last_accessed_at and terminal's max_activity_at
            max_term = terminal_activities.get(sb.sandbox_id, datetime.min.replace(tzinfo=timezone.utc))
            last_accessed = max(db_last_accessed, max_term)

            auto_stop_minutes = (
                sb.auto_stop_minutes
                if sb.auto_stop_minutes and sb.auto_stop_minutes > 0
                else self.idle_timeout_minutes
            )
            cutoff = now - timedelta(minutes=auto_stop_minutes)

            if last_accessed > cutoff:
                continue

            if await self._has_active_terminal_session(session, sb.sandbox_id):
                skipped_active += 1
                logger.debug(
                    "Skipping idle stop for sandbox %s due to active terminal session",
                    sb.sandbox_id,
                )
                continue

            try:
                sandbox = await daytona.get(sb.sandbox_id)
                await daytona.stop(sandbox, timeout=15.0)

                sb.sandbox_state = "stopped"
                sb.updated_at = datetime.now(timezone.utc)
                stopped += 1
                logger.info("Stopped idle sandbox %s (project %d)", sb.sandbox_id, sb.project_id)

                # Close any active terminal sessions tied to this sandbox
                from app.services.terminal_service import TerminalService
                terminal_svc = TerminalService(session)
                await terminal_svc.close_all_for_sandbox(sb.sandbox_id)
            except Exception as exc:
                errored += 1
                logger.warning(
                    "Failed to stop sandbox %s: %s", sb.sandbox_id, exc
                )

        logger.info(
            "Idle sandbox cleanup complete (stopped=%d, skipped_active=%d, errors=%d)",
            stopped,
            skipped_active,
            errored,
        )
        await session.commit()

    @staticmethod
    def _ensure_utc(dt: datetime | None) -> datetime | None:
        """Normalize datetimes to timezone-aware UTC for safe comparisons."""
        if dt is None:
            return None
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    async def _has_active_terminal_session(self, session, sandbox_id: str) -> bool:
        """Return True when the sandbox has at least one active terminal session."""
        result = await session.execute(
            select(func.count(TerminalSessionModel.id)).where(
                TerminalSessionModel.sandbox_id == sandbox_id,
                TerminalSessionModel.status == "active",
            )
        )
        return (result.scalar_one() or 0) > 0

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
