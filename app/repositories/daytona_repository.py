"""
Daytona repository for async SDK operations.

Provides a unified interface to interact with Daytona sandboxes.
Uses AsyncDaytona for native non-blocking operations.
"""

import logging
from typing import Optional

from daytona import CreateSandboxFromSnapshotParams

from app.core.config import get_settings
from app.infrastructure.daytona.client import get_async_daytona_client, AsyncDaytona

logger = logging.getLogger(__name__)


class DaytonaRepository:
    """Repository for Daytona SDK operations using native async."""

    def __init__(self):
        self._client: Optional[AsyncDaytona] = None

    async def _get_client(self) -> AsyncDaytona:
        """Lazy-load Daytona client."""
        if self._client is None:
            self._client = await get_async_daytona_client()
        return self._client

    # =========================================================================
    # Sandbox Lifecycle Operations
    # =========================================================================

    async def get_sandbox(self, sandbox_id: str):
        """Get sandbox instance natively."""
        client = await self._get_client()
        return await client.get(sandbox_id)

    async def create_sandbox(
        self,
        project_id: int,
        resources: Optional[dict] = None,
        timeout: int = 90,
        env_vars: Optional[dict] = None,
    ):
        """Create new sandbox natively."""
        client = await self._get_client()
        settings = get_settings()

        params = CreateSandboxFromSnapshotParams(
            snapshot=settings.daytona_default_snapshot or None,
            labels={
                "projectId": str(project_id),
                "createdBy": "krum-ai",
            },
            auto_stop_interval=settings.daytona_auto_stop_interval,
            auto_archive_interval=7 * 24 * 60,  # 7 days
            public=True,
        )

        sandbox = await client.create(params, timeout=timeout)
        logger.info("Sandbox created for project %s: %s", project_id, sandbox.id)
        
        # Set environment variables if provided
        if env_vars:
            try:
                for key, value in env_vars.items():
                    await sandbox.set_env_var(key, value)
                    logger.debug("Set environment variable %s in sandbox %s", key, sandbox.id)
            except Exception as e:
                logger.error(
                    "Failed to set environment variables in sandbox %s: %s",
                    sandbox.id,
                    str(e),
                    exc_info=True
                )
                # Attempt cleanup of partially configured sandbox
                try:
                    await sandbox.delete()
                    logger.info("Cleaned up sandbox %s due to env var configuration failure", sandbox.id)
                except Exception as cleanup_error:
                    logger.error(
                        "Failed to cleanup sandbox %s after env var error: %s",
                        sandbox.id,
                        str(cleanup_error),
                        exc_info=True
                    )
                # Re-raise original exception
                raise
        
        return sandbox

    async def start_sandbox(self, sandbox) -> None:
        """Start a stopped sandbox (timeout=60s is default in SDK)."""
        await sandbox.start()

    async def wait_for_sandbox_start(
        self, sandbox, timeout: int = 300
    ) -> None:
        """Wait for sandbox to finish starting."""
        await sandbox.wait_for_sandbox_start(timeout=timeout)

    async def stop_sandbox(self, sandbox) -> None:
        """Stop a running sandbox."""
        await sandbox.stop()

    async def delete_sandbox(self, sandbox) -> None:
        """Delete a sandbox."""
        await sandbox.delete()

    async def refresh_sandbox_data(self, sandbox) -> None:
        """Refresh sandbox metadata from API."""
        await sandbox.refresh_data()

    # =========================================================================
    # File System Operations
    # =========================================================================

    async def list_files(self, sandbox, path: str) -> list:
        return await sandbox.fs.list_files(path)

    async def download_file(self, sandbox, path: str) -> bytes:
        return await sandbox.fs.download_file(path)

    async def upload_file(self, sandbox, content: bytes, path: str) -> None:
        await sandbox.fs.upload_file(content, path)

    async def delete_file(
        self, sandbox, path: str, recursive: bool = False
    ) -> None:
        await sandbox.fs.delete_file(path, recursive)

    async def create_folder(
        self, sandbox, path: str, mode: str = "755"
    ) -> None:
        await sandbox.fs.create_folder(path, mode)

    async def find_files(self, sandbox, path: str, pattern: str) -> list:
        return await sandbox.fs.find_files(path, pattern)

    async def search_files(self, sandbox, path: str, pattern: str):
        return await sandbox.fs.search_files(path, pattern)

    async def replace_in_files(
        self, sandbox, file_paths: list, pattern: str, new_value: str
    ) -> list:
        return await sandbox.fs.replace_in_files(file_paths, pattern, new_value)
        
    async def download_files_batch(self, sandbox, requests: list):
        """Batch download wrapper."""
        return await sandbox.fs.download_files(requests)
        
    async def upload_files_batch(self, sandbox, requests: list):
        """Batch upload wrapper."""
        return await sandbox.fs.upload_files(requests)

    # =========================================================================
    # Process Execution
    # =========================================================================

    async def execute_command(
        self,
        sandbox,
        command: str,
        cwd: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> dict:
        response = await sandbox.process.exec(command, cwd=cwd, timeout=timeout)
        return {
            "exit_code": response.exit_code,
            "result": response.result,
            "stdout": (
                response.artifacts.stdout
                if getattr(response, 'artifacts', None)
                else response.result
            ),
        }

    async def execute_process(
        self,
        sandbox,
        command: str,
        cwd: Optional[str] = None,
        timeout: Optional[int] = None,
    ):
        """Direct output for sync_tools."""
        return await sandbox.process.exec(command, cwd=cwd, timeout=timeout)

    async def run_code(
        self, sandbox, code: str, timeout: Optional[int] = None
    ) -> dict:
        response = await sandbox.process.code_run(code, timeout=timeout)
        return {
            "exit_code": response.exit_code,
            "result": response.result,
            "stdout": (
                response.artifacts.stdout
                if getattr(response, 'artifacts', None)
                else response.result
            ),
        }

    # =========================================================================
    # Sandbox Info & Utilities
    # =========================================================================

    async def get_preview_link(self, sandbox, port: int) -> dict:
        preview = await sandbox.get_preview_link(port)
        return {"url": preview.url, "token": preview.token}

    async def get_user_home_dir(self, sandbox) -> str:
        return await sandbox.get_user_home_dir()
