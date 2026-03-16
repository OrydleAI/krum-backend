"""
Project domain exceptions.
"""

from datetime import datetime
from typing import Any


class ProjectNotFoundError(Exception):
    """Raised when a project is not found."""

    pass


class ProjectAccessDeniedError(Exception):
    """Raised when a user tries to access a project they don't own."""

    pass


class ThreadNotFoundError(Exception):
    """Raised when a thread is not found."""

    pass


class SandboxNotFoundError(Exception):
    """Raised when a sandbox is not found."""

    pass


class SandboxUnhealthyError(Exception):
    """Raised when circuit breaker is tripped for a sandbox."""

    pass


class ArchVersionConflictError(Exception):
    """Raised when an arch canvas update uses a stale base version."""

    def __init__(
        self,
        project_id: int,
        current_version: int,
        current_data: dict[str, Any],
        updated_at: datetime,
    ):
        self.project_id = project_id
        self.current_version = current_version
        self.current_data = current_data
        self.updated_at = updated_at
        super().__init__("Arch canvas version conflict")


class LangGraphError(Exception):
    """Base exception for LangGraph-related failures."""
    pass


class LangGraphUnavailableError(LangGraphError):
    """LangGraph server is unreachable or circuit breaker is open."""
    pass


class LangGraphValidationError(LangGraphError):
    """LangGraph request validation failed (4xx response)."""
    pass


class LangGraphTimeoutError(LangGraphError):
    """LangGraph request timed out."""
    pass


class GitHubPRCreationError(Exception):
    """Base exception for GitHub PR creation failures."""
    pass


class GitHubPRAlreadyExistsError(GitHubPRCreationError):
    """PR already exists for the agent branch."""
    pass


class GitHubAuthError(GitHubPRCreationError):
    """GitHub authentication or authorization failed (invalid token, insufficient permissions)."""
    pass


class WebhookValidationError(Exception):
    """GitHub webhook payload validation failed (invalid signature or malformed payload)."""
    pass
