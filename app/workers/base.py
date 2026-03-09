"""
Base worker class for periodic background tasks.

Provides a simple asyncio-based periodic task runner with:
- Configurable interval
- Retry logic with exponential backoff
- Health reporting
- Graceful shutdown
"""

import asyncio
import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)


class PeriodicWorker(ABC):
    """
    Base class for periodic background workers.

    Subclasses implement ``execute()`` which is called on a fixed interval.
    Retries with exponential back-off on failure, and exposes health info.
    """

    def __init__(
        self,
        name: str,
        interval_seconds: int,
        max_retries: int = 3,
        retry_delay_seconds: int = 30,
    ) -> None:
        self.name = name
        self.interval_seconds = interval_seconds
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds

        self._task: Optional[asyncio.Task] = None
        self._running = False
        self._last_run: Optional[datetime] = None
        self._last_error: Optional[str] = None
        self._consecutive_failures = 0
        self._total_runs = 0
        self._total_errors = 0

    # ------------------------------------------------------------------
    # Abstract
    # ------------------------------------------------------------------

    @abstractmethod
    async def execute(self) -> None:
        """Override to implement the worker logic."""

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the periodic worker loop."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop(), name=f"worker-{self.name}")
        logger.info("Worker '%s' started (interval=%ds)", self.name, self.interval_seconds)

    async def stop(self) -> None:
        """Gracefully stop the worker."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("Worker '%s' stopped", self.name)

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------

    def health(self) -> dict:
        """Return health/status information for this worker."""
        return {
            "name": self.name,
            "running": self._running,
            "interval_seconds": self.interval_seconds,
            "last_run": self._last_run.isoformat() if self._last_run else None,
            "last_error": self._last_error,
            "consecutive_failures": self._consecutive_failures,
            "total_runs": self._total_runs,
            "total_errors": self._total_errors,
        }

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    async def _run_loop(self) -> None:
        """Main loop: execute → sleep → repeat, with retry on error."""
        # Small initial delay to let the app fully start
        await asyncio.sleep(2)

        while self._running:
            try:
                await self.execute()
                self._last_run = datetime.now(timezone.utc)
                self._last_error = None
                self._consecutive_failures = 0
                self._total_runs += 1
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._consecutive_failures += 1
                self._total_errors += 1
                self._last_error = str(exc)
                logger.error(
                    "Worker '%s' failed (attempt %d/%d): %s",
                    self.name,
                    self._consecutive_failures,
                    self.max_retries,
                    exc,
                )
                if self._consecutive_failures <= self.max_retries:
                    delay = self.retry_delay_seconds * self._consecutive_failures
                    await asyncio.sleep(delay)
                    continue  # retry without waiting the full interval

            await asyncio.sleep(self.interval_seconds)
