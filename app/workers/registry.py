"""
Worker registry — manages lifecycle of all periodic workers.

Used by the FastAPI lifespan to start workers on startup and
stop them on shutdown.  Exposes aggregated health for the /health endpoint.
"""

import logging
from typing import List

from app.core.config import get_settings
from app.workers.base import PeriodicWorker

logger = logging.getLogger(__name__)

_workers: List[PeriodicWorker] = []


def _create_workers() -> List[PeriodicWorker]:
    """Instantiate all workers using current settings."""
    settings = get_settings()

    from app.workers.sandbox_cleanup import SandboxCleanupWorker
    from app.workers.project_deletion import ProjectDeletionWorker
    from app.workers.health_monitor import HealthMonitorWorker

    return [
        SandboxCleanupWorker(
            interval_seconds=settings.worker_sandbox_cleanup_interval,
            idle_timeout_minutes=settings.worker_sandbox_idle_timeout,
            max_retries=settings.worker_max_retries,
            retry_delay_seconds=settings.worker_retry_delay,
        ),
        ProjectDeletionWorker(
            interval_seconds=settings.worker_project_deletion_interval,
            max_retries=settings.worker_max_retries,
            retry_delay_seconds=settings.worker_retry_delay,
        ),
        HealthMonitorWorker(
            interval_seconds=settings.worker_health_monitor_interval,
            max_retries=settings.worker_max_retries,
            retry_delay_seconds=settings.worker_retry_delay,
        ),
    ]


def start_workers() -> None:
    """Create and start all background workers."""
    global _workers

    settings = get_settings()
    if not settings.worker_enabled:
        logger.info("Background workers disabled (WORKER_ENABLED=false)")
        return

    _workers = _create_workers()
    for w in _workers:
        w.start()
    logger.info("Started %d background worker(s)", len(_workers))


async def stop_workers() -> None:
    """Gracefully stop all running workers."""
    global _workers
    for w in _workers:
        await w.stop()
    _workers = []
    logger.info("All background workers stopped")


def get_workers_health() -> dict:
    """Return aggregated health info for all workers."""
    statuses = [w.health() for w in _workers]
    all_healthy = all(s["consecutive_failures"] == 0 for s in statuses) if statuses else True
    return {
        "workers_enabled": get_settings().worker_enabled,
        "worker_count": len(_workers),
        "all_healthy": all_healthy,
        "workers": statuses,
    }
