"""
Database models package.

Import all models here to ensure they are registered with SQLAlchemy.
"""

from app.infrastructure.db.models.account import AccountModel
from app.infrastructure.db.models.github_installation import GitHubInstallationModel
from app.infrastructure.db.models.project import ProjectModel
from app.infrastructure.db.models.project_sandbox import ProjectSandboxModel
from app.infrastructure.db.models.project_thread import ProjectThreadModel
from app.infrastructure.db.models.session import SessionModel
from app.infrastructure.db.models.terminal_session import (
    TerminalEventModel,
    TerminalSessionModel,
)
from app.infrastructure.db.models.user import UserModel
from app.infrastructure.db.models.verification_token import VerificationTokenModel

__all__ = [
    "UserModel",
    "AccountModel",
    "GitHubInstallationModel",
    "SessionModel",
    "VerificationTokenModel",
    "ProjectModel",
    "ProjectThreadModel",
    "ProjectSandboxModel",
    "TerminalSessionModel",
    "TerminalEventModel",
]
