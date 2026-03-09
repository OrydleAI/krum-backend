"""
Health monitoring worker.

Periodically checks the state of running sandboxes against the Daytona API
and updates the local database to reflect actual state.  Detects sandboxes
that silently stopped or became unreachable.
"""

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.infrastructure.db.models.project_sandbox import ProjectSandboxModel
from app.infrastructure.db.session import get_session_maker
from app.infrastructure.daytona.client import get_async_daytona_client
from app.workers.base import PeriodicWorker

logger = logging.getLogger(__name__)


class HealthMonitorWorker(PeriodicWorker):
    """Syncs sandbox state from Daytona to local DB."""

    def __init__(
        self,
        interval_seconds: int = 600,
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

    async def _check_one(self, sb: ProjectSandboxModel, daytona) -> dict:
        """Check a single sandbox state via AsyncDaytona."""
        try:
            sandbox = await daytona.get(sb.sandbox_id)
            actual_state = getattr(sandbox, "state", None) or getattr(
                getattr(sandbox, "instance", None), "state", None
            )
            return {"sb": sb, "state": str(actual_state) if actual_state else None, "error": None}
        except Exception as exc:
            logger.warning("Cannot reach sandbox %s: %s", sb.sandbox_id, exc)
            return {"sb": sb, "state": None, "error": str(exc)}

    async def _sync_sandbox_states(self, session) -> None:
        """Query Daytona for actual state of tracked sandboxes and reconcile."""
        result = await session.execute(
            select(ProjectSandboxModel).where(
                ProjectSandboxModel.sandbox_state.in_(["started", "starting", "pending"]),
            )
        )
        sandboxes = result.scalars().all()

        if not sandboxes:
            logger.debug("Health monitor: no active sandboxes to check")
            return

        daytona = await get_async_daytona_client()
        now = datetime.now(timezone.utc)

        # Check all sandboxes concurrently instead of sequentially
        results = await asyncio.gather(*[self._check_one(sb, daytona) for sb in sandboxes])

        updated = 0
        for r in results:
            sb = r["sb"]
            if r["error"]:
                sb.failure_count += 1
                sb.last_failure_at = now
                sb.updated_at = now
            else:
                actual_state = r["state"]
                if actual_state and actual_state != sb.sandbox_state:
                    sb.sandbox_state = actual_state
                    sb.updated_at = now
                    updated += 1
                sb.state_checked_at = now

        await session.commit()
        logger.debug(
            "Health monitor: checked %d sandbox(es), updated %d",
            len(sandboxes),
            updated,
        )
