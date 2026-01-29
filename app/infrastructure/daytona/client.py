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
    Daytona,
    DaytonaConfig,
    CreateSandboxFromSnapshotParams,
    Resources,
    Sandbox,
)

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class DaytonaClient:
    """
    Client for interacting with Daytona SDK.
    
    Manages sandbox lifecycle including creation, retrieval, and deletion.
    Uses singleton pattern for the Daytona client instance.
    """

    _instance: Optional["DaytonaClient"] = None
    _daytona: Optional[Daytona] = None

    def __new__(cls) -> "DaytonaClient":
        """Singleton pattern for DaytonaClient."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        """Initialize DaytonaClient with configuration."""
        if self._daytona is not None:
            return

        settings = get_settings()

        if not settings.daytona_api_key:
            raise ValueError("DAYTONA_API_KEY environment variable is required")

        config = DaytonaConfig(
            api_key=settings.daytona_api_key,
            api_url=settings.daytona_api_url,
            target=settings.daytona_target,
        )

        self._daytona = Daytona(config)
        logger.info("Daytona client initialized successfully")

    @property
    def client(self) -> Daytona:
        """Get the Daytona client instance."""
        if self._daytona is None:
            raise RuntimeError("Daytona client not initialized")
        return self._daytona

    def create_sandbox(
        self,
        project_id: int,
        resources: Optional[dict] = None,
        timeout: float = 30,  # Reduced to 30s to fail faster
    ) -> Sandbox:
        """
        Create a new sandbox for a project.
        
        Args:
            project_id: Project ID to associate with the sandbox
            resources: Optional resource configuration (cpu, memory, disk)
            timeout: Timeout in seconds for sandbox creation (default: 30)
            
        Returns:
            Created Sandbox instance
            
        Raises:
            DaytonaError: If sandbox creation fails or times out
        """
        settings = get_settings()

        # Build resource configuration
        resource_config = None
        if resources:
            resource_config = Resources(
                cpu=resources.get("cpu", 2),
                memory=resources.get("memory", 4),
                disk=resources.get("disk", 20),
            )

        # Create sandbox parameters
        params = CreateSandboxFromSnapshotParams(
            snapshot=settings.daytona_default_snapshot or None,
            labels={
                "projectId": str(project_id),
                "createdBy": "krum-ai",
            },
            auto_stop_interval=60,  # 60 minutes of inactivity
            auto_archive_interval=7 * 24 * 60,  # 7 days
            public=True,
            resources=resource_config,
        )

        sandbox = self.client.create(params, timeout=timeout)
        logger.info(f"✅ Sandbox created for project {project_id}: {sandbox.id}")

        return sandbox

    def get_sandbox(self, sandbox_id: str) -> Sandbox:
        """
        Get a sandbox by ID or name.
        
        Args:
            sandbox_id: Sandbox ID or name to retrieve
            
        Returns:
            Sandbox instance
            
        Raises:
            DaytonaError: If sandbox not found
        """
        return self.client.get(sandbox_id)

    def find_sandbox_by_project(self, project_id: int) -> Optional[Sandbox]:
        """
        Find a sandbox by project ID label.
        
        Args:
            project_id: Project ID to find sandbox for
            
        Returns:
            Sandbox instance if found, None otherwise
        """
        try:
            sandbox = self.client.find_one(
                labels={"projectId": str(project_id)}
            )
            return sandbox
        except Exception as e:
            logger.warning(f"No sandbox found for project {project_id}: {e}")
            return None

    def list_sandboxes(
        self,
        labels: Optional[dict] = None,
        page: Optional[int] = None,
        limit: Optional[int] = None,
    ):
        """
        List sandboxes with optional filtering.
        
        Args:
            labels: Optional labels to filter by
            page: Optional page number for pagination
            limit: Optional limit per page
            
        Returns:
            PaginatedSandboxes containing sandbox list
        """
        return self.client.list(labels=labels, page=page, limit=limit)

    def delete_sandbox(self, sandbox: Sandbox, timeout: float = 60) -> None:
        """
        Delete a sandbox.
        
        Args:
            sandbox: Sandbox instance to delete
            timeout: Timeout in seconds (default: 60)
        """
        self.client.delete(sandbox, timeout=timeout)
        logger.info(f"✅ Sandbox deleted: {sandbox.id}")

    def start_sandbox(self, sandbox: Sandbox, timeout: float = 60) -> None:
        """
        Start a stopped sandbox.
        
        Args:
            sandbox: Sandbox instance to start
            timeout: Timeout in seconds (default: 60)
        """
        self.client.start(sandbox, timeout=timeout)
        logger.info(f"✅ Sandbox started: {sandbox.id}")

    def stop_sandbox(self, sandbox: Sandbox, timeout: float = 60) -> None:
        """
        Stop a running sandbox.
        
        Args:
            sandbox: Sandbox instance to stop
            timeout: Timeout in seconds (default: 60)
        """
        self.client.stop(sandbox, timeout=timeout)
        logger.info(f"✅ Sandbox stopped: {sandbox.id}")


# Global client instance getter
_daytona_client: Optional[DaytonaClient] = None


def get_daytona_client() -> DaytonaClient:
    """
    Get the global Daytona client instance.
    
    Returns:
        DaytonaClient singleton instance
    """
    global _daytona_client
    if _daytona_client is None:
        _daytona_client = DaytonaClient()
    return _daytona_client
