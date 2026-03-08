"""
Health monitoring worker.

Periodically checks the state of running sandboxes against the Daytona API
and updates the local database to reflect actual state.  Detects sandboxes
that silently stopped or became unreachable.
"""

import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.infrastructure.db.models.project_sandbox import ProjectSandboxModel
from app.infrastructure.db.session import get_session_maker
from app.infrastructure.daytona.client import get_daytona_client
from app.workers.base import PeriodicWorker

logger = logging.getLogger(__name__)


class HealthMonitorWorker(PeriodicWorker):
    """Syncs sandbox state from Daytona to local DB."""

    def __init__(
        self,
        interval_seconds: int = 120,
        max_retries: int = 3,
        retry_delay_seconds: int = 30,
    ) -> None:
        super().__init__(
            name="health-monitor",
            interval_seconds=interval_seconds,
            max_retries=max_retries,
            retry_delay_seconds=retry_delay_seconds,
        )

    async def execute(self) -> None:
        session_maker = get_session_maker()
        async with session_maker() as session:
            await self._sync_sandbox_states(session)

    async def _sync_sandbox_states(self, session) -> None:
        """Query Daytona for actual state of tracked sandboxes and reconcile."""
        result = await session.execute(
            select(ProjectSandboxModel).where(
                ProjectSandboxModel.sandbox_state.in_(["started", "starting", "pending"]),
            )
        )
        sandboxes = result.scalars().all()

        if not sandboxes:
            return

        daytona = get_daytona_client()
        updated = 0

        for sb in sandboxes:
            try:
                sandbox = daytona.get_sandbox(sb.sandbox_id)
                actual_state = getattr(sandbox, "state", None) or getattr(
                    getattr(sandbox, "instance", None), "state", None
                )
                if actual_state and str(actual_state) != sb.sandbox_state:
                    sb.sandbox_state = str(actual_state)
                    sb.state_checked_at = datetime.now(timezone.utc)
                    sb.updated_at = datetime.now(timezone.utc)
                    updated += 1
                else:
                    sb.state_checked_at = datetime.now(timezone.utc)
            except Exception as exc:
                logger.warning(
                    "Cannot reach sandbox %s: %s", sb.sandbox_id, exc
                )
                sb.failure_count += 1
                sb.last_failure_at = datetime.now(timezone.utc)
                sb.updated_at = datetime.now(timezone.utc)

        await session.commit()
        if updated:
            logger.info("Updated state for %d sandbox(es)", updated)
