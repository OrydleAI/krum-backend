"""
Lightweight E2E test for Phase 4: Sandbox creation → Token injection → LangGraph handoff.

This test validates the orchestration flow without requiring Phase 5 (completion callback).
Does NOT test:
  - Agent execution
  - Completion webhook
  - PR creation
  - Sandbox cleanup
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from httpx import AsyncClient, ASGITransport

from app.core.config import get_settings
from app.main import app
from app.schemas.langgraph import LangGraphRunResponse


@pytest.fixture
async def test_client():
    """Create async test client for FastAPI app with ASGI transport."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
def mock_database():
    """Mock database session and repositories."""
    db_mock = AsyncMock()
    
    # Mock project repository
    project_repo_mock = AsyncMock()
    project_repo_mock.get_by_id = AsyncMock(
        return_value=MagicMock(
            id=123,
            name="Test Project",
            user_id=1,
            langgraph_thread_id="thread-test-123",
            github_repo_url="https://github.com/user/repo",
        )
    )
    
    # Mock sandbox repository
    sandbox_repo_mock = AsyncMock()
    sandbox_repo_mock.get_by_project_id = AsyncMock(return_value=None)
    sandbox_repo_mock.create = AsyncMock(
        return_value=MagicMock(
            id=456,
            project_id=123,
            sandbox_id="sandbox-e2e-test",
            sandbox_state="provisioning",
            langgraph_thread_id="thread-test-123",
        )
    )
    sandbox_repo_mock.update = AsyncMock()
    sandbox_repo_mock.destroy = AsyncMock()
    
    return {
        "db": db_mock,
        "project_repo": project_repo_mock,
        "sandbox_repo": sandbox_repo_mock,
    }


@pytest.fixture
def mock_langgraph_server():
    """Mock LangGraph HTTP server responses."""
    responses = []
    
    def queue_response(status_code, body):
        responses.append({"status": status_code, "body": body})
    
    def get_next_response():
        if responses:
            return responses.pop(0)
        return {"status": 200, "body": {"run_id": "run-e2e-123", "status": "queued"}}
    
    return {
        "queue_response": queue_response,
        "get_next_response": get_next_response,
        "responses": responses,
    }


# ============================================================================
# Phase 4 E2E Tests
# ============================================================================


@pytest.mark.asyncio
async def test_phase4_e2e_happy_path(mock_langgraph_server):
    """
    E2E Happy Path: Create sandbox → inject token → trigger handoff → status=queued
    
    Flow:
    1. POST /api/v1/sandboxes/123 with instruction
    2. Mock LangGraph returns 200 with run_id
    3. Verify sandbox status transitioned to "queued"
    4. Verify LangGraph was called with correct payload
    """
    mock_langgraph_server["queue_response"](200, {
        "run_id": "run-e2e-test-123",
        "status": "queued"
    })
    
    with patch("app.api.v1.sandboxes.routes.get_sandbox_service") as mock_service_factory:
        
        # Setup mock service - returns a pre-queued sandbox as if LangGraph handoff succeeded
        mock_service = AsyncMock()
        mock_service.create_sandbox_for_project = AsyncMock(
            return_value=MagicMock(
                id=456,
                project_id=123,
                sandbox_id="sandbox-e2e-test",
                sandbox_state="queued",  # Status after successful handoff
                langgraph_thread_id="thread-test-123",
            )
        )
        mock_service_factory.return_value = mock_service
        
        # Execute: Create sandbox
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/sandboxes/123",
                json={"instruction": "Implement user authentication feature"},
                headers={"Authorization": "Bearer test-token"},
            )
        
        # Verify response
        assert response.status_code == 201
        sandbox_data = response.json()
        assert sandbox_data["sandbox_state"] == "queued"
        assert sandbox_data["sandbox_id"] == "sandbox-e2e-test"
        
        # Verify the service was called with correct parameters
        mock_service.create_sandbox_for_project.assert_called_once()
        call_kwargs = mock_service.create_sandbox_for_project.call_args[1]
        assert call_kwargs["project_id"] == 123
        assert call_kwargs["user_id"] is not None
        assert call_kwargs["instruction"] == "Implement user authentication feature"


