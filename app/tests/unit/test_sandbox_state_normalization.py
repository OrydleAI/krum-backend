"""
Unit tests for SandboxService._normalize_state().

This method translates Daytona's raw sandbox state strings into the
canonical DB states that the rest of the system depends on.

What these tests protect:
- All known Daytona variants ("started", "running", "stopped", "idle",
  "archived", "starting", "error", "failed") map to expected canonical states.
- Unknown states pass through with a warning rather than crashing.
- None / empty input returns "unknown" safely.

This is a pure-function unit test – no DB, no Daytona SDK, no async.
"""

import pytest
from unittest.mock import MagicMock
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.sandbox_service import SandboxService


@pytest.fixture
def service() -> SandboxService:
    """Create a SandboxService with a mock DB session.

    _normalize_state is a pure synchronous helper that never touches the DB,
    so a simple MagicMock is sufficient.
    """
    mock_db = MagicMock(spec=AsyncSession)
    svc = SandboxService(mock_db)
    return svc


@pytest.mark.unit
class TestNormalizeState:
    """_normalize_state maps Daytona strings → canonical DB states."""

    @pytest.mark.parametrize("daytona_state,expected", [
        # Running variants
        ("started",  "running"),
        ("running",  "running"),
        ("STARTED",  "running"),   # case-insensitive
        ("RUNNING",  "running"),
        # Stopped/idle/archived → stopped
        ("stopped",  "stopped"),
        ("idle",     "stopped"),
        ("archived", "stopped"),
        ("STOPPED",  "stopped"),
        # Starting in-progress
        ("starting", "starting"),
        ("STARTING", "starting"),
        # Error variants
        ("error",    "error"),
        ("failed",   "error"),
        ("ERROR",    "error"),
    ])
    def test_known_states_map_correctly(self, service, daytona_state, expected):
        # Arrange – input is the raw Daytona state string
        # Act
        result = service._normalize_state(daytona_state)
        # Assert
        assert result == expected, (
            f"Daytona state '{daytona_state}' should map to '{expected}', got '{result}'"
        )

    @pytest.mark.parametrize("bad_input", [None, ""])
    def test_none_or_empty_returns_unknown(self, service, bad_input):
        # Arrange
        # Act
        result = service._normalize_state(bad_input)
        # Assert
        assert result == "unknown", (
            f"Input {bad_input!r} should return 'unknown', got '{result}'"
        )

    def test_unrecognised_state_is_returned_as_is(self, service):
        # Arrange – a hypothetical future Daytona state we haven't mapped yet
        # Act
        result = service._normalize_state("suspending")
        # Assert
        # The method logs a warning and returns the lowercased raw value
        assert result == "suspending"
