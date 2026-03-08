"""
Service tests for SandboxService – cache, circuit breaker, and ensure_sandbox_running.

These tests cover the logic paths most critical to agent tool reliability.
We test at the SERVICE level: real SandboxService instances with mocked repos.

Key design decisions in the production code that we protect:
1. get_sandbox_id_cached() uses a MODULE-LEVEL global cache (_sandbox_cache).
   Cache hit avoids DB round-trip entirely.
2. _is_circuit_broken() gates ensure_sandbox_running() to prevent storms.
3. invalidate_sandbox_cache() delegates to the global cache object.
4. ensure_sandbox_running() calls self.get_sandbox() (not repo directly).
"""

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.projects.exceptions import SandboxNotFoundError, SandboxUnhealthyError
from app.services.sandbox_service import (
    SandboxService,
    _SandboxCache,
    CIRCUIT_BREAKER_THRESHOLD,
    CIRCUIT_BREAKER_COOLDOWN,
    SANDBOX_STATE_CACHE_TTL,
)
from app.tests.factories import make_project, make_sandbox


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_service(mock_db=None) -> SandboxService:
    if mock_db is None:
        mock_db = MagicMock(spec=AsyncSession)
        mock_db.commit = AsyncMock()
        mock_db.refresh = AsyncMock()
    svc = SandboxService(mock_db)
    return svc


def _isolated_cache(ttl: int = 300) -> _SandboxCache:
    """New cache instance that does not share state with the global singleton."""
    return _SandboxCache(ttl_seconds=ttl)


# ---------------------------------------------------------------------------
# get_sandbox_id_cached
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestGetSandboxIdCached:
    """Cache-hit skips DB; cache-miss fetches DB and populates global cache."""

    async def test_cache_hit_returns_sandbox_id_without_db_query(self):
        """Hot path: cached entry returns immediately, no sandbox_repo call."""
        # Arrange
        cache = _isolated_cache()
        cache.set(project_id=42, sandbox_id="sbx-cached")
        svc = _make_service()
        svc.sandbox_repo = MagicMock()
        svc.sandbox_repo.get_by_project_id = AsyncMock()

        with patch("app.services.sandbox_service._sandbox_cache", cache):
            # Act
            result = await svc.get_sandbox_id_cached(project_id=42)

        # Assert
        assert result == "sbx-cached"
        svc.sandbox_repo.get_by_project_id.assert_not_called()

    async def test_cache_miss_fetches_from_db_and_populates_cache(self):
        """Cold start: DB is queried once; result is cached for next call."""
        # Arrange
        cache = _isolated_cache()
        sandbox_record = make_sandbox(project_id=42, sandbox_id="sbx-from-db")
        svc = _make_service()
        svc.sandbox_repo = MagicMock()
        svc.sandbox_repo.get_by_project_id = AsyncMock(return_value=sandbox_record)

        with patch("app.services.sandbox_service._sandbox_cache", cache):
            # Act – first call hits DB
            result = await svc.get_sandbox_id_cached(project_id=42)
            # Second call hits cache
            result2 = await svc.get_sandbox_id_cached(project_id=42)

        # Assert
        assert result == "sbx-from-db"
        assert result2 == "sbx-from-db"
        assert svc.sandbox_repo.get_by_project_id.call_count == 1  # DB called once only

    async def test_raises_sandbox_not_found_when_no_db_record(self):
        """Missing sandbox must raise SandboxNotFoundError, not return None."""
        # Arrange
        cache = _isolated_cache()
        svc = _make_service()
        svc.sandbox_repo = MagicMock()
        svc.sandbox_repo.get_by_project_id = AsyncMock(return_value=None)

        with patch("app.services.sandbox_service._sandbox_cache", cache):
            # Act + Assert
            with pytest.raises(SandboxNotFoundError):
                await svc.get_sandbox_id_cached(project_id=99)


# ---------------------------------------------------------------------------
# invalidate_sandbox_cache
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestInvalidateSandboxCache:
    async def test_invalidate_specific_project_removes_only_that_entry(self):
        """Per-project invalidation must not evict other projects' entries."""
        # Arrange
        cache = _isolated_cache()
        cache.set(project_id=1, sandbox_id="sbx-001")
        cache.set(project_id=2, sandbox_id="sbx-002")
        svc = _make_service()

        with patch("app.services.sandbox_service._sandbox_cache", cache):
            # Act
            svc.invalidate_sandbox_cache(project_id=1)
            r1 = cache.get(project_id=1)
            r2 = cache.get(project_id=2)

        # Assert
        assert r1 is None, "Invalidated project must no longer be in cache"
        assert r2 == "sbx-002", "Uninvalidated project must remain"

    async def test_invalidate_none_clears_all_entries(self):
        """Passing project_id=None (or not passing it) must clear the whole cache."""
        # Arrange
        cache = _isolated_cache()
        cache.set(project_id=1, sandbox_id="sbx-001")
        cache.set(project_id=2, sandbox_id="sbx-002")
        svc = _make_service()

        with patch("app.services.sandbox_service._sandbox_cache", cache):
            # Act
            svc.invalidate_sandbox_cache(project_id=None)

        # Assert
        assert cache.get(project_id=1) is None
        assert cache.get(project_id=2) is None


