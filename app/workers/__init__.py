"""
Background workers and async tasks.

Provides periodic workers for:
- Sandbox cleanup (stop idle, retry pending deletions)
- Project deletion (tear down sandboxes for soft-deleted projects)
- Health monitoring (sync sandbox state from Daytona)

Workers are managed via the registry, which integrates with the
FastAPI lifespan for automatic start/stop.
"""

from app.workers.registry import get_workers_health, start_workers, stop_workers

__all__ = ["start_workers", "stop_workers", "get_workers_health"]
