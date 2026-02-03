"""
Daytona sandbox service for business logic.

Provides high-level operations for sandbox management including
file system operations, command execution, and state management.
"""

import asyncio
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
from app.repositories.daytona_repository import DaytonaRepository

logger = logging.getLogger(__name__)


# =============================================================================
# Constants for ensure_sandbox_running()
# =============================================================================

SANDBOX_STATE_CACHE_TTL = 30  # seconds - trust DB state for this long
CIRCUIT_BREAKER_THRESHOLD = 3  # failures before tripping (simple counter, not rolling window)
CIRCUIT_BREAKER_COOLDOWN = 600  # 10 minutes - after threshold, wait this long before retry
SANDBOX_START_TIMEOUT = 300  # 5 minutes hard cap for sandbox start
LOCK_TTL = 900  # 15 minutes for lock cleanup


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


# =============================================================================
# Per-Project Async Locks for ensure_sandbox_running()
# =============================================================================

_start_locks: Dict[int, asyncio.Lock] = {}
_lock_metadata: Dict[int, datetime] = {}
_locks_lock = asyncio.Lock()


async def _get_start_lock(project_id: int) -> asyncio.Lock:
    """
    Get or create an async lock for a specific project.
    
    Includes TTL-based cleanup to prevent memory leaks.
    """
    async with _locks_lock:
        # Cleanup old locks
        now = datetime.utcnow()
        to_remove = [
            pid
            for pid, last_used in _lock_metadata.items()
            if (now - last_used).total_seconds() > LOCK_TTL
            and pid in _start_locks
            and not _start_locks[pid].locked()
        ]
        for pid in to_remove:
            del _start_locks[pid]
            del _lock_metadata[pid]
            logger.debug(f"Cleaned up lock for project {pid}")

        # Get or create lock
        if project_id not in _start_locks:
            _start_locks[project_id] = asyncio.Lock()

        _lock_metadata[project_id] = now
        return _start_locks[project_id]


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
        self.daytona_repo = DaytonaRepository()

    @property
    def daytona(self) -> DaytonaClient:
        """Lazy-load Daytona client (for backwards compatibility)."""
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
            # Create sandbox in Daytona using async repository
            sandbox = await self.daytona_repo.create_sandbox(
                project_id=project_id,
                resources=resources,
                timeout=30,  # Reduced from 90s to fail faster
            )

            # Create working directory in sandbox with async retry logic
            from app.core.config import get_settings
            settings = get_settings()
            max_retries = 3
            retry_delay = 1
            
            for attempt in range(max_retries):
                try:
                    result = await self.daytona_repo.execute_command(
                        sandbox,
                        f"sudo mkdir -p {settings.sandbox_work_dir} && sudo chown daytona:daytona {settings.sandbox_work_dir}",
                        timeout=10
                    )
                    if result["exit_code"] == 0:
                        logger.info(f"✅ Created working directory: {settings.sandbox_work_dir}")
                        break
                    else:
                        raise Exception(f"mkdir failed with exit code {result['exit_code']}: {result['result']}")
                except Exception as e:
                    if attempt < max_retries - 1:
                        logger.warning(f"⚠️ Attempt {attempt + 1}/{max_retries} failed to create {settings.sandbox_work_dir}: {e}")
                        await asyncio.sleep(retry_delay)  # Use asyncio.sleep, not time.sleep
                    else:
                        logger.error(f"❌ Failed to create working directory after {max_retries} attempts: {e}")
                        # Delete the sandbox since directory creation failed
                        try:
                            await self.daytona_repo.delete_sandbox(sandbox)
                            logger.info(f"Cleaned up sandbox {sandbox.id} due to directory creation failure")
                        except:
                            pass
                        raise Exception(f"Failed to create working directory: {e}")

            # Store sandbox metadata in database (normalize state to 'running')
            normalized_state = self._normalize_state(sandbox.state) if sandbox.state else "running"
            sandbox_record = await self.sandbox_repo.create(
                project_id=project_id,
                sandbox_id=sandbox.id,
                sandbox_state=normalized_state,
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

    # =========================================================================
    # Auto-Start: ensure_sandbox_running() - Core Method
    # =========================================================================

    async def ensure_sandbox_running(
        self, project_id: int, user_id: int
    ) -> ProjectSandboxModel:
        """
        Ensure sandbox is running, auto-starting if needed.
        
        Uses DB-cached state with 30s TTL to avoid unnecessary Daytona API calls.
        Hot path (sandbox already running): 0 Daytona API calls.
        
        Note: Return value is the DB record BEFORE final state update (for performance).
        If you need authoritative state, refetch after this call.
        
        Thread-safe with per-project async locks to prevent duplicate starts.
        Includes circuit breaker to prevent retry loops on persistent failures.
        
        Args:
            project_id: Project ID
            user_id: User ID for ownership verification
            
        Returns:
            ProjectSandboxModel (guaranteed to be in running state)
            
        Raises:
            SandboxNotFoundError: If sandbox doesn't exist
            SandboxUnhealthyError: If circuit breaker is tripped
            TimeoutError: If sandbox doesn't start within timeout
        """
        # 1. Get DB record
        sandbox_record = await self.get_sandbox(project_id, user_id)

        # 2. Fast path: Trust recent DB state
        if sandbox_record.sandbox_state == "running":
            if sandbox_record.state_checked_at:
                age = (
                    datetime.utcnow() - sandbox_record.state_checked_at
                ).total_seconds()
                if age < SANDBOX_STATE_CACHE_TTL:
                    logger.debug(
                        f"✅ Cached state valid (age: {age:.1f}s) - 0 API calls"
                    )
                    return sandbox_record

        # 3. Circuit breaker check
        if await self._is_circuit_broken(sandbox_record):
            from app.domain.projects.exceptions import SandboxUnhealthyError

            raise SandboxUnhealthyError(
                f"Sandbox failed to start {sandbox_record.failure_count} times. "
                f"Please retry manually or contact support."
            )

        # 4. Slow path: Acquire lock and verify/start
        lock = await _get_start_lock(project_id)
        async with lock:
            # 5. Double-check after acquiring lock
            await self.db.refresh(sandbox_record)
            if sandbox_record.sandbox_state == "running":
                if sandbox_record.state_checked_at:
                    age = (
                        datetime.utcnow() - sandbox_record.state_checked_at
                    ).total_seconds()
                    if age < SANDBOX_STATE_CACHE_TTL:
                        logger.debug("Lock acquired but another request already started it")
                        return sandbox_record

            # 6. Check actual Daytona state (non-blocking)
            sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)
            current_state = self._normalize_state(sandbox.state)

            if current_state == "running":
                await self.sandbox_repo.update_state_cache(
                    sandbox_record.sandbox_id, "running"
                )
                await self.db.commit()
                return sandbox_record

            if current_state == "starting":
                logger.info(
                    f"⏳ Sandbox {sandbox_record.sandbox_id} is starting, waiting..."
                )
                await self._wait_for_sandbox_ready(sandbox)
                await self.sandbox_repo.update_state_cache(
                    sandbox_record.sandbox_id, "running"
                )
                await self.sandbox_repo.reset_failure_count(
                    sandbox_record.sandbox_id
                )
                await self.db.commit()
                return sandbox_record

            if current_state in ["stopped", "idle", "archived"]:
                logger.info(
                    f"🚀 Auto-starting sandbox {sandbox_record.sandbox_id} "
                    f"(state: {current_state})"
                )
                try:
                    await self.daytona_repo.start_sandbox(sandbox)
                    await self.sandbox_repo.update_state_cache(
                        sandbox_record.sandbox_id, "starting"
                    )
                    await self.db.commit()

                    # Wait for it to become ready
                    await self._wait_for_sandbox_ready(sandbox)
                    await self.sandbox_repo.update_state_cache(
                        sandbox_record.sandbox_id, "running"
                    )
                    await self.sandbox_repo.reset_failure_count(
                        sandbox_record.sandbox_id
                    )
                    await self.db.commit()
                    logger.info(f"✅ Sandbox {sandbox_record.sandbox_id} is now running")
                    return sandbox_record
                except Exception as e:
                    logger.error(f"❌ Failed to start sandbox: {e}")
                    await self.sandbox_repo.increment_failure_count(
                        sandbox_record.sandbox_id
                    )
                    await self.db.commit()
                    raise

            # Unexpected state
            raise Exception(
                f"Unexpected sandbox state: {current_state} (raw: {sandbox.state})"
            )

    async def _wait_for_sandbox_ready(self, sandbox) -> None:
        """
        Wait for sandbox to reach 'running' state using Daytona SDK's built-in wait.
        
        Uses SDK's wait_for_sandbox_start() which is more reliable than custom polling.
        """
        try:
            await self.daytona_repo.wait_for_sandbox_start(
                sandbox, timeout=SANDBOX_START_TIMEOUT
            )
        except TimeoutError as e:
            logger.error(f"Sandbox start timeout: {e}")
            raise
        except Exception as e:
            logger.error(f"Sandbox start failed: {e}")
            raise TimeoutError(f"Sandbox did not start: {e}")

    async def _is_circuit_broken(
        self, sandbox_record: ProjectSandboxModel
    ) -> bool:
        """Check if circuit breaker is tripped."""
        if sandbox_record.failure_count < CIRCUIT_BREAKER_THRESHOLD:
            return False

        if not sandbox_record.last_failure_at:
            return False

        time_since_failure = (
            datetime.utcnow() - sandbox_record.last_failure_at
        ).total_seconds()

        # Still in cooldown period
        if time_since_failure < CIRCUIT_BREAKER_COOLDOWN:
            logger.warning(
                f"🔴 Circuit breaker active for sandbox {sandbox_record.sandbox_id} "
                f"({sandbox_record.failure_count} failures)"
            )
            return True

        # Cooldown expired, reset
        logger.info(
            f"🔄 Circuit breaker cooldown expired for sandbox {sandbox_record.sandbox_id}"
        )
        await self.sandbox_repo.reset_failure_count(sandbox_record.sandbox_id)
        await self.db.commit()
        return False

    def _normalize_state(self, daytona_state: Optional[str]) -> str:
        """
        Normalize Daytona state to canonical DB state.
        
        Daytona uses: started, stopped, starting, etc.
        We normalize to: running, stopped, starting, error
        """
        if not daytona_state:
            return "unknown"

        state = daytona_state.lower()

        # Map Daytona states to canonical states
        if state in ["started", "running"]:
            return "running"
        elif state in ["stopped", "idle", "archived"]:
            return "stopped"
        elif state == "starting":
            return "starting"
        elif state in ["error", "failed"]:
            return "error"
        else:
            logger.warning(f"Unknown Daytona state: {daytona_state}")
            return state

    async def start_sandbox(self, project_id: int, user_id: int) -> None:
        """
        Start a stopped sandbox.
        
        Handles concurrent start requests by checking current state.
        
        Args:
            project_id: Project ID
            user_id: User ID for ownership verification
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        
        # Check current state to avoid duplicate start requests
        sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)
        current_state = (sandbox.state or "").lower()
        
        # Skip if already running or starting
        if current_state in ["running", "started", "starting"]:
            logger.info(f"Sandbox {sandbox_record.sandbox_id} already {current_state}, skipping start")
            return
        
        # Only start if stopped/idle/archived
        if current_state in ["stopped", "idle", "archived"]:
            logger.info(f"🚀 Starting sandbox {sandbox_record.sandbox_id} (current state: {current_state})")
            await self.daytona_repo.start_sandbox(sandbox)
            # Write 'running' not 'started' for cache consistency
            await self.sandbox_repo.update_state(sandbox_record.sandbox_id, "running")
            await self.db.commit()
        else:
            logger.warning(f"Unexpected sandbox state '{current_state}' for {sandbox_record.sandbox_id}")

    async def stop_sandbox(self, project_id: int, user_id: int) -> None:
        """
        Stop a running sandbox.
        
        Args:
            project_id: Project ID
            user_id: User ID for ownership verification
        """
        sandbox_record = await self.get_sandbox(project_id, user_id)
        
        sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)
        await self.daytona_repo.stop_sandbox(sandbox)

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
            sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)
            await self.daytona_repo.delete_sandbox(sandbox)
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
        
        Automatically ensures sandbox is running before operation.
        
        Args:
            project_id: Project ID
            user_id: User ID
            path: Directory path (relative to workspace)
            
        Returns:
            Dict with path, work_dir, and list of file info dictionaries
        """
        sandbox_record = await self.ensure_sandbox_running(project_id, user_id)
        sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)

        # Build full path using configured work directory
        from app.core.config import get_settings
        settings = get_settings()
        work_dir = settings.sandbox_work_dir
        full_path = f"{work_dir}/{path}".rstrip("/") if path else work_dir

        files = await self.daytona_repo.list_files(sandbox, full_path)
        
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
        
        Automatically ensures sandbox is running before operation.
        
        Args:
            project_id: Project ID
            user_id: User ID
            path: File path (relative to workspace)
            
        Returns:
            File content as string
        """
        sandbox_record = await self.ensure_sandbox_running(project_id, user_id)
        sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)

        from app.core.config import get_settings; settings = get_settings(); work_dir = settings.sandbox_work_dir
        full_path = f"{work_dir}/{path}" if not path.startswith("/") else path

        content = await self.daytona_repo.download_file(sandbox, full_path)
        return content.decode("utf-8")

    async def write_file(
        self, project_id: int, user_id: int, path: str, content: str
    ) -> None:
        """
        Write content to file in sandbox.
        
        Automatically ensures sandbox is running before operation.
        
        Args:
            project_id: Project ID
            user_id: User ID
            path: File path (relative to workspace)
            content: Content to write
        """
        sandbox_record = await self.ensure_sandbox_running(project_id, user_id)
        sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)

        from app.core.config import get_settings
        settings = get_settings()
        work_dir = settings.sandbox_work_dir
        full_path = f"{work_dir}/{path}" if not path.startswith("/") else path

        await self.daytona_repo.upload_file(sandbox, content.encode("utf-8"), full_path)

    async def delete_file(
        self, project_id: int, user_id: int, path: str, recursive: bool = False
    ) -> None:
        """
        Delete file from sandbox.
        
        Automatically ensures sandbox is running before operation.
        
        Args:
            project_id: Project ID
            user_id: User ID
            path: File path (relative to workspace)
            recursive: Whether to delete directories recursively
        """
        sandbox_record = await self.ensure_sandbox_running(project_id, user_id)
        sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)

        from app.core.config import get_settings
        settings = get_settings()
        work_dir = settings.sandbox_work_dir
        full_path = f"{work_dir}/{path}" if not path.startswith("/") else path

        await self.daytona_repo.delete_file(sandbox, full_path, recursive=recursive)

    async def create_folder(
        self, project_id: int, user_id: int, path: str, mode: str = "755"
    ) -> None:
        """
        Create folder in sandbox.
        
        Automatically ensures sandbox is running before operation.
        
        Args:
            project_id: Project ID
            user_id: User ID
            path: Folder path (relative to workspace)
            mode: Folder permissions (default: 755)
        """
        sandbox_record = await self.ensure_sandbox_running(project_id, user_id)
        sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)

        from app.core.config import get_settings
        settings = get_settings()
        work_dir = settings.sandbox_work_dir
        full_path = f"{work_dir}/{path}" if not path.startswith("/") else path

        await self.daytona_repo.create_folder(sandbox, full_path, mode)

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
        
        Automatically ensures sandbox is running before operation.
        
        Args:
            project_id: Project ID
            user_id: User ID
            command: Command to execute
            cwd: Working directory (relative to workspace)
            timeout: Timeout in seconds
            
        Returns:
            Dict with exit_code, result, and artifacts
        """
        sandbox_record = await self.ensure_sandbox_running(project_id, user_id)
        sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)

        from app.core.config import get_settings
        settings = get_settings()
        work_dir = settings.sandbox_work_dir
        
        # Build working directory
        exec_cwd = None
        if cwd:
            exec_cwd = f"{work_dir}/{cwd}" if not cwd.startswith("/") else cwd
        else:
            exec_cwd = work_dir

        return await self.daytona_repo.execute_command(
            sandbox, command, cwd=exec_cwd, timeout=timeout
        )

    async def run_code(
        self,
        project_id: int,
        user_id: int,
        code: str,
        timeout: Optional[int] = None,
    ) -> dict:
        """
        Execute code in sandbox.
        
        Automatically ensures sandbox is running before operation.
        
        Args:
            project_id: Project ID
            user_id: User ID
            code: Code to execute
            timeout: Timeout in seconds
            
        Returns:
            Dict with exit_code, result, and artifacts
        """
        sandbox_record = await self.ensure_sandbox_running(project_id, user_id)
        sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)

        return await self.daytona_repo.run_code(sandbox, code, timeout=timeout)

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
        sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)
        
        # Refresh sandbox data from API (async)
        await self.daytona_repo.refresh_sandbox_data(sandbox)
        
        # Get user home dir (async)
        user_home_dir = await self.daytona_repo.get_user_home_dir(sandbox)

        return {
            "id": sandbox.id,
            "name": sandbox.name,
            "state": sandbox.state,
            "cpu": sandbox.cpu,
            "memory": sandbox.memory,
            "disk": sandbox.disk,
            "user_home_dir": user_home_dir,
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
        
        Automatically ensures sandbox is running before operation.
        
        Args:
            project_id: Project ID
            user_id: User ID
            port: Port number
            
        Returns:
            Dict with url and token
        """
        sandbox_record = await self.ensure_sandbox_running(project_id, user_id)
        sandbox = await self.daytona_repo.get_sandbox(sandbox_record.sandbox_id)

        return await self.daytona_repo.get_preview_link(sandbox, port)