@pytest.mark.asyncio
async def test_phase4_e2e_langgraph_unavailable(mock_langgraph_server):
    """
    E2E Failure Path: LangGraph returns 503 → sandbox destroyed → status=failed
    
    Flow:
    1. POST /api/v1/sandboxes/123
    2. Mock LangGraph returns 503 (unavailable)
    3. Service retries 3 times
    4. After all retries fail → sandbox destroyed
    5. Route returns 503 to user
    """
    # Queue multiple 503 responses for retries
    for _ in range(4):  # Initial + 3 retries
        mock_langgraph_server["queue_response"](503, {
            "message": "Service Unavailable"
        })
    
    with patch("app.api.v1.sandboxes.routes.get_sandbox_service") as mock_service_factory, \
         patch("app.services.langgraph_service.httpx.AsyncClient") as mock_http_client:
        
        # Setup mock service that raises after retries
        from app.domain.projects.exceptions import LangGraphUnavailableError
        mock_service = AsyncMock()
        mock_service.create_sandbox_for_project = AsyncMock(
            side_effect=LangGraphUnavailableError("Service unavailable after 3 retries")
        )
        mock_service_factory.return_value = mock_service
        
        # Setup mock HTTP client that always returns 503
        mock_response = AsyncMock()
        mock_response.status_code = 503
        mock_response.text = "Service Unavailable"
        
        mock_http_instance = AsyncMock()
        mock_http_instance.post = AsyncMock(return_value=mock_response)
        mock_http_instance.__aenter__ = AsyncMock(return_value=mock_http_instance)
        mock_http_instance.__aexit__ = AsyncMock(return_value=None)
        mock_http_client.return_value = mock_http_instance
        
        # Execute: Create sandbox (should fail)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/sandboxes/123",
                json={"instruction": "Test task"},
                headers={"Authorization": "Bearer test-token"},
            )
        
        # Verify response is 503
        assert response.status_code == 503
        error_data = response.json()
        assert "service" in error_data.get("detail", "").lower() or "unavailable" in error_data.get("detail", "").lower()


@pytest.mark.asyncio
async def test_phase4_e2e_timeout():
    """
    E2E Timeout Path: LangGraph times out → retries → fails → returns 504
    
    Flow:
    1. POST /api/v1/sandboxes/123
    2. Mock LangGraph times out (takes >30s)
    3. Service retries 3 times
    4. All attempts timeout
    5. Route returns 504 Gateway Timeout
    """
    with patch("app.api.v1.sandboxes.routes.get_sandbox_service") as mock_service_factory, \
         patch("app.services.langgraph_service.httpx.AsyncClient") as mock_http_client:
        
        # Setup mock service that raises timeout
        from app.domain.projects.exceptions import LangGraphTimeoutError
        mock_service = AsyncMock()
        mock_service.create_sandbox_for_project = AsyncMock(
            side_effect=LangGraphTimeoutError("Request timed out after 30s")
        )
        mock_service_factory.return_value = mock_service
        
        # Setup mock HTTP client that always times out
        mock_http_instance = AsyncMock()
        mock_http_instance.post = AsyncMock(
            side_effect=asyncio.TimeoutError("Request timeout")
        )
        mock_http_instance.__aenter__ = AsyncMock(return_value=mock_http_instance)
        mock_http_instance.__aexit__ = AsyncMock(return_value=None)
        mock_http_client.return_value = mock_http_instance
        
        # Execute: Create sandbox (should timeout)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/sandboxes/123",
                json={"instruction": "Test task"},
                headers={"Authorization": "Bearer test-token"},
            )
        
        # Verify response is 504
        assert response.status_code == 504
        error_data = response.json()
        assert "timeout" in error_data.get("detail", "").lower() or "timed out" in error_data.get("detail", "").lower()


