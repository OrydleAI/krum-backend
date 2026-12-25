"""Unit tests for terminal session rate limiting."""

import time
from unittest.mock import patch

import pytest

from app.services.terminal_service import _SlidingWindowCounter


class TestSlidingWindowCounter:
    """Rate limiter correctness tests."""

    def test_under_limit_allowed(self):
        counter = _SlidingWindowCounter(per_minute=5, per_hour=100)
        for _ in range(5):
            assert counter.check() is True

    def test_at_minute_limit_blocked(self):
        counter = _SlidingWindowCounter(per_minute=3, per_hour=100)
        assert counter.check() is True
        assert counter.check() is True
        assert counter.check() is True
        assert counter.check() is False  # 4th should be blocked

    def test_at_hour_limit_blocked(self):
        counter = _SlidingWindowCounter(per_minute=1000, per_hour=5)
        for _ in range(5):
            assert counter.check() is True
        assert counter.check() is False  # 6th should be blocked

    def test_window_slides_for_minute(self):
        counter = _SlidingWindowCounter(per_minute=2, per_hour=100)
        assert counter.check() is True
        assert counter.check() is True
        assert counter.check() is False  # blocked

        # Simulate time passing beyond 1 minute
        # Move all timestamps back by 61 seconds
        now = time.monotonic()
        counter._timestamps = [now - 61, now - 61]

        assert counter.check() is True  # allowed again

    def test_independent_counters(self):
        """Different sessions should have independent counters."""
        c1 = _SlidingWindowCounter(per_minute=2, per_hour=100)
        c2 = _SlidingWindowCounter(per_minute=2, per_hour=100)

        assert c1.check() is True
        assert c1.check() is True
        assert c1.check() is False  # c1 blocked

        # c2 should be independent
        assert c2.check() is True
        assert c2.check() is True

    def test_hour_prune(self):
        """Entries older than 1 hour should be pruned."""
        counter = _SlidingWindowCounter(per_minute=100, per_hour=3)
        # Fill up hour limit
        assert counter.check() is True
        assert counter.check() is True
        assert counter.check() is True
        assert counter.check() is False  # blocked by hour

        # Move timestamps beyond 1 hour
        now = time.monotonic()
        counter._timestamps = [now - 3601, now - 3601, now - 3601]

        assert counter.check() is True  # allowed again after prune
