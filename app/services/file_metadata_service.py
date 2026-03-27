"""
File metadata service for sandbox file type management.
"""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.sandbox_file_repository import SandboxFileRepository
from app.infrastructure.db.models.sandbox_file import SandboxFileModel

logger = logging.getLogger(__name__)


class FileMetadataService:
    """Service for managing sandbox file metadata (temporary vs persistent)."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.file_repo = SandboxFileRepository(db)

    async def mark_file(
        self,
        project_id: int,
        sandbox_id: int,
        path: str,
        file_type: str = "temporary",
    ) -> SandboxFileModel:
        """Register or update file metadata."""
        record = await self.file_repo.upsert_metadata(
            project_id=project_id,
            sandbox_id=sandbox_id,
            path=path,
            file_type=file_type,
        )
        await self.db.commit()
        return record

    async def promote_to_persistent(
        self, sandbox_id: int, path: str
    ) -> SandboxFileModel:
        """
        Promote a file from temporary to persistent.

        Raises:
            ValueError: If the file is not found.
        """
        record = await self.file_repo.promote(sandbox_id, path)
        if record is None:
            raise ValueError(f"File not found: {path}")
        await self.db.commit()
        return record

    async def cleanup_temporary(self, sandbox_id: int) -> int:
        """Delete all temporary file records for a sandbox. Returns count deleted."""
        count = await self.file_repo.delete_temporary(sandbox_id)
        await self.db.commit()
        logger.info(
            "Cleaned up %d temporary file records for sandbox %s",
            count,
            sandbox_id,
        )
        return count

    async def list_files(
        self, sandbox_id: int
    ) -> list[SandboxFileModel]:
        """List all file metadata for a sandbox."""
        return await self.file_repo.list_by_sandbox(sandbox_id)
