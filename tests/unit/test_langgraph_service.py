"""
Unit tests for LangGraphService.

Tests: payload validation, retry backoff logic, circuit breaker state,
timeout handling, and response parsing.
"""

import asyncio
import pytest
from unittest.mock import Mock, AsyncMock, patch, MagicMock
from datetime import timedelta

from app.services.langgraph_service import LangGraphService, _circuit_breaker
from app.schemas.langgraph import (
    LangGraphRunInput,
    LangGraphRunRequest,
    LangGraphRunResponse,
)
from app.domain.projects.exceptions import (
    LangGraphError,
    LangGraphUnavailableError,
    LangGraphValidationError,
    LangGraphTimeoutError,
)
from app.core.config import Settings


# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture(autouse=True)
def reset_circuit_breaker():
    """Reset circuit breaker before each test to ensure isolation."""
    _circuit_breaker.reset()
    yield
    _circuit_breaker.reset()


@pytest.fixture
def mock_settings():
    """Create mock settings for LangGraphService."""
    settings = Mock(spec=Settings)
    settings.langgraph_base_url = "https://langgraph-server"
    settings.langgraph_request_timeout_seconds = 30
    settings.langgraph_max_retries = 3
    settings.langgraph_circuit_breaker_threshold = 5
    return settings


@pytest.fixture
def mock_logger():
    """Create mock logger."""
    return Mock()


@pytest.fixture
def langgraph_service(mock_settings, mock_logger):
    """Create LangGraphService instance with mocked dependencies."""
    return LangGraphService(settings=mock_settings, logger=mock_logger)


# =============================================================================
# Payload Validation Tests
# =============================================================================


def test_langgraph_run_input_valid():
    """Valid LangGraphRunInput should pass validation."""
    input_data = LangGraphRunInput(
        sandbox_id="sandbox-123",
        instruction="Apply requested changes",
        agent_branch="krum/agent/sandbox-123",
    )
    assert input_data.sandbox_id == "sandbox-123"
    assert input_data.instruction == "Apply requested changes"
    assert input_data.agent_branch == "krum/agent/sandbox-123"


def test_langgraph_run_input_invalid_branch_no_prefix():
    """Invalid agent_branch (missing krum/agent/ prefix) should raise validation error."""
    with pytest.raises(ValueError, match="must start with 'krum/agent/'"):
        LangGraphRunInput(
            sandbox_id="sandbox-123",
            instruction="Apply requested changes",
            agent_branch="main",
        )


def test_langgraph_run_input_invalid_branch_missing_sandbox_id():
    """Invalid agent_branch (missing sandbox ID) should raise validation error."""
    with pytest.raises(ValueError, match="must include a sandbox ID"):
        LangGraphRunInput(
            sandbox_id="sandbox-123",
            instruction="Apply requested changes",
            agent_branch="krum/agent/",
        )


def test_langgraph_run_input_empty_instruction():
    """Empty instruction should raise validation error."""
    with pytest.raises(ValueError):
        LangGraphRunInput(
            sandbox_id="sandbox-123",
            instruction="",
            agent_branch="krum/agent/sandbox-123",
        )


def test_langgraph_run_request_structure():
    """LangGraphRunRequest should wrap RunInput correctly."""
    run_input = LangGraphRunInput(
        sandbox_id="sandbox-123",
        instruction="Apply changes",
        agent_branch="krum/agent/sandbox-123",
    )
    request = LangGraphRunRequest(input=run_input)
    assert request.assistant_id == "programmer"
    assert request.input.sandbox_id == "sandbox-123"


# =============================================================================
# Retry Backoff Tests
# =============================================================================


@pytest.mark.asyncio
async def test_retry_backoff_exponential():
    """Retry backoff should follow exponential pattern: 1s, 5s, 25s."""
    service = LangGraphService()
    assert service._BACKOFF_DELAYS == [1, 5, 25]


