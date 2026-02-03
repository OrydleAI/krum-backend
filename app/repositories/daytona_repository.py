"""
Daytona repository for async SDK operations.

Wraps all synchronous Daytona SDK calls in asyncio.to_thread to prevent
blocking the event loop.
"""

import asyncio
import logging
from typing import Optional

from app.infrastructure.daytona.client import DaytonaClient, get_daytona_client

logger = logging.getLogger(__name__)


class DaytonaRepository:
    """Repository for Daytona SDK operations with async wrappers."""

    def __init__(self):
        self._client: Optional[DaytonaClient] = None

    @property
    def client(self) -> DaytonaClient:
        """Lazy-load Daytona client."""
        if self._client is None:
            self._client = get_daytona_client()
        return self._client

    # =========================================================================
    # Sandbox Lifecycle Operations
    # =========================================================================

    async def get_sandbox(self, sandbox_id: str):
        """Get sandbox instance (non-blocking)."""
        return await asyncio.to_thread(self.client.get_sandbox, sandbox_id)

    async def create_sandbox(
        self,
        project_id: int,
        resources: Optional[dict] = None,
        timeout: int = 90,
    ):
        """Create new sandbox (non-blocking)."""
        return await asyncio.to_thread(
            self.client.create_sandbox,
            project_id=project_id,
            resources=resources,
            timeout=timeout,
        )

    async def start_sandbox(self, sandbox) -> None:
        """Start a stopped sandbox (non-blocking)."""
        await asyncio.to_thread(self.client.start_sandbox, sandbox)

    async def wait_for_sandbox_start(
        self, sandbox, timeout: int = 300
    ) -> None:
        """
        Wait for sandbox to finish starting (non-blocking).
        
        Uses Daytona SDK's built-in wait_for_sandbox_start method.
        
        Args:
            sandbox: Daytona sandbox instance
            timeout: Maximum wait time in seconds (default: 5 minutes)
            
        Raises:
            TimeoutError: If sandbox doesn't start within timeout
        """
        def _wait():
            try:
                sandbox.wait_for_sandbox_start(timeout=timeout)
            except Exception as e:
                raise TimeoutError(f"Sandbox did not start within {timeout}s: {e}")
        
        await asyncio.to_thread(_wait)

    async def stop_sandbox(self, sandbox) -> None:
        """Stop a running sandbox (non-blocking)."""
        await asyncio.to_thread(self.client.stop_sandbox, sandbox)

    async def delete_sandbox(self, sandbox) -> None:
        """Delete a sandbox (non-blocking)."""
        await asyncio.to_thread(self.client.delete_sandbox, sandbox)

    async def refresh_sandbox_data(self, sandbox) -> None:
        """Refresh sandbox metadata from API (non-blocking)."""
        await asyncio.to_thread(sandbox.refresh_data)

    # =========================================================================
    # File System Operations
    # =========================================================================

    async def list_files(self, sandbox, path: str) -> list:
        """List files in sandbox directory (non-blocking)."""
        return await asyncio.to_thread(sandbox.fs.list_files, path)

    async def download_file(self, sandbox, path: str) -> bytes:
        """Read file content from sandbox (non-blocking)."""
        return await asyncio.to_thread(sandbox.fs.download_file, path)

    async def upload_file(self, sandbox, content: bytes, path: str) -> None:
        """Write content to file in sandbox (non-blocking)."""
        await asyncio.to_thread(sandbox.fs.upload_file, content, path)

    async def delete_file(
        self, sandbox, path: str, recursive: bool = False
    ) -> None:
        """Delete file from sandbox (non-blocking)."""
        await asyncio.to_thread(sandbox.fs.delete_file, path, recursive)

    async def create_folder(
        self, sandbox, path: str, mode: str = "755"
    ) -> None:
        """Create folder in sandbox (non-blocking)."""
        await asyncio.to_thread(sandbox.fs.create_folder, path, mode)

    async def find_files(self, sandbox, path: str, pattern: str) -> list:
        """Find files matching pattern (grep-like content search, non-blocking)."""
        return await asyncio.to_thread(sandbox.fs.find_files, path, pattern)

    async def search_files(self, sandbox, path: str, pattern: str):
        """Search for files by glob pattern (non-blocking)."""
        return await asyncio.to_thread(sandbox.fs.search_files, path, pattern)

    async def replace_in_files(
        self, sandbox, file_paths: list, pattern: str, new_value: str
    ) -> list:
        """Search and replace in multiple files (non-blocking)."""
        return await asyncio.to_thread(
            sandbox.fs.replace_in_files, file_paths, pattern, new_value
        )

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
        """Execute command in sandbox (non-blocking)."""
        def _exec():
            response = sandbox.process.exec(command, cwd=cwd, timeout=timeout)
            return {
                "exit_code": response.exit_code,
                "result": response.result,
                "stdout": (
                    response.artifacts.stdout
                    if response.artifacts
                    else response.result
                ),
            }

        return await asyncio.to_thread(_exec)

    async def run_code(
        self, sandbox, code: str, timeout: Optional[int] = None
    ) -> dict:
        """Execute code in sandbox (non-blocking)."""
        def _run():
            response = sandbox.process.code_run(code, timeout=timeout)
            return {
                "exit_code": response.exit_code,
                "result": response.result,
                "stdout": (
                    response.artifacts.stdout
                    if response.artifacts
                    else response.result
                ),
            }

        return await asyncio.to_thread(_run)

    # =========================================================================
    # Sandbox Info & Utilities
    # =========================================================================

    async def get_preview_link(self, sandbox, port: int) -> dict:
        """Get preview link for sandbox port (non-blocking)."""
        def _get_link():
            preview = sandbox.get_preview_link(port)
            return {"url": preview.url, "token": preview.token}

        return await asyncio.to_thread(_get_link)

    async def get_user_home_dir(self, sandbox) -> str:
        """Get user home directory path (non-blocking)."""
        return await asyncio.to_thread(sandbox.get_user_home_dir)
