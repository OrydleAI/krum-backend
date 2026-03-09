"""
Sandbox repository for data access operations.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.models.project_sandbox import ProjectSandboxModel


class SandboxRepository:
    """Repository for sandbox data access."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self,
        project_id: int,
        sandbox_id: str,
        sandbox_state: str = "pending",
        resources: Optional[dict] = None,
        workspace_path: str = "/workspace",
        auto_stop_minutes: int = 60,
    ) -> ProjectSandboxModel:
        """Create a new sandbox record."""
        sandbox = ProjectSandboxModel(
            project_id=project_id,
            sandbox_id=sandbox_id,
            sandbox_state=sandbox_state,
            resources=resources or {"cpu": 2, "memory": 4, "disk": 20},
            workspace_path=workspace_path,
            auto_stop_minutes=auto_stop_minutes,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            last_accessed_at=datetime.now(timezone.utc),
        )
        self.db.add(sandbox)
        await self.db.flush()
        await self.db.refresh(sandbox)
        return sandbox

    async def get_by_sandbox_id(
        self, sandbox_id: str
    ) -> Optional[ProjectSandboxModel]:
        """Get sandbox by Daytona sandbox ID."""
        result = await self.db.execute(
            select(ProjectSandboxModel).where(
                ProjectSandboxModel.sandbox_id == sandbox_id
            )
        )
        return result.scalar_one_or_none()

    async def get_by_project_id(
        self, project_id: int
    ) -> Optional[ProjectSandboxModel]:
        """Get sandbox by project ID."""
        result = await self.db.execute(
            select(ProjectSandboxModel).where(
                ProjectSandboxModel.project_id == project_id
            )
        )
        return result.scalar_one_or_none()

    async def update(
        self, sandbox_id: str, data: dict
    ) -> Optional[ProjectSandboxModel]:
        """Update sandbox fields by sandbox_id.

        Args:
            sandbox_id: Daytona sandbox ID.
            data: Dictionary of fields to update.

        Returns:
            Updated sandbox record, or None if not found.
        """
        data["updated_at"] = datetime.now(timezone.utc)
        await self.db.execute(
            update(ProjectSandboxModel)
            .where(ProjectSandboxModel.sandbox_id == sandbox_id)
            .values(**data)
        )
        return await self.get_by_sandbox_id(sandbox_id)

    async def update_state(
        self, sandbox_id: str, state: str, error_message: Optional[str] = None
    ) -> None:
        """Update sandbox state."""
        values = {
            "sandbox_state": state,
            "updated_at": datetime.now(timezone.utc),
        }
        if error_message:
            values["error_message"] = error_message
        
        await self.db.execute(
            update(ProjectSandboxModel)
            .where(ProjectSandboxModel.sandbox_id == sandbox_id)
            .values(**values)
        )

    async def update_last_accessed(self, sandbox_id: str) -> None:
        """Update sandbox's last accessed timestamp."""
        await self.db.execute(
            update(ProjectSandboxModel)
            .where(ProjectSandboxModel.sandbox_id == sandbox_id)
            .values(
                last_accessed_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
        )

    async def delete(self, sandbox_id: str) -> None:
        """Delete sandbox record."""
        result = await self.db.execute(
            select(ProjectSandboxModel).where(
                ProjectSandboxModel.sandbox_id == sandbox_id
            )
        )
        sandbox = result.scalar_one_or_none()
        if sandbox:
            await self.db.delete(sandbox)
            await self.db.flush()

    async def update_state_cache(
        self, sandbox_id: str, state: str
    ) -> None:
        """Update sandbox state with fresh timestamp for caching."""
        await self.db.execute(
            update(ProjectSandboxModel)
            .where(ProjectSandboxModel.sandbox_id == sandbox_id)
            .values(
                sandbox_state=state,
                state_checked_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
        )

    async def increment_failure_count(self, sandbox_id: str) -> None:
        """Increment failure counter for circuit breaker."""
        await self.db.execute(
            update(ProjectSandboxModel)
            .where(ProjectSandboxModel.sandbox_id == sandbox_id)
            .values(
                failure_count=ProjectSandboxModel.failure_count + 1,
                last_failure_at=datetime.now(timezone.utc),
                sandbox_state="failed",
                state_checked_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
        )

    async def reset_failure_count(self, sandbox_id: str) -> None:
        """Reset failure counter after successful operation."""
        await self.db.execute(
            update(ProjectSandboxModel)
            .where(ProjectSandboxModel.sandbox_id == sandbox_id)
            .values(
                failure_count=0,
                last_failure_at=None,
                updated_at=datetime.now(timezone.utc),
            )
        )