@pytest.mark.asyncio
async def test_retry_sleep_calls(langgraph_service):
    """Failed attempts should sleep with exponential backoff."""
    sleep_calls = []
    
    async def mock_sleep(delay):
        sleep_calls.append(delay)
    
    # Mock the LangGraph call to fail first 2 times, succeed on 3rd
    attempt_count = 0
    async def mock_make_run_request(*args, **kwargs):
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count < 3:
            raise LangGraphUnavailableError("Temporary failure")
        return LangGraphRunResponse(run_id="run-123", status="queued")
    
    langgraph_service._make_run_request = mock_make_run_request
    
    with patch("asyncio.sleep", side_effect=mock_sleep):
        result = await langgraph_service.trigger_programmer_run(
            project_id="proj-1",
            sandbox_id="sandbox-123",
            instruction="Test",
            thread_id="thread-123",
            user_id="user-1",
        )
    
    # Should have slept on attempts 1 and 2 (before retries)
    assert sleep_calls == [1, 5]  # Exponential backoff: 1s, 5s
    assert result.run_id == "run-123"


# =============================================================================
# Circuit Breaker Tests
# =============================================================================


@pytest.mark.asyncio
async def test_circuit_breaker_not_open_initially(langgraph_service):
    """Circuit breaker should not be open initially."""
    assert not _circuit_breaker.is_open()
    failures, is_open = _circuit_breaker.get_state()
    assert failures == 0
    assert not is_open


@pytest.mark.asyncio
async def test_circuit_breaker_opens_after_threshold(langgraph_service):
    """Circuit breaker should open after consecutive failures exceed threshold."""
    async def mock_make_run_request(*args, **kwargs):
        raise LangGraphUnavailableError("Service error")
    
    langgraph_service._make_run_request = mock_make_run_request
    
    # Trigger 5 consecutive failures to reach threshold
    for i in range(5):
        try:
            await langgraph_service.trigger_programmer_run(
                project_id=f"proj-{i}",
                sandbox_id=f"sandbox-{i}",
                instruction="Test",
                thread_id=f"thread-{i}",
                user_id="user-1",
            )
        except LangGraphUnavailableError:
            pass  # Expected
    
    # Circuit breaker should now be open
    assert _circuit_breaker.is_open()
    failures, is_open = _circuit_breaker.get_state()
    assert failures >= 5
    assert is_open
    
    # Circuit breaker should now be open
    assert _circuit_breaker.is_open()
    failures, is_open = _circuit_breaker.get_state()
    assert failures >= 5
    assert is_open


@pytest.mark.asyncio
async def test_circuit_breaker_fast_fail(langgraph_service):
    """Circuit breaker should fail fast without calling LangGraph."""
    # Manually open the circuit breaker
    _circuit_breaker._is_circuit_open = True
    _circuit_breaker._consecutive_failures = 5
    
    # Mock should not be called when circuit is open
    mock_make_run_request = AsyncMock()
    langgraph_service._make_run_request = mock_make_run_request
    
    with pytest.raises(LangGraphUnavailableError):
        await langgraph_service.trigger_programmer_run(
            project_id="proj-1",
            sandbox_id="sandbox-123",
            instruction="Test",
            thread_id="thread-123",
            user_id="user-1",
        )
    
    # _make_run_request should not have been called
    mock_make_run_request.assert_not_called()


@pytest.mark.asyncio
async def test_circuit_breaker_resets_on_success(langgraph_service):
    """Circuit breaker should reset consecutive failures counter on success."""
    # Set initial failure state
    _circuit_breaker._consecutive_failures = 3
    
    async def mock_make_run_request(*args, **kwargs):
        return LangGraphRunResponse(run_id="run-123", status="queued")
    
    langgraph_service._make_run_request = mock_make_run_request
    
    result = await langgraph_service.trigger_programmer_run(
        project_id="proj-1",
        sandbox_id="sandbox-123",
        instruction="Test",
        thread_id="thread-123",
        user_id="user-1",
    )
    
    # After success, circuit breaker should reset
    failures, is_open = _circuit_breaker.get_state()
    assert failures == 0
    assert not is_open
    assert result.run_id == "run-123"


# =============================================================================
# Timeout Tests
# =============================================================================


