"""
Unit tests for SandboxService._is_circuit_broken().

The circuit breaker prevents infinite retry loops when a sandbox fails
to start repeatedly. It trips after CIRCUIT_BREAKER_THRESHOLD failures
and holds for CIRCUIT_BREAKER_COOLDOWN seconds.

What these tests protect:
- Circuit is NOT broken when failure count is below threshold.
- Circuit IS broken when threshold is reached and cooldown is active.
- Circuit resets (returns False) after cooldown expires, allowing retry.
- A sandbox with no last_failure_at is never considered broken even if
  failure count is high (guards against corrupt/missing DB state).
"""

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.sandbox_service import (
    SandboxService,
    CIRCUIT_BREAKER_THRESHOLD,
    CIRCUIT_BREAKER_COOLDOWN,
)
from app.tests.factories import make_sandbox


@pytest.fixture
def service() -> SandboxService:
    mock_db = MagicMock(spec=AsyncSession)
    mock_db.commit = AsyncMock()
    return SandboxService(mock_db)


@pytest.mark.unit
class TestCircuitBreaker:
    """_is_circuit_broken() guards sandbox auto-start against retry storms."""

    async def test_not_broken_when_failure_count_below_threshold(self, service):
        # Arrange – 0 failures, well below threshold
        sandbox = make_sandbox(failure_count=0)

        # Act
        result = await service._is_circuit_broken(sandbox)

        # Assert
        assert result is False, "No failures means circuit must be closed"

    async def test_not_broken_when_failure_count_is_one_below_threshold(self, service):
        # Arrange
        sandbox = make_sandbox(failure_count=CIRCUIT_BREAKER_THRESHOLD - 1)

        # Act
        result = await service._is_circuit_broken(sandbox)

        # Assert
        assert result is False

    async def test_broken_when_threshold_reached_and_in_cooldown(self, service):
        # Arrange – threshold failures, last failure 1 minute ago (inside cooldown)
        recent_failure = datetime.now(timezone.utc) - timedelta(seconds=60)
        sandbox = make_sandbox(
            failure_count=CIRCUIT_BREAKER_THRESHOLD,
            last_failure_at=recent_failure,
        )

        # Act
        result = await service._is_circuit_broken(sandbox)

        # Assert
        assert result is True, (
            "Circuit must be broken when threshold is reached "
            "and cooldown has not expired"
        )

    async def test_not_broken_when_cooldown_has_expired(self, service):
        # Arrange – threshold failures but last failure was longer ago than cooldown
        old_failure = datetime.now(timezone.utc) - timedelta(seconds=CIRCUIT_BREAKER_COOLDOWN + 10)
        sandbox = make_sandbox(
            failure_count=CIRCUIT_BREAKER_THRESHOLD,
            last_failure_at=old_failure,
            sandbox_id="sbx-cooldown-expired",
        )

        # Stub out repo calls triggered during reset
        service.sandbox_repo = MagicMock()
        service.sandbox_repo.reset_failure_count = AsyncMock()

        # Act
        result = await service._is_circuit_broken(sandbox)

        # Assert – cooldown expired, circuit resets
        assert result is False, "After cooldown expires, circuit must reset"
        service.sandbox_repo.reset_failure_count.assert_called_once_with("sbx-cooldown-expired")

    async def test_not_broken_when_last_failure_at_is_none(self, service):
        # Arrange – high failure count but no timestamp (corrupt/missing state)
        sandbox = make_sandbox(
            failure_count=CIRCUIT_BREAKER_THRESHOLD,
            last_failure_at=None,
        )

        # Act
        result = await service._is_circuit_broken(sandbox)

        # Assert – missing timestamp → treat as no record of failure
        assert result is False
