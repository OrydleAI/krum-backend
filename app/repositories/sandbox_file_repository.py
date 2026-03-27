"""
Sandbox file metadata repository for data access operations.
"""

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.models.sandbox_file import SandboxFileModel


class SandboxFileRepository:
    """Repository for sandbox file metadata access."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def upsert_metadata(
        self,
        project_id: int,
        sandbox_id: int,
        path: str,
        file_type: str = "temporary",
    ) -> SandboxFileModel:
        """Insert or update file metadata (ON CONFLICT update file_type)."""
        now = datetime.now(timezone.utc)
        stmt = (
            pg_insert(SandboxFileModel)
            .values(
                project_id=project_id,
                sandbox_id=sandbox_id,
                path=path,
                file_type=file_type,
                created_at=now,
            )
            .on_conflict_do_update(
                index_elements=["sandbox_id", "path"],
                set_={"file_type": file_type},
            )
            .returning(SandboxFileModel)
        )
        result = await self.db.execute(stmt)
        return result.scalar_one()

    async def promote(
        self, sandbox_id: int, path: str
    ) -> Optional[SandboxFileModel]:
        """Promote a file to persistent. Returns None if not found."""
        now = datetime.now(timezone.utc)
        stmt = (
            update(SandboxFileModel)
            .where(
                SandboxFileModel.sandbox_id == sandbox_id,
                SandboxFileModel.path == path,
            )
            .values(file_type="persistent", promoted_at=now)
            .returning(SandboxFileModel)
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def delete_temporary(self, sandbox_id: int) -> int:
        """Delete all temporary file records for a sandbox. Returns count deleted."""
        stmt = (
            delete(SandboxFileModel)
            .where(
                SandboxFileModel.sandbox_id == sandbox_id,
                SandboxFileModel.file_type == "temporary",
            )
        )
        result = await self.db.execute(stmt)
        return result.rowcount

    async def list_by_sandbox(
        self, sandbox_id: int
    ) -> list[SandboxFileModel]:
        """List all file metadata for a sandbox."""
        result = await self.db.execute(
            select(SandboxFileModel).where(
                SandboxFileModel.sandbox_id == sandbox_id
            )
        )
        return list(result.scalars().all())
