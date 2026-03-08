"""
Unit tests for sandbox ID in-memory cache (_SandboxCache).

The cache is the HOT PATH for every tool call from LangGraph agents.
It maps project_id → sandbox_id and avoids DB round-trips.

What these tests protect:
- A fresh cache entry is returned on get().
- An expired entry is not returned (None), preventing stale sandbox IDs.
- invalidate() removes a specific entry so the next call reads from DB.
- invalidate_all() wipes all entries, useful on restart/reset.
- get_stats() correctly counts valid vs expired entries.
"""

import time
from datetime import datetime, timedelta, timezone

import pytest

from app.services.sandbox_service import _SandboxCache, _SandboxCacheEntry


# ---------------------------------------------------------------------------
# _SandboxCacheEntry
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSandboxCacheEntry:
    def test_entry_is_valid_immediately_after_creation(self):
        # Arrange
        entry = _SandboxCacheEntry(sandbox_id="sbx-001", ttl_seconds=60)

        # Act + Assert
        assert not entry.is_expired(), "A freshly created entry must not be expired"

    def test_entry_reports_expired_after_ttl_elapses(self):
        # Arrange – set TTL to past by directly manipulating expires_at
        entry = _SandboxCacheEntry(sandbox_id="sbx-001", ttl_seconds=60)
        entry.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

        # Act + Assert
        assert entry.is_expired(), "Entry whose expires_at is in the past must report expired"

    def test_entry_stores_sandbox_id_correctly(self):
        # Arrange + Act
        entry = _SandboxCacheEntry(sandbox_id="sbx-xyz-999", ttl_seconds=300)

        # Assert
        assert entry.sandbox_id == "sbx-xyz-999"


# ---------------------------------------------------------------------------
# _SandboxCache
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSandboxCache:
    def _make_cache(self, ttl: int = 300) -> _SandboxCache:
        """Return a fresh cache instance so tests don't share state."""
        return _SandboxCache(ttl_seconds=ttl)

    # -- get / set ------------------------------------------------------------

    def test_get_returns_none_when_cache_is_empty(self):
        # Arrange
        cache = self._make_cache()

        # Act
        result = cache.get(project_id=99)

        # Assert
        assert result is None, "Empty cache must return None for any project_id"

    def test_get_returns_sandbox_id_after_set(self):
        # Arrange
        cache = self._make_cache()
        cache.set(project_id=1, sandbox_id="sbx-001")

        # Act
        result = cache.get(project_id=1)

        # Assert
        assert result == "sbx-001"

    def test_get_returns_none_after_ttl_expires(self):
        # Arrange – cache with 1-second TTL, then expire the entry manually
        cache = self._make_cache(ttl=300)
        cache.set(project_id=2, sandbox_id="sbx-002")
        # Expire it by reaching into internal state
        cache._cache[2].expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

        # Act
        result = cache.get(project_id=2)

        # Assert
        assert result is None, "Expired entry must not be returned"

    def test_expired_entry_is_removed_from_cache_on_get(self):
        # Arrange
        cache = self._make_cache()
        cache.set(project_id=3, sandbox_id="sbx-003")
        cache._cache[3].expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

        # Act
        cache.get(project_id=3)  # triggers cleanup

        # Assert – internal dict should no longer hold the expired key
        assert 3 not in cache._cache, "Expired entry must be evicted from _cache dict on read"

    def test_different_projects_are_cached_independently(self):
        # Arrange
        cache = self._make_cache()
        cache.set(project_id=10, sandbox_id="sbx-010")
        cache.set(project_id=20, sandbox_id="sbx-020")

        # Act + Assert
        assert cache.get(project_id=10) == "sbx-010"
        assert cache.get(project_id=20) == "sbx-020"

    def test_set_overwrites_existing_entry(self):
        # Arrange
        cache = self._make_cache()
        cache.set(project_id=5, sandbox_id="sbx-old")

        # Act
        cache.set(project_id=5, sandbox_id="sbx-new")

        # Assert
        assert cache.get(project_id=5) == "sbx-new"

    # -- invalidate -----------------------------------------------------------

    def test_invalidate_removes_specific_project(self):
        # Arrange
        cache = self._make_cache()
        cache.set(project_id=1, sandbox_id="sbx-001")
        cache.set(project_id=2, sandbox_id="sbx-002")

        # Act
        cache.invalidate(project_id=1)

        # Assert
        assert cache.get(project_id=1) is None, "Invalidated project must return None"
        assert cache.get(project_id=2) == "sbx-002", "Other projects must be unaffected"

    def test_invalidate_nonexistent_project_is_a_noop(self):
        # Arrange
        cache = self._make_cache()

        # Act + Assert – must not raise
        cache.invalidate(project_id=999)

    # -- invalidate_all -------------------------------------------------------

    def test_invalidate_all_clears_every_entry(self):
        # Arrange
        cache = self._make_cache()
        for pid in range(5):
            cache.set(project_id=pid, sandbox_id=f"sbx-{pid:03d}")

        # Act
        cache.invalidate_all()

        # Assert
        for pid in range(5):
            assert cache.get(project_id=pid) is None

    # -- get_stats ------------------------------------------------------------

    def test_stats_reflect_valid_and_expired_counts(self):
        # Arrange
        cache = self._make_cache()
        cache.set(project_id=1, sandbox_id="sbx-001")  # valid
        cache.set(project_id=2, sandbox_id="sbx-002")  # will expire
        cache._cache[2].expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

        # Act
        stats = cache.get_stats()

        # Assert
        assert stats["valid_entries"] == 1
        assert stats["expired_entries"] == 1
        assert stats["total_entries"] == 2
        assert stats["ttl_seconds"] == 300

    def test_stats_on_empty_cache(self):
        # Arrange
        cache = self._make_cache()

        # Act
        stats = cache.get_stats()

        # Assert
        assert stats["total_entries"] == 0
        assert stats["valid_entries"] == 0
        assert stats["expired_entries"] == 0
