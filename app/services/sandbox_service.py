"""
Daytona sandbox service for business logic.

Provides high-level operations for sandbox management including
file system operations, command execution, and state management.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Dict, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.domain.projects.exceptions import (
    ProjectNotFoundError,
    SandboxNotFoundError,
    LangGraphError,
    LangGraphUnavailableError,
    LangGraphValidationError,
    LangGraphTimeoutError,
)
from app.infrastructure.db.models.project_sandbox import ProjectSandboxModel
from app.repositories.project_repository import ProjectRepository
from app.repositories.sandbox_repository import SandboxRepository
from app.repositories.github_installation_repository import GitHubInstallationRepository
from app.repositories.daytona_repository import DaytonaRepository
from app.services.github_service import GitHubService, GitHubAuthError
from app.services.langgraph_service import LangGraphService

logger = logging.getLogger(__name__)


# =============================================================================
# Constants for ensure_sandbox_running()
# =============================================================================

SANDBOX_STATE_CACHE_TTL = 30  # seconds - trust DB state for this long
CIRCUIT_BREAKER_THRESHOLD = 3  # failures before tripping (simple counter, not rolling window)
CIRCUIT_BREAKER_COOLDOWN = 600  # 10 minutes - after threshold, wait this long before retry
SANDBOX_START_TIMEOUT = 300  # 5 minutes hard cap for sandbox start
LOCK_TTL = 900  # 15 minutes for lock cleanup


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Ensure a datetime is timezone-aware (UTC).
    
    asyncpg returns offset-naive datetimes from PostgreSQL timestamptz columns.
    This helper attaches UTC tzinfo so subtraction with datetime.now(timezone.utc) works.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


# =============================================================================
# Sandbox ID Cache (Class-level, shared across instances)
# =============================================================================

class _SandboxCacheEntry:
    """Cache entry with TTL tracking (used by in-memory fallback)."""
    
    def __init__(self, sandbox_id: str, ttl_seconds: int = 30):
        self.sandbox_id = sandbox_id
        self.expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
    
    def is_expired(self) -> bool:
        return datetime.now(timezone.utc) > self.expires_at


class _SandboxCache:
    """
    TTL cache for project_id → sandbox_id mappings.
    
    Uses Redis when REDIS_URL is configured (multi-worker safe),
    falls back to process-local dict when Redis is unavailable.
    
    Reduces DB lookups during repeated tool calls from LangGraph agents.
    Thread-safe for use in async FastAPI context.
    """
    
    _REDIS_KEY_PREFIX = "krum:sandbox_cache:"
    
    def __init__(self, ttl_seconds: int = SANDBOX_STATE_CACHE_TTL):
        self._ttl_seconds = ttl_seconds
        self._redis = None
        self._redis_available = False
        
        # In-memory fallback
        self._cache: Dict[int, _SandboxCacheEntry] = {}
        self._lock = Lock()
        
        # Try to connect to Redis
        self._init_redis()
    
    def _init_redis(self) -> None:
        """Attempt to connect to Redis. Falls back to in-memory on failure."""
        redis_url = get_settings().redis_url
        if not redis_url:
            logger.info("REDIS_URL not configured — using in-memory sandbox cache (single-worker only)")
            return
        
        try:
            import redis
            self._redis = redis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=3,
                socket_timeout=2,
                retry_on_timeout=True,
            )
            self._redis.ping()
            self._redis_available = True
            logger.info("Sandbox cache: Redis connected — multi-worker cache active")
        except Exception as exc:
            logger.warning("Redis unavailable (%s), falling back to in-memory sandbox cache", exc)
            self._redis = None
            self._redis_available = False
    
    def _redis_key(self, project_id: int) -> str:
        return f"{self._REDIS_KEY_PREFIX}{project_id}"
    
    def get(self, project_id: int) -> Optional[str]:
        """Get cached sandbox_id, returns None if not found or expired."""
        if self._redis_available:
            try:
                val = self._redis.get(self._redis_key(project_id))
                return val  # None if expired/missing (Redis TTL handles expiry)
            except Exception as exc:
                logger.warning("Redis GET failed (%s), falling back to memory", exc)
        
        # In-memory fallback
        with self._lock:
            entry = self._cache.get(project_id)
            if entry and not entry.is_expired():
                return entry.sandbox_id
            elif entry:
                del self._cache[project_id]
            return None
    
    def set(self, project_id: int, sandbox_id: str) -> None:
        """Cache a sandbox_id for a project."""
        if self._redis_available:
            try:
                self._redis.setex(self._redis_key(project_id), self._ttl_seconds, sandbox_id)
                return
            except Exception as exc:
                logger.warning("Redis SET failed (%s), falling back to memory", exc)
        
        with self._lock:
            self._cache[project_id] = _SandboxCacheEntry(sandbox_id, self._ttl_seconds)
    
    def invalidate(self, project_id: int) -> None:
        """Invalidate cache entry for a project."""
        if self._redis_available:
            try:
                self._redis.delete(self._redis_key(project_id))
            except Exception as exc:
                logger.warning("Redis DELETE failed (%s)", exc)
        
        # Always clear in-memory too (may have stale fallback entry)
        with self._lock:
            self._cache.pop(project_id, None)
    
    def invalidate_all(self) -> None:
        """Clear entire cache."""
        if self._redis_available:
            try:
                keys = self._redis.keys(f"{self._REDIS_KEY_PREFIX}*")
                if keys:
                    self._redis.delete(*keys)
            except Exception as exc:
                logger.warning("Redis bulk DELETE failed (%s)", exc)
        
        with self._lock:
            self._cache.clear()
    
    def get_stats(self) -> dict:
        """Get cache statistics."""
        stats: dict = {"ttl_seconds": self._ttl_seconds, "backend": "redis" if self._redis_available else "memory"}
        
        if self._redis_available:
            try:
                keys = self._redis.keys(f"{self._REDIS_KEY_PREFIX}*")
                stats["total_entries"] = len(keys)
                stats["valid_entries"] = len(keys)  # Redis auto-expires
                stats["expired_entries"] = 0
                return stats
            except Exception as exc:
                logger.warning("Redis KEYS failed (%s), reporting memory stats", exc)
        
        with self._lock:
            valid = sum(1 for e in self._cache.values() if not e.is_expired())
            stats["total_entries"] = len(self._cache)
            stats["valid_entries"] = valid
            stats["expired_entries"] = len(self._cache) - valid
        return stats


# Global cache instance (shared across all SandboxService instances)
_sandbox_cache = _SandboxCache(ttl_seconds=SANDBOX_STATE_CACHE_TTL)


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
        now = datetime.now(timezone.utc)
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
            logger.debug("Cleaned up lock for project %s", pid)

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
        self.github_install_repo = GitHubInstallationRepository(db)
        self.daytona_repo = DaytonaRepository()
        self.github_service = GitHubService()
        self.langgraph_service = LangGraphService()

    async def create_sandbox_for_project(
        self,
        project_id: int,
        user_id: int,
        resources: Optional[dict] = None,
        instruction: Optional[str] = None,
    ) -> ProjectSandboxModel:
        """
        Create a new sandbox for a project and trigger LangGraph execution.
        
        Args:
            project_id: Project ID
            user_id: User ID for ownership verification
            resources: Optional resource config (cpu, memory, disk)
            instruction: Optional task instruction for the agent (defaults to project name)
            
        Returns:
            Created ProjectSandboxModel
            
        Raises:
            ProjectNotFoundError: If project not found or user doesn't own it
            LangGraphError: If agent handoff fails (sandbox destroyed, status set to failed)
        """
        # Verify project exists and user owns it
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        # Check if sandbox already exists
        existing = await self.sandbox_repo.get_by_project_id(project_id)
        if existing:
            logger.info("Sandbox already exists for project %s", project_id)
            return existing

        try:
            # Get GitHub installation token if user has connected GitHub
            github_token = None
            env_vars = {}
            try:
                installations = await self.github_install_repo.get_active_by_user_id(user_id)
                if installations:
                    # Use the most recent installation
                    installation = installations[0]
                    github_token = await self.github_service.get_installation_token(
                        installation.installation_id
                    )
                    env_vars["GITHUB_TOKEN"] = github_token
                    logger.info(
                        "GitHub token injected for user %s (installation %s)",
                        user_id,
                        installation.installation_id,
                    )
                else:
                    logger.info(
                        "No GitHub installation found for user %s - sandbox will not have GitHub access",
                        user_id,
                    )
            except GitHubAuthError as e:
                logger.warning(
                    "Failed to get GitHub token for user %s: %s - continuing without GitHub",
                    user_id,
                    e,
                )
            except Exception as e:
                logger.warning(
                    "Error retrieving GitHub token for user %s: %s - continuing without GitHub",
                    user_id,
                    e,
                )
            
            # Create sandbox in Daytona using async repository
            sandbox = await self.daytona_repo.create_sandbox(
                project_id=project_id,
                resources=resources,
                timeout=30,  # Reduced from 90s to fail faster
                env_vars=env_vars,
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
                        logger.info("Created working directory: %s", settings.sandbox_work_dir)
                        break
                    else:
                        raise Exception(f"mkdir failed with exit code {result['exit_code']}: {result['result']}")
                except Exception as e:
                    if attempt < max_retries - 1:
                        logger.warning("Attempt %d/%d failed to create %s: %s", attempt + 1, max_retries, settings.sandbox_work_dir, e)
                        await asyncio.sleep(retry_delay)  # Use asyncio.sleep, not time.sleep
                    else:
                        logger.error("Failed to create working directory after %d attempts: %s", max_retries, e)
                        # Delete the sandbox since directory creation failed
                        try:
                            await self.daytona_repo.delete_sandbox(sandbox)
                            logger.info("Cleaned up sandbox %s due to directory creation failure", sandbox.id)
                        except:
                            pass
                        raise Exception(f"Failed to create working directory: {e}")

            # ===== Auto-Clone Selected Repository =====
            # If project has a selected GitHub repository, automatically clone it
            if project.github_owner and project.github_repo_name:
                await self._auto_clone_repository(
                    sandbox=sandbox,
                    project=project,
                    project_id=project_id,
                )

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
            logger.info("Sandbox created for project %s: %s", project_id, sandbox.id)
            
            # ===== Phase 4: Agent Handoff with LangGraph Trigger =====
            # After sandbox is successfully created and token is injected,
            # trigger the programmer agent execution on LangGraph.
            # First, validate that project has a thread_id BEFORE proceeding with LangGraph
            thread_id = project.latest_thread_id
            if not thread_id:
                # Clean up the orphaned sandbox before raising
                try:
                    await self.daytona_repo.delete_sandbox(sandbox)
                except Exception as cleanup_error:
                    logger.warning("Failed to cleanup sandbox %s: %s", sandbox.id, cleanup_error)

                error_message = (
                    f"Project {project_id} has no thread_id; cannot trigger agent execution"
                )
                await self.sandbox_repo.update(
                    sandbox.id,
                    {"sandbox_state": "failed", "error_message": error_message},
                )
                await self.db.commit()
                raise ProjectNotFoundError(
                    error_message
                )
            
            try:
                # Use provided instruction or default to project name
                effective_instruction = instruction or project.name or f"Implementation for project {project_id}"
                
                logger.info(
                    "Triggering LangGraph agent for project %s, sandbox %s, thread %s",
                    project_id, sandbox.id, thread_id,
                )
                
                # Hand off to agent with execution context only (WHAT to do).
                # The agent will autonomously decide:
                # - Which branch to work on
                # - How to structure and execute the work
                # - When and how to commit/push results
                # This preserves User → Agent → System architecture where:
                # User specifies intent, Agent decides execution strategy,
                # Backend provides infrastructure only.
                await self.langgraph_service.trigger_programmer_run(
                    project_id=str(project_id),
                    sandbox_id=sandbox.id,
                    instruction=effective_instruction,
                    thread_id=thread_id,
                    user_id=str(user_id),
                )
                
                # Update sandbox status to "queued" (waiting for agent to start executing)
                await self.sandbox_repo.update(
                    sandbox.id,
                    {"sandbox_state": "queued"},
                )
                await self.db.commit()
                logger.info("LangGraph handoff successful for sandbox %s", sandbox.id)
                
            except (LangGraphUnavailableError, LangGraphTimeoutError) as e:
                # Transient failure: destroy sandbox and mark as failed
                logger.error(
                    "LangGraph service unavailable for sandbox %s: %s. Cleaning up...",
                    sandbox.id, e,
                )
                try:
                    await self.daytona_repo.delete_sandbox(sandbox)
                except Exception as cleanup_error:
                    logger.warning("Failed to cleanup sandbox %s: %s", sandbox.id, cleanup_error)
                
                # Mark sandbox as failed
                await self.sandbox_repo.update(
                    sandbox.id,
                    {"sandbox_state": "failed", "error_message": str(e)},
                )
                await self.db.commit()
                
                # Return user-friendly error
                raise LangGraphUnavailableError(
                    "Agent service temporarily unavailable. Please retry in 30 seconds."
                ) from e
            
            except LangGraphValidationError as e:
                # Programming error: destroy sandbox
                logger.error(
                    "LangGraph validation error for sandbox %s: %s. Cleaning up...",
                    sandbox.id, e,
                )
                try:
                    await self.daytona_repo.delete_sandbox(sandbox)
                except Exception as cleanup_error:
                    logger.warning("Failed to cleanup sandbox %s: %s", sandbox.id, cleanup_error)
                
                # Mark sandbox as failed
                await self.sandbox_repo.update(
                    sandbox.id,
                    {"sandbox_state": "failed", "error_message": str(e)},
                )
                await self.db.commit()
                raise
            
            except LangGraphError as e:
                # Other LangGraph error: destroy sandbox
                logger.error(
                    "LangGraph error for sandbox %s: %s. Cleaning up...",
                    sandbox.id, e,
                )
                try:
                    await self.daytona_repo.delete_sandbox(sandbox)
                except Exception as cleanup_error:
                    logger.warning("Failed to cleanup sandbox %s: %s", sandbox.id, cleanup_error)
                
                # Mark sandbox as failed
                await self.sandbox_repo.update(
                    sandbox.id,
                    {"sandbox_state": "failed", "error_message": str(e)},
                )
                await self.db.commit()
                raise
            
            return sandbox_record

        except ProjectNotFoundError:
            raise
        except Exception as e:
            logger.error("Failed to create sandbox for project %s: %s", project_id, e)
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
            logger.debug("Cache hit for project %s: %s", project_id, cached_id)
            return cached_id
        
        # Cache miss - fetch from database
        logger.debug("Cache miss for project %s, fetching from DB", project_id)
        sandbox = await self.sandbox_repo.get_by_project_id(project_id)
        
        if not sandbox:
            raise SandboxNotFoundError(f"No sandbox found for project {project_id}")
        
        # Store in cache
        _sandbox_cache.set(project_id, sandbox.sandbox_id)
        logger.info("Cached sandbox_id for project %s: %s", project_id, sandbox.sandbox_id)
        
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
            logger.info("Invalidated sandbox cache for project %s", project_id)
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
                    datetime.now(timezone.utc) - _ensure_utc(sandbox_record.state_checked_at)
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
                        datetime.now(timezone.utc) - _ensure_utc(sandbox_record.state_checked_at)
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
                    logger.info("Sandbox %s is now running", sandbox_record.sandbox_id)
                    return sandbox_record
                except Exception as e:
                    logger.error("Failed to start sandbox: %s", e)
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
            logger.error("Sandbox start timeout: %s", e)
            raise
        except Exception as e:
            logger.error("Sandbox start failed: %s", e)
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
            datetime.now(timezone.utc) - _ensure_utc(sandbox_record.last_failure_at)
        ).total_seconds()

        # Still in cooldown period
        if time_since_failure < CIRCUIT_BREAKER_COOLDOWN:
            logger.warning(
                "Circuit breaker active for sandbox %s (%d failures)",
                sandbox_record.sandbox_id,
                sandbox_record.failure_count,
            )
            return True

        # Cooldown expired, reset
        logger.info(
            "Circuit breaker cooldown expired for sandbox %s",
            sandbox_record.sandbox_id,
        )
        await self.sandbox_repo.reset_failure_count(sandbox_record.sandbox_id)
        await self.db.commit()
        return False

    def _normalize_state(self, daytona_state) -> str:
        """
        Normalize Daytona state to canonical DB state.
        
        Daytona uses: started, stopped, starting, etc. (SandboxState enum in SDK v0.148+)
        We normalize to: running, stopped, starting, error
        """
        if not daytona_state:
            return "unknown"

        # Handle SandboxState enum from Daytona SDK v0.148+
        state = daytona_state.value if hasattr(daytona_state, 'value') else str(daytona_state)
        state = state.lower()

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
            logger.warning("Unknown Daytona state: %s", daytona_state)
            return state

    async def _auto_clone_repository(
        self,
        sandbox,
        project,
        project_id: int,
    ) -> None:
        """
        Automatically clone the project's selected GitHub repository into the sandbox.
        
        This method is called after the sandbox working directory is created but before
        the agent handoff. It enables deterministic repo selection at project creation time
        rather than relying on the agent to parse the instruction text.
        
        Args:
            sandbox: Daytona sandbox object
            project: ProjectModel with github_owner and github_repo_name set
            project_id: Project ID for logging
            
        Note:
            - If clone fails, logs a warning but does NOT fail sandbox creation
            - Allows graceful degradation: agent can still work with empty directory
            - Enables agent to override via instructions if needed
        """
        if not project.github_owner or not project.github_repo_name:
            return  # Both must be set; validation enforced at schema level
        
        try:
            import shlex
            from app.core.config import get_settings
            settings = get_settings()
            
            # Escape values to prevent shell injection attacks
            safe_work_dir = shlex.quote(settings.sandbox_work_dir)
            repo_url = f"https://github.com/{project.github_owner}/{project.github_repo_name}"
            safe_repo_url = shlex.quote(repo_url)
            
            clone_command = f"cd {safe_work_dir} && git clone {safe_repo_url} . --depth 1"
            
            logger.info(
                "Auto-cloning repository %s/%s into sandbox %s",
                project.github_owner,
                project.github_repo_name,
                sandbox.id,
            )
            
            result = await self.daytona_repo.execute_command(
                sandbox,
                clone_command,
                timeout=60,  # 60 seconds for clone timeout
            )
            
            if result["exit_code"] == 0:
                logger.info(
                    "Successfully cloned %s/%s into sandbox %s",
                    project.github_owner,
                    project.github_repo_name,
                    sandbox.id,
                )
            else:
                # Clone failed - log error but don't fail sandbox creation
                error_msg = result.get("result", "Unknown error")
                logger.warning(
                    "Failed to clone %s/%s into sandbox %s (exit code %d): %s",
                    project.github_owner,
                    project.github_repo_name,
                    sandbox.id,
                    result["exit_code"],
                    error_msg,
                )
                # Continue gracefully - agent can still work or override
                
        except asyncio.TimeoutError:
            logger.warning(
                "Clone timeout for %s/%s in sandbox %s",
                project.github_owner,
                project.github_repo_name,
                sandbox.id,
            )
            # Continue gracefully - agent can still work
            
        except Exception as e:
            logger.warning(
                "Unexpected error auto-cloning %s/%s into sandbox %s: %s",
                project.github_owner,
                project.github_repo_name,
                sandbox.id,
                e,
            )
            # Continue gracefully - agent can still work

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
        raw_state = sandbox.state
        current_state = (raw_state.value if hasattr(raw_state, 'value') else str(raw_state or '')).lower()
        
        # Skip if already running or starting
        if current_state in ["running", "started", "starting"]:
            logger.info("Sandbox %s already %s, skipping start", sandbox_record.sandbox_id, current_state)
            return
        
        # Only start if stopped/idle/archived
        if current_state in ["stopped", "idle", "archived"]:
            logger.info("Starting sandbox %s (current state: %s)", sandbox_record.sandbox_id, current_state)
            await self.daytona_repo.start_sandbox(sandbox)
            # Write 'running' not 'started' for cache consistency
            await self.sandbox_repo.update_state(sandbox_record.sandbox_id, "running")
            await self.db.commit()
        else:
            logger.warning("Unexpected sandbox state '%s' for %s", current_state, sandbox_record.sandbox_id)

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
            logger.info("Sandbox deleted from Daytona: %s", sandbox_record.sandbox_id)
        except Exception as e:
            logger.error("Failed to delete sandbox from Daytona: %s", e)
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
            logger.info("Sandbox record deleted from DB: %s", sandbox_record.sandbox_id)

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
            "state": sandbox.state.value if hasattr(sandbox.state, 'value') else str(sandbox.state),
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