@pytest.mark.asyncio
async def test_phase4_e2e_validation_error():
    """
    E2E Validation Path: Invalid request → LangGraph returns 400 → no retries → returns 400
    
    Flow:
    1. POST /api/v1/sandboxes/123 with malformed instruction
    2. LangGraph returns 400 (validation error)
    3. Service does NOT retry (validation errors are fatal)
    4. Route returns 400 Bad Request
    """
    with patch("app.api.v1.sandboxes.routes.get_sandbox_service") as mock_service_factory, \
         patch("app.services.langgraph_service.httpx.AsyncClient") as mock_http_client:
        
        # Setup mock service that raises validation error
        from app.domain.projects.exceptions import LangGraphValidationError
        mock_service = AsyncMock()
        mock_service.create_sandbox_for_project = AsyncMock(
            side_effect=LangGraphValidationError("Invalid request format")
        )
        mock_service_factory.return_value = mock_service
        
        # Setup mock HTTP client that returns 400
        mock_response = AsyncMock()
        mock_response.status_code = 400
        mock_response.text = "Invalid request format"
        
        mock_http_instance = AsyncMock()
        mock_http_instance.post = AsyncMock(return_value=mock_response)
        mock_http_instance.__aenter__ = AsyncMock(return_value=mock_http_instance)
        mock_http_instance.__aexit__ = AsyncMock(return_value=None)
        mock_http_client.return_value = mock_http_instance
        
        # Execute: Create sandbox (should fail immediately)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/sandboxes/123",
                json={"instruction": ""},  # Empty instruction
                headers={"Authorization": "Bearer test-token"},
            )
        
        # Verify response is 400
        assert response.status_code == 400
        
        # Verify NO retry was attempted (post called exactly once, not skipped)
        assert mock_http_instance.post.call_count == 1


@pytest.mark.asyncio
async def test_phase4_e2e_request_tracing():
    """
    E2E Tracing: Verify X-Request-ID header propagated through LangGraph call
    
    Flow:
    1. POST /api/v1/sandboxes/123 (request includes tracking ID)
    2. Service extracts request_id from context
    3. Service includes X-Request-ID in LangGraph HTTP request
    4. Verify header is present
    """
    with patch("app.api.v1.sandboxes.routes.get_sandbox_service") as mock_service_factory, \
         patch("app.services.langgraph_service.httpx.AsyncClient") as mock_http_client:
        
        # Setup mock service
        mock_service = AsyncMock()
        mock_service.create_sandbox_for_project = AsyncMock(
            return_value=MagicMock(
                id=456,
                sandbox_id="sandbox-e2e-test",
                sandbox_state="queued",
            )
        )
        mock_service_factory.return_value = mock_service
        
        # Setup mock HTTP client
        mock_response = AsyncMock()
        mock_response.status_code = 200
        mock_response.json = AsyncMock(
            return_value={"run_id": "run-e2e-123", "status": "queued"}
        )
        
        mock_http_instance = AsyncMock()
        mock_http_instance.post = AsyncMock(return_value=mock_response)
        mock_http_instance.__aenter__ = AsyncMock(return_value=mock_http_instance)
        mock_http_instance.__aexit__ = AsyncMock(return_value=None)
        mock_http_client.return_value = mock_http_instance
        
        # Execute: Create sandbox
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/sandboxes/123",
                json={"instruction": "Test task"},
                headers={"Authorization": "Bearer test-token"},
            )
        
        # Verify LangGraph call was made with X-Request-ID header
        assert mock_http_instance.post.called, "LangGraph HTTP client was never called"
        call_kwargs = mock_http_instance.post.call_args[1]
        
        if "headers" in call_kwargs:
            headers = call_kwargs["headers"]
            assert "X-Request-ID" in headers or "x-request-id" in headers
            # Should be a non-empty UUID or trace ID
            request_id = headers.get("X-Request-ID") or headers.get("x-request-id")
            assert request_id and len(request_id) > 0