@pytest.mark.asyncio
async def test_timeout_handling(langgraph_service):
    """Request timeout should raise LangGraphTimeoutError."""
    import httpx
    
    with patch("app.services.langgraph_service.httpx.AsyncClient") as mock_client_cls:
        # Create a mock client instance that will timeout on post
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("Request timeout"))
        
        # Setup the context manager
        mock_client_cls.return_value.__aenter__.return_value = mock_client
        mock_client_cls.return_value.__aexit__.return_value = None
        
        with pytest.raises(LangGraphTimeoutError):
            await langgraph_service.trigger_programmer_run(
                project_id="proj-1",
                sandbox_id="sandbox-123",
                instruction="Test",
                thread_id="thread-123",
                user_id="user-1",
            )


# =============================================================================
# No-Retry Error Cases
# =============================================================================


@pytest.mark.asyncio
async def test_no_retry_on_validation_error(langgraph_service):
    """Validation errors (4xx) should not retry."""
    attempt_count = 0
    
    async def mock_make_run_request(*args, **kwargs):
        nonlocal attempt_count
        attempt_count += 1
        raise LangGraphValidationError("Invalid branch name")
    
    langgraph_service._make_run_request = mock_make_run_request
    
    with pytest.raises(LangGraphValidationError):
        await langgraph_service.trigger_programmer_run(
            project_id="proj-1",
            sandbox_id="sandbox-123",
            instruction="Test",
            thread_id="thread-123",
            user_id="user-1",
        )
    
    # Should only attempt once (no retries on validation error)
    assert attempt_count == 1


# =============================================================================
# Response Parsing Tests
# =============================================================================


def test_langgraph_run_response_parsing():
    """LangGraphRunResponse should parse response JSON correctly."""
    response_data = {"run_id": "run-456", "status": "queued"}
    response = LangGraphRunResponse.model_validate(response_data)
    assert response.run_id == "run-456"
    assert response.status == "queued"


def test_langgraph_run_response_extra_fields():
    """LangGraphRunResponse should allow extra fields for forward compatibility."""
    response_data = {
        "run_id": "run-456",
        "status": "queued",
        "extra_field": "extra_value",  # Extra field should be allowed
    }
    response = LangGraphRunResponse.model_validate(response_data)
    assert response.run_id == "run-456"
    assert response.status == "queued"


# =============================================================================
# Request ID Propagation Tests
# =============================================================================


@pytest.mark.asyncio
async def test_request_id_in_headers(langgraph_service):
    """Request ID should be included in HTTP headers."""
    captured_headers = {}
    
    async def mock_make_run_request(thread_id, request_payload, request_id):
        captured_headers["request_id"] = request_id
        return LangGraphRunResponse(run_id="run-123", status="queued")
    
    langgraph_service._make_run_request = mock_make_run_request
    
    await langgraph_service.trigger_programmer_run(
        project_id="proj-1",
        sandbox_id="sandbox-123",
        instruction="Test",
        thread_id="thread-123",
        user_id="user-1",
    )
    
    # request_id should be passed
    assert "request_id" in captured_headers


# =============================================================================
# Logging Tests
# =============================================================================


@pytest.mark.asyncio
async def test_logging_on_success(langgraph_service):
    """Success should be logged with run_id."""
    async def mock_make_run_request(*args, **kwargs):
        return LangGraphRunResponse(run_id="run-789", status="queued")
    
    langgraph_service._make_run_request = mock_make_run_request
    
    await langgraph_service.trigger_programmer_run(
        project_id="proj-1",
        sandbox_id="sandbox-123",
        instruction="Test",
        thread_id="thread-123",
        user_id="user-1",
    )
    
    # Should have logged success with run_id
    logged_messages = [call[0][0] for call in langgraph_service.logger.info.call_args_list]
    assert any("run_id" in str(msg) for msg in logged_messages)


@pytest.mark.asyncio
async def test_logging_on_circuit_breaker_open(langgraph_service):
    """Circuit breaker opening should be logged."""
    langgraph_service._is_circuit_open = True
    langgraph_service._consecutive_failures = 5
    
    with pytest.raises(LangGraphUnavailableError):
        await langgraph_service.trigger_programmer_run(
            project_id="proj-1",
            sandbox_id="sandbox-123",
            instruction="Test",
            thread_id="thread-123",
            user_id="user-1",
        )
    
    # Should have logged circuit breaker status
    langgraph_service.logger.warning.assert_called()
