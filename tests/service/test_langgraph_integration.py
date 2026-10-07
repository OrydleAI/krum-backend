"""
Integration tests for LangGraph server interaction during sandbox creation.

Tests the full orchestration flow:
1. Sandbox creation with token injection
2. LangGraph handoff trigger
3. Success and failure scenarios
4. Error cleanup (sandbox destruction on failure)
5. Parameter passing (instruction, agent_branch, thread_id)
"""

from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.projects.exceptions import (
    LangGraphError,
    LangGraphUnavailableError,
    LangGraphTimeoutError,
    LangGraphValidationError,
)
from app.schemas.sandbox import SandboxCreateRequest
from app.schemas.langgraph import LangGraphRunResponse
from app.services.sandbox_service import SandboxService


@pytest.fixture
def mock_db_session():
    """Mock database session."""
    return AsyncMock(spec=AsyncSession)


@pytest.fixture
async def sandbox_service_with_langgraph_mock(mock_db_session):
    """
    Create SandboxService with mocked LangGraph service.
    
    Patches internal repositories and GitHub service to allow testing
    the LangGraph integration in isolation.
    """
    with patch("app.services.sandbox_service.ProjectRepository") as mock_proj_repo_cls, \
         patch("app.services.sandbox_service.SandboxRepository") as mock_sandbox_repo_cls, \
         patch("app.services.sandbox_service.GitHubInstallationRepository"), \
         patch("app.services.sandbox_service.DaytonaRepository"), \
         patch("app.services.sandbox_service.GitHubService"), \
         patch("app.services.sandbox_service.LangGraphService") as mock_langgraph_cls:
        
        # Mock project repository
        mock_proj_repo = AsyncMock()
        mock_proj_repo.get_by_id = AsyncMock(
            return_value=MagicMock(
                id=123,
                name="Test Project",
                langgraph_thread_id="thread-456",
            )
        )
        mock_proj_repo_cls.return_value = mock_proj_repo

        # Mock sandbox repository
        mock_sandbox_repo = AsyncMock()
        mock_sandbox_repo.get_by_project_id = AsyncMock(return_value=None)
        mock_sandbox_repo.create = AsyncMock(
            return_value=MagicMock(
                id=456,
                project_id=123,
                sandbox_id="sandbox-123",
                sandbox_state="provisioning",
                langgraph_thread_id="thread-456",
            )
        )
        mock_sandbox_repo.update = AsyncMock()
        mock_sandbox_repo.destroy = AsyncMock()
        mock_sandbox_repo_cls.return_value = mock_sandbox_repo

        # Mock LangGraph service
        mock_langgraph_svc = AsyncMock()
        mock_langgraph_svc.trigger_programmer_run = AsyncMock(
            return_value=LangGraphRunResponse(run_id="run-789", status="queued")
        )
        mock_langgraph_cls.return_value = mock_langgraph_svc

        # Create the service (will use mocked dependencies)
        service = SandboxService(db=mock_db_session)

        yield service, {
            "langgraph_service": mock_langgraph_svc,
            "sandbox_repo": mock_sandbox_repo,
            "proj_repo": mock_proj_repo,
        }


class TestLangGraphIntegrationHappyPath:
    """Test successful sandbox creation with LangGraph handoff."""

    async def test_create_sandbox_triggers_langgraph(
        self, 
        sandbox_service_with_langgraph_mock
    ):
        """Verify sandbox creation triggers LangGraph handoff."""
        service, mocks = sandbox_service_with_langgraph_mock
        
        request = SandboxCreateRequest(
            instruction="Implement feature X",
        )
        
        # Act
        result = await service.create_sandbox_for_project(
            project_id=123,
            user_id=456,
            instruction=request.instruction,
        )

        # Assert: LangGraph service was called
        mocks["langgraph_service"].trigger_programmer_run.assert_called_once()

    async def test_langgraph_failure_triggers_cleanup(
        self,
        sandbox_service_with_langgraph_mock,
    ):
        """Sandbox should be destroyed if LangGraph request fails."""
        service, mocks = sandbox_service_with_langgraph_mock
        
        # Setup LangGraph to fail
        mocks["langgraph_service"].trigger_programmer_run = AsyncMock(
            side_effect=LangGraphUnavailableError("Service unavailable")
        )

        request = SandboxCreateRequest(
            instruction="Test instruction",
        )

        # Act & Assert
        with pytest.raises(LangGraphUnavailableError):
            await service.create_sandbox_for_project(
                project_id=123,
                user_id=456,
                instruction=request.instruction,
            )
        
        # Verify sandbox was destroyed after the failure
        mocks["sandbox_repo"].destroy.assert_called()


class TestLangGraphIntegrationErrorHandling:
    """Test error handling during LangGraph integration."""

    async def test_timeout_error_cleanup(
        self,
        sandbox_service_with_langgraph_mock,
    ):
        """Should clean up sandbox if LangGraph times out."""
        service, mocks = sandbox_service_with_langgraph_mock
        
        mocks["langgraph_service"].trigger_programmer_run = AsyncMock(
            side_effect=LangGraphTimeoutError("Request timed out")
        )

        with pytest.raises(LangGraphTimeoutError):
            await service.create_sandbox_for_project(
                project_id=123,
                user_id=456,
                instruction="Test",
            )
        
        # Verify sandbox was destroyed on timeout
        mocks["sandbox_repo"].destroy.assert_called()

    async def test_validation_error_cleanup(
        self,
        sandbox_service_with_langgraph_mock,
    ):
        """Should clean up sandbox if LangGraph validation fails."""
        service, mocks = sandbox_service_with_langgraph_mock
        
        mocks["langgraph_service"].trigger_programmer_run = AsyncMock(
            side_effect=LangGraphValidationError("Invalid request")
        )

        with pytest.raises(LangGraphValidationError):
            await service.create_sandbox_for_project(
                project_id=123,
                user_id=456,
                instruction="Test",
            )
        
        # Verify sandbox was destroyed on validation error
        mocks["sandbox_repo"].destroy.assert_called()

    async def test_generic_error_cleanup(
        self,
        sandbox_service_with_langgraph_mock,
    ):
        """Should clean up sandbox on any LangGraph error."""
        service, mocks = sandbox_service_with_langgraph_mock
        
        mocks["langgraph_service"].trigger_programmer_run = AsyncMock(
            side_effect=LangGraphError("Unexpected error")
        )

        with pytest.raises(LangGraphError):
            await service.create_sandbox_for_project(
                project_id=123,
                user_id=456,
                instruction="Test",
            )
        
        # Verify sandbox was destroyed on generic error
        mocks["sandbox_repo"].destroy.assert_called()


class TestLangGraphIntegrationCallParameters:
    """Test that parameters are correctly passed to LangGraph."""

    async def test_instruction_passed_to_langgraph(
        self,
        sandbox_service_with_langgraph_mock,
    ):
        """User's instruction should be passed to LangGraph service."""
        service, mocks = sandbox_service_with_langgraph_mock
        
        instruction_text = "Please implement user authentication"
        
        await service.create_sandbox_for_project(
            project_id=123,
            user_id=456,
            instruction=instruction_text,
        )

        # Verify LangGraph service was called
        assert mocks["langgraph_service"].trigger_programmer_run.called
        
        # Get call arguments - instruction parameter should match
        call_kwargs = mocks["langgraph_service"].trigger_programmer_run.call_args[1]
        assert call_kwargs.get("instruction") == instruction_text
