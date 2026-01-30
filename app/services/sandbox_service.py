"""
Daytona sandbox service for business logic.

Provides high-level operations for sandbox management including
file system operations, command execution, and state management.
"""

import logging
from datetime import datetime, timedelta
from threading import Lock
from typing import Dict, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.projects.exceptions import (
    ProjectNotFoundError,
    SandboxNotFoundError,
)
from app.infrastructure.daytona.client import get_daytona_client, DaytonaClient
from app.infrastructure.db.models.project_sandbox import ProjectSandboxModel
from app.repositories.project_repository import ProjectRepository
from app.repositories.sandbox_repository import SandboxRepository

logger = logging.getLogger(__name__)


# =============================================================================
# Sandbox ID Cache (Class-level, shared across instances)
# =============================================================================

class _SandboxCacheEntry:
    """Cache entry with TTL tracking."""
    
    def __init__(self, sandbox_id: str, ttl_seconds: int = 300):
        self.sandbox_id = sandbox_id
        self.expires_at = datetime.utcnow() + timedelta(seconds=ttl_seconds)
    
    def is_expired(self) -> bool:
        return datetime.utcnow() > self.expires_at


class _SandboxCache:
    """
    In-memory TTL cache for project_id → sandbox_id mappings.
    
    Reduces DB lookups during repeated tool calls from LangGraph agents.
    Thread-safe for use in async FastAPI context.
    """
    
    def __init__(self, ttl_seconds: int = 300):
        self._cache: Dict[int, _SandboxCacheEntry] = {}
        self._lock = Lock()
        self._ttl_seconds = ttl_seconds
    
    def get(self, project_id: int) -> Optional[str]:
        """Get cached sandbox_id, returns None if not found or expired."""
        with self._lock:
            entry = self._cache.get(project_id)
            if entry and not entry.is_expired():
                return entry.sandbox_id
            elif entry:
                # Clean up expired entry
                del self._cache[project_id]
            return None
    
    def set(self, project_id: int, sandbox_id: str) -> None:
        """Cache a sandbox_id for a project."""
        with self._lock:
            self._cache[project_id] = _SandboxCacheEntry(sandbox_id, self._ttl_seconds)
    
    def invalidate(self, project_id: int) -> None:
        """Invalidate cache entry for a project."""
        with self._lock:
            self._cache.pop(project_id, None)
    
    def invalidate_all(self) -> None:
        """Clear entire cache."""
        with self._lock:
            self._cache.clear()
    
    def get_stats(self) -> dict:
        """Get cache statistics."""
        with self._lock:
            valid = sum(1 for e in self._cache.values() if not e.is_expired())
            return {
                "total_entries": len(self._cache),
                "valid_entries": valid,
                "expired_entries": len(self._cache) - valid,
                "ttl_seconds": self._ttl_seconds,
            }


# Global cache instance (shared across all SandboxService instances)
_sandbox_cache = _SandboxCache(ttl_seconds=300)


def get_sandbox_cache() -> _SandboxCache:
    """Get the global sandbox cache instance."""
    return _sandbox_cache


