"""
Project domain exceptions.
"""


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
