"""
Sandbox cleanup worker.

Periodically finds sandboxes that have been idle longer than their
configured auto-stop interval and stops them via the Daytona API.

STRICT MODE:
- Auto-stop for idle sandboxes is allowed (non-destructive).
- Auto-delete is NOT allowed. ``pending_deletion`` sandboxes remain queued
    until an explicit user approval route executes destructive deletion.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.infrastructure.db.models.project_sandbox import ProjectSandboxModel
from app.infrastructure.db.models.terminal_session import TerminalSessionModel
from app.infrastructure.db.session import get_session_maker
from app.repositories.daytona_repository import DaytonaRepository
from app.workers.base import PeriodicWorker

logger = logging.getLogger(__name__)


class SandboxCleanupWorker(PeriodicWorker):
    """Stops idle sandboxes and keeps pending deletions queued for approval."""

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
            await self._review_pending_deletions(session)

    # ------------------------------------------------------------------
    # Idle sandbox cleanup
    # ------------------------------------------------------------------

    @staticmethod
    def _ensure_utc(dt: datetime | None) -> datetime | None:
        """Normalize DB datetimes to timezone-aware UTC."""
        if dt is None:
            return None
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt

    async def _has_active_terminal_session(self, session, sandbox_id: str) -> bool:
        """Return True when at least one active terminal session is bound to sandbox."""
        result = await session.execute(
            select(TerminalSessionModel.id).where(
                TerminalSessionModel.sandbox_id == sandbox_id,
                TerminalSessionModel.status == "active",
            )
        )
        return result.first() is not None

    async def _stop_idle_sandboxes(self, session) -> None:
        """Stop running sandboxes that exceeded idle timeout and have no active sessions."""
        now = datetime.now(timezone.utc)
        default_cutoff = now - timedelta(minutes=self.idle_timeout_minutes)

        result = await session.execute(
            select(ProjectSandboxModel).where(
                ProjectSandboxModel.sandbox_state.in_(["running", "started", "starting"]),
            )
        )
        sandboxes = result.scalars().all()
        if not sandboxes:
            return

        daytona_repo = DaytonaRepository()
        stopped = 0
        skipped_active = 0
        errored = 0

        for sb in sandboxes:
            last_accessed = self._ensure_utc(sb.last_accessed_at) or self._ensure_utc(sb.updated_at)
            auto_stop_minutes = sb.auto_stop_minutes if sb.auto_stop_minutes and sb.auto_stop_minutes > 0 else self.idle_timeout_minutes
            cutoff = now - timedelta(minutes=auto_stop_minutes)

            # Fallback to worker-level timeout if record timestamp is missing.
            if last_accessed is None:
                last_accessed = default_cutoff - timedelta(seconds=1)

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
                sandbox = await daytona_repo.get_sandbox(sb.sandbox_id)
                await daytona_repo.stop_sandbox(sandbox)
                sb.sandbox_state = "stopped"
                sb.state_checked_at = now
                sb.updated_at = now
                sb.error_message = None
                sb.failure_count = 0
                stopped += 1
                logger.info("Stopped idle sandbox %s", sb.sandbox_id)
            except Exception as exc:
                errored += 1
                sb.failure_count = (sb.failure_count or 0) + 1
                sb.last_failure_at = now
                sb.updated_at = now
                sb.error_message = f"Idle stop failed: {exc}"
                logger.warning("Failed to stop idle sandbox %s: %s", sb.sandbox_id, exc)

        await session.commit()
        logger.debug(
            "Sandbox cleanup idle pass: scanned=%d stopped=%d skipped_active=%d errors=%d",
            len(sandboxes),
            stopped,
            skipped_active,
            errored,
        )

    # ------------------------------------------------------------------
    # Pending deletion review (fail-closed)
    # ------------------------------------------------------------------

    async def _review_pending_deletions(self, session) -> None:
        """Keep pending deletions visible while waiting for explicit approval."""
        now = datetime.now(timezone.utc)
        result = await session.execute(
            select(ProjectSandboxModel).where(ProjectSandboxModel.sandbox_state == "pending_deletion")
        )
        pending = result.scalars().all()
        if not pending:
            return

        for sb in pending:
            if not sb.error_message:
                sb.error_message = (
                    "Awaiting explicit deletion approval. "
                    "Auto-delete is disabled in strict HITL mode."
                )
                sb.updated_at = now

        await session.commit()
        logger.info(
            "Sandbox cleanup: %d sandbox(es) remain pending explicit deletion approval",
            len(pending),
        )
