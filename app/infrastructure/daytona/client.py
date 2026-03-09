"""
Daytona SDK client for sandbox management.

This module provides a Python client for interacting with the Daytona SDK
to manage sandboxes for project development environments.

Reference:
- Official Docs: https://www.daytona.io/docs/en/python-sdk/sync/daytona
- TypeScript Reference: Krum-ui/lib/daytona/client.ts
"""

import logging
from typing import Optional

from daytona import (
    AsyncDaytona,
    DaytonaConfig,
    CreateSandboxFromSnapshotParams,
    AsyncSandbox,
)

from app.core.config import get_settings

logger = logging.getLogger(__name__)


# Global client instance
_async_daytona_client: Optional[AsyncDaytona] = None


async def get_async_daytona_client() -> AsyncDaytona:
    """
    Get or initialize the global AsyncDaytona client instance.
    
    Returns:
        AsyncDaytona singleton instance
    """
    global _async_daytona_client
    if _async_daytona_client is None:
        settings = get_settings()

        if not settings.daytona_api_key:
            raise ValueError("DAYTONA_API_KEY environment variable is required")

        config = DaytonaConfig(
            api_key=settings.daytona_api_key,
            api_url=settings.daytona_api_url,
            target=settings.daytona_target,
        )

        _async_daytona_client = AsyncDaytona(config)
        logger.info("AsyncDaytona client initialized successfully")
        
    return _async_daytona_client


async def close_daytona_client() -> None:
    """Close the global AsyncDaytona client and free resources."""
    global _async_daytona_client
    if _async_daytona_client is not None:
        await _async_daytona_client.close()
        _async_daytona_client = None
        logger.info("AsyncDaytona client closed successfully")
