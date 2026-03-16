"""
Sandbox destruction worker queue and handlers.

Provides async/background task queuing for sandbox destruction.
Does not execute destruction directly—delegates to SandboxCleanupWorker.
"""

import logging
from typing import Optional

logger = logging.getLogger(__name__)


async def queue_sandbox_destruction(
    sandbox_id: str,
    queue_name: str = "sandbox_destruction",
) -> None:
    """
    Queue a sandbox for async destruction.

    In a production setup, this would enqueue a job to Redis/RabbitMQ/Celery.
    For now, this is a placeholder that logs the intent.

    The actual destruction is handled by SandboxCleanupWorker._retry_pending_deletions()
    which periodically checks for sandboxes in 'pending_deletion' state.

    Args:
        sandbox_id: Daytona sandbox ID to destroy
        queue_name: Queue/job name (for future use with job brokers)

    Note:
        Actual destruction happens asynchronously via the cleanup worker.
        This function returns immediately without waiting.
    """
    logger.info(
        "Sandbox destruction queued: sandbox_id=%s, queue=%s",
        sandbox_id,
        queue_name,
    )
    # TODO: Implement actual queue integration (Redis, RabbitMQ, Celery, etc.)
    # For now, the cleanup worker will pick up 'pending_deletion' state sandboxes
    # and destroy them periodically.
