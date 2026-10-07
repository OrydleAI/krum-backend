"""
GitHub installation repository for data access operations.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.models.github_installation import GitHubInstallationModel


class GitHubInstallationRepository:
    """Repository for GitHub installation metadata."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_or_update(
        self,
        *,
        installation_id: int,
        user_id: int,
        org_name: Optional[str] = None,
        repo_selection: Optional[list[str]] = None,
    ) -> GitHubInstallationModel:
        """Create installation record or update an existing one."""
        existing = await self.get_by_installation_id(installation_id)
        if existing:
            existing.user_id = user_id
            existing.org_name = org_name
            existing.repo_selection = repo_selection
            existing.revoked_at = None
            existing.updated_at = datetime.now(timezone.utc)  # Track when reinstalled
            await self.db.flush()
            await self.db.refresh(existing)
            return existing

        model = GitHubInstallationModel(
            installation_id=installation_id,
            user_id=user_id,
            org_name=org_name,
            repo_selection=repo_selection,
            installed_at=datetime.now(timezone.utc),
        )
        self.db.add(model)
        await self.db.flush()
        await self.db.refresh(model)
        return model

    async def get_by_installation_id(
        self, installation_id: int
    ) -> Optional[GitHubInstallationModel]:
        """Get installation by GitHub installation ID."""
        result = await self.db.execute(
            select(GitHubInstallationModel).where(
                GitHubInstallationModel.installation_id == installation_id
            )
        )
        return result.scalar_one_or_none()

    async def get_active_by_user_id(
        self, user_id: int
    ) -> list[GitHubInstallationModel]:
        """Get all active (non-revoked) installations for a user."""
        result = await self.db.execute(
            select(GitHubInstallationModel)
            .where(GitHubInstallationModel.user_id == user_id)
            .where(GitHubInstallationModel.revoked_at.is_(None))
            .order_by(GitHubInstallationModel.installed_at.desc())
        )
        return list(result.scalars().all())

    async def mark_revoked(self, installation_id: int) -> bool:
        """Mark an installation as revoked. Returns False if not found."""
        existing = await self.get_by_installation_id(installation_id)
        if not existing:
            return False

        existing.revoked_at = datetime.now(timezone.utc)
        await self.db.flush()
        return True