# ---------------------------------------------------------------------------
# _is_circuit_broken
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestIsCircuitBroken:
    """Circuit breaker prevents retry storms when sandbox start fails repeatedly."""

    async def test_not_broken_when_failure_count_below_threshold(self):
        # Arrange
        svc = _make_service()
        sandbox = make_sandbox(failure_count=0)
        svc.sandbox_repo = MagicMock()
        svc.sandbox_repo.reset_failure_count = AsyncMock()

        # Act
        result = await svc._is_circuit_broken(sandbox)

        # Assert
        assert result is False

    async def test_broken_when_threshold_reached_and_in_cooldown(self):
        # Arrange
        svc = _make_service()
        recent_failure = datetime.now(timezone.utc) - timedelta(seconds=60)
        sandbox = make_sandbox(
            failure_count=CIRCUIT_BREAKER_THRESHOLD,
            last_failure_at=recent_failure,
        )
        svc.sandbox_repo = MagicMock()

        # Act
        result = await svc._is_circuit_broken(sandbox)

        # Assert
        assert result is True

    async def test_not_broken_when_cooldown_expired(self):
        """After cooldown expires, circuit resets and failure count is cleared."""
        # Arrange
        mock_db = MagicMock(spec=AsyncSession)
        mock_db.commit = AsyncMock()
        mock_db.refresh = AsyncMock()
        svc = _make_service(mock_db)
        old_failure = datetime.now(timezone.utc) - timedelta(seconds=CIRCUIT_BREAKER_COOLDOWN + 30)
        sandbox = make_sandbox(
            sandbox_id="sbx-old",
            failure_count=CIRCUIT_BREAKER_THRESHOLD,
            last_failure_at=old_failure,
        )
        svc.sandbox_repo = MagicMock()
        svc.sandbox_repo.reset_failure_count = AsyncMock()

        # Act
        result = await svc._is_circuit_broken(sandbox)

        # Assert
        assert result is False
        svc.sandbox_repo.reset_failure_count.assert_called_once_with("sbx-old")
        mock_db.commit.assert_called_once()

    async def test_not_broken_when_no_last_failure_timestamp(self):
        """Missing last_failure_at must be treated as 'no failure record' → not broken."""
        # Arrange
        svc = _make_service()
        sandbox = make_sandbox(
            failure_count=CIRCUIT_BREAKER_THRESHOLD,
            last_failure_at=None,
        )
        svc.sandbox_repo = MagicMock()

        # Act
        result = await svc._is_circuit_broken(sandbox)

        # Assert
        assert result is False


# ---------------------------------------------------------------------------
# ensure_sandbox_running – fast path
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestEnsureSandboxRunningFastPath:
    """A sandbox with a fresh 'running' DB state should return with zero Daytona calls."""

    async def test_returns_sandbox_record_when_state_is_running_and_fresh(self):
        """Hot path: DB says running, state is < TTL seconds old → skip Daytona."""
        # Arrange
        mock_db = MagicMock(spec=AsyncSession)
        mock_db.commit = AsyncMock()
        mock_db.refresh = AsyncMock()
        svc = _make_service(mock_db)

        fresh_time = datetime.now(timezone.utc) - timedelta(seconds=5)
        sandbox_record = make_sandbox(
            project_id=42,
            sandbox_state="running",
            state_checked_at=fresh_time,
        )

        # get_sandbox() calls project_repo + sandbox_repo; stub both
        svc.project_repo = MagicMock()
        svc.project_repo.get_by_id = AsyncMock(return_value=make_project(id=42))
        svc.sandbox_repo = MagicMock()
        svc.sandbox_repo.get_by_project_id = AsyncMock(return_value=sandbox_record)
        svc.sandbox_repo.update_last_accessed = AsyncMock()
        svc.daytona_repo = MagicMock()
        svc.daytona_repo.get_sandbox = AsyncMock()

        # Act
        result = await svc.ensure_sandbox_running(project_id=42, user_id=1)

        # Assert – Daytona API must NOT be called in the fast path
        svc.daytona_repo.get_sandbox.assert_not_called()
        assert result.sandbox_state == "running"


# ---------------------------------------------------------------------------
# ensure_sandbox_running – circuit breaker
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestEnsureSandboxRunningCircuitBreaker:
    async def test_raises_unhealthy_when_circuit_is_tripped(self):
        """When failure_count ≥ threshold with active cooldown, raise SandboxUnhealthyError."""
        # Arrange
        mock_db = MagicMock(spec=AsyncSession)
        mock_db.commit = AsyncMock()
        mock_db.refresh = AsyncMock()
        svc = _make_service(mock_db)

        recent_failure = datetime.now(timezone.utc) - timedelta(seconds=60)
        sandbox_record = make_sandbox(
            sandbox_state="stopped",
            # Stale state_checked_at so fast path is skipped
            state_checked_at=datetime.now(timezone.utc) - timedelta(seconds=SANDBOX_STATE_CACHE_TTL + 10),
            failure_count=CIRCUIT_BREAKER_THRESHOLD,
            last_failure_at=recent_failure,
        )

        svc.project_repo = MagicMock()
        svc.project_repo.get_by_id = AsyncMock(return_value=make_project(id=42))
        svc.sandbox_repo = MagicMock()
        svc.sandbox_repo.get_by_project_id = AsyncMock(return_value=sandbox_record)
        svc.sandbox_repo.update_last_accessed = AsyncMock()
        svc.daytona_repo = MagicMock()

        # Act + Assert
        with pytest.raises(SandboxUnhealthyError):
            await svc.ensure_sandbox_running(project_id=42, user_id=1)