class SandboxService:
    """Service for sandbox operations."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.project_repo = ProjectRepository(db)
        self.sandbox_repo = SandboxRepository(db)
        self._daytona: Optional[DaytonaClient] = None

    @property
    def daytona(self) -> DaytonaClient:
        """Lazy-load Daytona client."""
        if self._daytona is None:
            self._daytona = get_daytona_client()
        return self._daytona

    async def create_sandbox_for_project(
        self,
        project_id: int,
        user_id: int,
        resources: Optional[dict] = None,
    ) -> ProjectSandboxModel:
        """
        Create a new sandbox for a project.
        
        Args:
            project_id: Project ID
            user_id: User ID for ownership verification
            resources: Optional resource config (cpu, memory, disk)
            
        Returns:
            Created ProjectSandboxModel
            
        Raises:
            ProjectNotFoundError: If project not found or user doesn't own it
        """
        # Verify project exists and user owns it
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        # Check if sandbox already exists
        existing = await self.sandbox_repo.get_by_project_id(project_id)
        if existing:
            logger.info(f"Sandbox already exists for project {project_id}")
            return existing

        try:
            # Create sandbox in Daytona with shorter timeout
            sandbox = self.daytona.create_sandbox(
                project_id=project_id,
                resources=resources,
                timeout=30,  # Reduced from 90s to fail faster
            )

            # Create working directory in sandbox
            from app.core.config import get_settings
            settings = get_settings()
            try:
                # Try creating with sudo for absolute path under /home
                result = sandbox.process.exec(f"sudo mkdir -p {settings.sandbox_work_dir} && sudo chown daytona:daytona {settings.sandbox_work_dir}")
                logger.info(f"✅ Created working directory: {settings.sandbox_work_dir}")
            except Exception as e:
            
                logger.info(f"Failed Khatam project (couldn't create {settings.sandbox_work_dir}: {e})")

            # Store sandbox metadata in database
            sandbox_record = await self.sandbox_repo.create(
                project_id=project_id,
                sandbox_id=sandbox.id,
                sandbox_state=sandbox.state or "started",
                resources=resources or {"cpu": 2, "memory": 4, "disk": 20},
            )

            # Update project with sandbox_id
            await self.project_repo.update(
                project_id, {"sandbox_id": sandbox.id}
            )

            await self.db.commit()
            logger.info(f"✅ Sandbox created for project {project_id}: {sandbox.id}")
            return sandbox_record

        except Exception as e:
            logger.error(f"❌ Failed to create sandbox for project {project_id}: {e}")
            # Store error state but don't raise - let frontend handle gracefully
            sandbox_record = await self.sandbox_repo.create(
                project_id=project_id,
                sandbox_id=f"error-{project_id}",
                sandbox_state="error",
            )
            sandbox_record.error_message = str(e)
            await self.db.commit()
            # Return error state record instead of raising
            return sandbox_record

    async def get_sandbox(
        self, project_id: int, user_id: int
    ) -> ProjectSandboxModel:
        """
        Get sandbox for a project.
        
        Args:
            project_id: Project ID
            user_id: User ID for ownership verification
            
        Returns:
            ProjectSandboxModel
            
        Raises:
            ProjectNotFoundError: If project not found
            SandboxNotFoundError: If sandbox not found
        """
        # Verify project exists and user owns it
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        sandbox = await self.sandbox_repo.get_by_project_id(project_id)
        if not sandbox:
            raise SandboxNotFoundError(f"No sandbox found for project {project_id}")

        # Update last accessed time
        await self.sandbox_repo.update_last_accessed(sandbox.sandbox_id)
        await self.db.commit()

        return sandbox

    async def get_sandbox_by_sandbox_id(
        self, sandbox_id: str, user_id: int
    ) -> ProjectSandboxModel:
        """
        Get sandbox by Daytona sandbox ID.
        
        This method allows lookup by sandbox_id instead of project_id,
        useful for backward compatibility with existing frontend routes.
        
        Args:
            sandbox_id: Daytona sandbox ID
            user_id: User ID for ownership verification
            
        Returns:
            ProjectSandboxModel
            
        Raises:
            SandboxNotFoundError: If sandbox not found or user doesn't own it
        """
        sandbox = await self.sandbox_repo.get_by_sandbox_id(sandbox_id)
        if not sandbox:
            raise SandboxNotFoundError(f"Sandbox {sandbox_id} not found")

        # Verify user owns the project
        project = await self.project_repo.get_by_id(sandbox.project_id, user_id)
        if not project:
            raise SandboxNotFoundError(f"Sandbox {sandbox_id} not found")

        # Update last accessed time
        await self.sandbox_repo.update_last_accessed(sandbox_id)
        await self.db.commit()

        return sandbox

    async def get_sandbox_id_cached(self, project_id: int) -> str:
        """
        Get sandbox_id for a project with caching.
        
        This method is optimized for repeated tool calls from LangGraph agents.
        It checks the in-memory cache first, then falls back to DB lookup.
        
        Args:
            project_id: Project ID
            
        Returns:
            Daytona sandbox_id string
            
        Raises:
            SandboxNotFoundError: If no sandbox exists for project
        """
        # Check cache first
        cached_id = _sandbox_cache.get(project_id)
        if cached_id:
            logger.debug(f"Cache hit for project {project_id}: {cached_id}")
            return cached_id
        
        # Cache miss - fetch from database
        logger.debug(f"Cache miss for project {project_id}, fetching from DB")
        sandbox = await self.sandbox_repo.get_by_project_id(project_id)
        
        if not sandbox:
            raise SandboxNotFoundError(f"No sandbox found for project {project_id}")
        
        # Store in cache
        _sandbox_cache.set(project_id, sandbox.sandbox_id)
        logger.info(f"Cached sandbox_id for project {project_id}: {sandbox.sandbox_id}")
        
        return sandbox.sandbox_id

    def invalidate_sandbox_cache(self, project_id: Optional[int] = None) -> None:
        """
        Invalidate sandbox cache.
        
        Call this when a sandbox is deleted or recreated.
        
        Args:
            project_id: Specific project to invalidate, or None for all
        """
        if project_id:
            _sandbox_cache.invalidate(project_id)
            logger.info(f"Invalidated sandbox cache for project {project_id}")
        else:
            _sandbox_cache.invalidate_all()
            logger.info("Invalidated all sandbox cache entries")

    async def start_sandbox(self, project_id: int, user_id: int) -> None:
        """
        Start a stopped sandbox.
        
        Args:
            project_id: Project ID
            user_id: User ID for ownership verification
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        
        sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)
        self.daytona.start_sandbox(sandbox)

        await self.sandbox_repo.update_state(sandbox_record.sandbox_id, "started")
        await self.db.commit()

    async def stop_sandbox(self, project_id: int, user_id: int) -> None:
        """
        Stop a running sandbox.
        
        Args:
            project_id: Project ID
            user_id: User ID for ownership verification
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        
        sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)
        self.daytona.stop_sandbox(sandbox)

        await self.sandbox_repo.update_state(sandbox_record.sandbox_id, "stopped")
        await self.db.commit()

    async def delete_sandbox(self, project_id: int, user_id: int) -> None:
        """
        Delete a sandbox.
        
        Args:
            project_id: Project ID
            user_id: User ID for ownership verification
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        
        # Try to delete from Daytona
        daytona_deleted = False
        try:
            sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)
            self.daytona.delete_sandbox(sandbox)
            daytona_deleted = True
            logger.info(f"✅ Sandbox deleted from Daytona: {sandbox_record.sandbox_id}")
        except Exception as e:
            logger.error(f"❌ Failed to delete sandbox from Daytona: {e}")
            # Mark as pending deletion for retry later
            await self.sandbox_repo.update(sandbox_record.sandbox_id, {
                "sandbox_state": "pending_deletion",
                "error_message": str(e),
            })
            await self.db.commit()
            raise  # Re-raise to indicate failure

        # Only delete from DB if Daytona deletion succeeded
        if daytona_deleted:
            # Clear project's sandbox_id reference FIRST to avoid FK violation
            await self.project_repo.update(project_id, {"sandbox_id": None})
            await self.db.flush()
            
            # Then remove sandbox record from database
            await self.sandbox_repo.delete(sandbox_record.sandbox_id)
            await self.db.commit()
            logger.info(f"✅ Sandbox record deleted from DB: {sandbox_record.sandbox_id}")

    # =========================================================================
    # File System Operations
    # =========================================================================

    async def list_files(
        self, project_id: int, user_id: int, path: str = ""
    ) -> dict:
        """
        List files in sandbox directory.
        
        Args:
            project_id: Project ID
            user_id: User ID
            path: Directory path (relative to workspace)
            
        Returns:
            Dict with path, work_dir, and list of file info dictionaries
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)

        # Build full path using configured work directory
        from app.core.config import get_settings
        settings = get_settings()
        work_dir = settings.sandbox_work_dir
        full_path = f"{work_dir}/{path}".rstrip("/") if path else work_dir

        files = sandbox.fs.list_files(full_path)
        
        return {
            "path": path,
            "work_dir": work_dir,
            "files": [
                {
                    "name": f.name,
                    "is_dir": f.is_dir,
                    "size": f.size,
                    "mode": f.mode,
                    "mod_time": f.mod_time,
                }
                for f in files
            ],
        }

    async def read_file(
        self, project_id: int, user_id: int, path: str
    ) -> str:
        """
        Read file content from sandbox.
        
        Args:
            project_id: Project ID
            user_id: User ID
            path: File path (relative to workspace)
            
        Returns:
            File content as string
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)

        from app.core.config import get_settings; settings = get_settings(); work_dir = settings.sandbox_work_dir
        full_path = f"{work_dir}/{path}" if not path.startswith("/") else path

        content = sandbox.fs.download_file(full_path)
        return content.decode("utf-8")

    async def write_file(
        self, project_id: int, user_id: int, path: str, content: str
    ) -> None:
        """
        Write content to file in sandbox.
        
        Args:
            project_id: Project ID
            user_id: User ID
            path: File path (relative to workspace)
            content: Content to write
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)

        from app.core.config import get_settings
        settings = get_settings()
        work_dir = settings.sandbox_work_dir
        full_path = f"{work_dir}/{path}" if not path.startswith("/") else path

        sandbox.fs.upload_file(content.encode("utf-8"), full_path)

    async def delete_file(
        self, project_id: int, user_id: int, path: str, recursive: bool = False
    ) -> None:
        """
        Delete file from sandbox.
        
        Args:
            project_id: Project ID
            user_id: User ID
            path: File path (relative to workspace)
            recursive: Whether to delete directories recursively
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)

        from app.core.config import get_settings
        settings = get_settings()
        work_dir = settings.sandbox_work_dir
        full_path = f"{work_dir}/{path}" if not path.startswith("/") else path

        sandbox.fs.delete_file(full_path, recursive=recursive)

    async def create_folder(
        self, project_id: int, user_id: int, path: str, mode: str = "755"
    ) -> None:
        """
        Create folder in sandbox.
        
        Args:
            project_id: Project ID
            user_id: User ID
            path: Folder path (relative to workspace)
            mode: Folder permissions (default: 755)
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)

        from app.core.config import get_settings
        settings = get_settings()
        work_dir = settings.sandbox_work_dir
        full_path = f"{work_dir}/{path}" if not path.startswith("/") else path

        sandbox.fs.create_folder(full_path, mode)

    # =========================================================================
    # Process Execution
    # =========================================================================

    async def execute_command(
        self,
        project_id: int,
        user_id: int,
        command: str,
        cwd: Optional[str] = None,
        timeout: Optional[int] = None,
    ) -> dict:
        """
        Execute command in sandbox.
        
        Args:
            project_id: Project ID
            user_id: User ID
            command: Command to execute
            cwd: Working directory (relative to workspace)
            timeout: Timeout in seconds
            
        Returns:
            Dict with exit_code, result, and artifacts
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)

        from app.core.config import get_settings
        settings = get_settings()
        work_dir = settings.sandbox_work_dir
        
        # Build working directory
        exec_cwd = None
        if cwd:
            exec_cwd = f"{work_dir}/{cwd}" if not cwd.startswith("/") else cwd
        else:
            exec_cwd = work_dir

        response = sandbox.process.exec(command, cwd=exec_cwd, timeout=timeout)
        
        return {
            "exit_code": response.exit_code,
            "result": response.result,
            "stdout": response.artifacts.stdout if response.artifacts else response.result,
        }

    async def run_code(
        self,
        project_id: int,
        user_id: int,
        code: str,
        timeout: Optional[int] = None,
    ) -> dict:
        """
        Execute code in sandbox.
        
        Args:
            project_id: Project ID
            user_id: User ID
            code: Code to execute
            timeout: Timeout in seconds
            
        Returns:
            Dict with exit_code, result, and artifacts
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)

        response = sandbox.process.code_run(code, timeout=timeout)
        
        return {
            "exit_code": response.exit_code,
            "result": response.result,
            "stdout": response.artifacts.stdout if response.artifacts else response.result,
        }

    # =========================================================================
    # Sandbox Info
    # =========================================================================

    async def get_sandbox_info(self, project_id: int, user_id: int) -> dict:
        """
        Get detailed sandbox information.
        
        Args:
            project_id: Project ID
            user_id: User ID
            
        Returns:
            Dict with sandbox details
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)
        
        # Refresh sandbox data from API
        sandbox.refresh_data()

        return {
            "id": sandbox.id,
            "name": sandbox.name,
            "state": sandbox.state,
            "cpu": sandbox.cpu,
            "memory": sandbox.memory,
            "disk": sandbox.disk,
            "user_home_dir": sandbox.get_user_home_dir(),
            "labels": sandbox.labels,
            "created_at": sandbox.created_at,
            "updated_at": sandbox.updated_at,
            "auto_stop_interval": sandbox.auto_stop_interval,
        }

    async def get_preview_link(
        self, project_id: int, user_id: int, port: int
    ) -> dict:
        """
        Get preview link for sandbox port.
        
        Args:
            project_id: Project ID
            user_id: User ID
            port: Port number
            
        Returns:
            Dict with url and token
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        sandbox = self.daytona.get_sandbox(sandbox_record.sandbox_id)

        preview = sandbox.get_preview_link(port)
        
        return {
            "url": preview.url,
            "token": preview.token,
        }