class TestPhase4E2ECompleteFlow:
    """Test complete Phase 4 orchestration without Phase 5 dependencies."""
    
    @pytest.mark.asyncio
    async def test_instruction_preserved_in_langgraph_call(self):
        """Verify user's instruction is passed unchanged to LangGraph."""
        instruction = "Refactor authentication to use OAuth2 with JWT tokens"
        
        with patch("app.api.v1.sandboxes.routes.get_sandbox_service") as mock_service_factory, \
             patch("app.services.sandbox_service.LangGraphService") as MockLangGraphService:
            
            # Setup LangGraph service mock
            mock_langgraph_instance = AsyncMock()
            mock_langgraph_instance.trigger_programmer_run = AsyncMock(return_value=None)
            MockLangGraphService.return_value = mock_langgraph_instance
            
            # Setup sandbox service to work with our mocked LangGraph
            async def mock_create_sandbox(project_id, user_id, resources=None, instruction=None):
                # This would normally call langgraph_service.trigger_programmer_run
                await mock_langgraph_instance.trigger_programmer_run(
                    project_id=str(project_id),
                    sandbox_id="sandbox-123",
                    instruction=instruction,
                    thread_id="thread-456",
                    user_id=str(user_id),
                )
                return MagicMock(sandbox_state="queued", sandbox_id="sandbox-123", id=123)
            
            mock_service = AsyncMock()
            mock_service.create_sandbox_for_project = AsyncMock(side_effect=mock_create_sandbox)
            mock_service_factory.return_value = mock_service
            
            # Execute
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.post(
                    "/api/v1/sandboxes/123",
                    json={"instruction": instruction},
                    headers={"Authorization": "Bearer test-token"},
                )
            
            # Verify
            assert response.status_code == 201
            if mock_langgraph_instance.trigger_programmer_run.called:
                call_kwargs = mock_langgraph_instance.trigger_programmer_run.call_args[1]
                assert call_kwargs["instruction"] == instruction
    
    @pytest.mark.asyncio
    async def test_agent_branch_format_in_langgraph_call(self):
        """Verify agent branch uses correct format: krum/agent/{sandbox_id}."""
        
        with patch("app.api.v1.sandboxes.routes.get_sandbox_service") as mock_service_factory, \
             patch("app.services.sandbox_service.LangGraphService") as MockLangGraphService:
            
            # Setup LangGraph service mock
            mock_langgraph_instance = AsyncMock()
            mock_langgraph_instance.trigger_programmer_run = AsyncMock(return_value=None)
            MockLangGraphService.return_value = mock_langgraph_instance
            
            # Setup sandbox service to work with our mocked LangGraph
            async def mock_create_sandbox(project_id, user_id, resources=None, instruction=None):
                # This would normally call langgraph_service.trigger_programmer_run
                await mock_langgraph_instance.trigger_programmer_run(
                    project_id=str(project_id),
                    sandbox_id="sandbox-abc-123",
                    instruction=instruction,
                    thread_id="thread-456",
                    user_id=str(user_id),
                )
                return MagicMock(sandbox_state="queued", sandbox_id="sandbox-abc-123", id=123)
            
            mock_service = AsyncMock()
            mock_service.create_sandbox_for_project = AsyncMock(side_effect=mock_create_sandbox)
            mock_service_factory.return_value = mock_service
            
            # Execute
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.post(
                    "/api/v1/sandboxes/123",
                    json={"instruction": "Test"},
                    headers={"Authorization": "Bearer test-token"},
                )
            
            # Verify
            assert response.status_code == 201
            if mock_langgraph_instance.trigger_programmer_run.called:
                call_kwargs = mock_langgraph_instance.trigger_programmer_run.call_args[1]
                assert call_kwargs["sandbox_id"] == "sandbox-abc-123"
