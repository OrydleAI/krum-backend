"""Unit tests for SandboxCleanupWorker.

These tests validate strict-mode worker behavior without touching a real DB
or Daytona API.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.workers.sandbox_cleanup import SandboxCleanupWorker


class _ScalarResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return self

    def all(self):
        return self._items


class _FirstResult:
    def __init__(self, first_item):
        self._first_item = first_item

    def first(self):
        return self._first_item


@pytest.mark.unit
class TestSandboxCleanupWorker:
    @pytest.mark.asyncio
    async def test_stop_idle_sandbox_without_active_session(self, monkeypatch):
        # Arrange
        now = datetime.now(timezone.utc)
        idle_time = now - timedelta(minutes=90)
        sandbox_row = SimpleNamespace(
            sandbox_id="sbx-001",
            sandbox_state="running",
            last_accessed_at=idle_time,
            updated_at=idle_time,
            auto_stop_minutes=60,
            state_checked_at=None,
            error_message=None,
            failure_count=0,
            last_failure_at=None,
        )

        session = MagicMock()
        session.execute = AsyncMock(
            side_effect=[
                _ScalarResult([sandbox_row]),
                _FirstResult(None),
            ]
        )
        session.commit = AsyncMock()

        daytona_repo = MagicMock()
        daytona_repo.get_sandbox = AsyncMock(return_value={"id": "sbx-001"})
        daytona_repo.stop_sandbox = AsyncMock()
        monkeypatch.setattr("app.workers.sandbox_cleanup.DaytonaRepository", lambda: daytona_repo)

        worker = SandboxCleanupWorker(idle_timeout_minutes=60)

        # Act
        await worker._stop_idle_sandboxes(session)

        # Assert
        daytona_repo.get_sandbox.assert_awaited_once_with("sbx-001")
        daytona_repo.stop_sandbox.assert_awaited_once()
        session.commit.assert_awaited_once()
        assert sandbox_row.sandbox_state == "stopped"
        assert sandbox_row.failure_count == 0
        assert sandbox_row.error_message is None

    @pytest.mark.asyncio
    async def test_skip_idle_stop_when_active_terminal_exists(self, monkeypatch):
        # Arrange
        now = datetime.now(timezone.utc)
        idle_time = now - timedelta(minutes=120)
        sandbox_row = SimpleNamespace(
            sandbox_id="sbx-002",
            sandbox_state="running",
            last_accessed_at=idle_time,
            updated_at=idle_time,
            auto_stop_minutes=60,
            state_checked_at=None,
            error_message=None,
            failure_count=0,
            last_failure_at=None,
        )

        session = MagicMock()
        session.execute = AsyncMock(
            side_effect=[
                _ScalarResult([sandbox_row]),
                _FirstResult(object()),
            ]
        )
        session.commit = AsyncMock()

        daytona_repo = MagicMock()
        daytona_repo.get_sandbox = AsyncMock()
        daytona_repo.stop_sandbox = AsyncMock()
        monkeypatch.setattr("app.workers.sandbox_cleanup.DaytonaRepository", lambda: daytona_repo)

        worker = SandboxCleanupWorker(idle_timeout_minutes=60)

        # Act
        await worker._stop_idle_sandboxes(session)

        # Assert
        daytona_repo.get_sandbox.assert_not_awaited()
        daytona_repo.stop_sandbox.assert_not_awaited()
        session.commit.assert_awaited_once()
        assert sandbox_row.sandbox_state == "running"

    @pytest.mark.asyncio
    async def test_review_pending_deletions_sets_waiting_message_once(self):
        # Arrange
        pending_missing_msg = SimpleNamespace(
            sandbox_id="sbx-pending-1",
            sandbox_state="pending_deletion",
            error_message=None,
            updated_at=None,
        )
        pending_with_msg = SimpleNamespace(
            sandbox_id="sbx-pending-2",
            sandbox_state="pending_deletion",
            error_message="already set",
            updated_at=None,
        )

        session = MagicMock()
        session.execute = AsyncMock(
            return_value=_ScalarResult([pending_missing_msg, pending_with_msg])
        )
        session.commit = AsyncMock()

        worker = SandboxCleanupWorker()

        # Act
        await worker._review_pending_deletions(session)

        # Assert
        session.commit.assert_awaited_once()
        assert "Awaiting explicit deletion approval" in pending_missing_msg.error_message
        assert pending_with_msg.error_message == "already set"

    @pytest.mark.asyncio
    async def test_stop_idle_sandbox_failure_updates_retry_metadata(self, monkeypatch):
        # Arrange
        now = datetime.now(timezone.utc)
        idle_time = now - timedelta(minutes=120)
        sandbox_row = SimpleNamespace(
            sandbox_id="sbx-err-001",
            sandbox_state="running",
            last_accessed_at=idle_time,
            updated_at=idle_time,
            auto_stop_minutes=60,
            state_checked_at=None,
            error_message=None,
            failure_count=2,
            last_failure_at=None,
        )

        session = MagicMock()
        session.execute = AsyncMock(
            side_effect=[
                _ScalarResult([sandbox_row]),
                _FirstResult(None),
            ]
        )
        session.commit = AsyncMock()

        daytona_repo = MagicMock()
        daytona_repo.get_sandbox = AsyncMock(return_value={"id": "sbx-err-001"})
        daytona_repo.stop_sandbox = AsyncMock(side_effect=RuntimeError("stop denied"))
        monkeypatch.setattr("app.workers.sandbox_cleanup.DaytonaRepository", lambda: daytona_repo)

        worker = SandboxCleanupWorker(idle_timeout_minutes=60)

        # Act
        await worker._stop_idle_sandboxes(session)

        # Assert
        daytona_repo.get_sandbox.assert_awaited_once_with("sbx-err-001")
        daytona_repo.stop_sandbox.assert_awaited_once()
        session.commit.assert_awaited_once()
        assert sandbox_row.sandbox_state == "running"
        assert sandbox_row.failure_count == 3
        assert sandbox_row.last_failure_at is not None
        assert sandbox_row.updated_at is not None
        assert "Idle stop failed: stop denied" == sandbox_row.error_message
