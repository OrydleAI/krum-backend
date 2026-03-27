"""
Sandbox file metadata model for tracking file types (temporary/persistent).
"""

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.db.base import Base


class SandboxFileModel(Base):
    """Tracks per-file metadata (temporary vs persistent) within a sandbox."""

    __tablename__ = "sandbox_files"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    sandbox_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("project_sandboxes.id", ondelete="CASCADE"),
        nullable=False,
    )
    path: Mapped[str] = mapped_column(Text, nullable=False)
    file_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="temporary"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    promoted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationships
    project = relationship("ProjectModel")
    sandbox = relationship("ProjectSandboxModel", back_populates="files")

    # Indexes
    __table_args__ = (
        Index("idx_sandbox_files_sandbox_id", "sandbox_id"),
        Index("idx_sandbox_files_file_type", "file_type"),
    )

    def __repr__(self) -> str:
        return (
            f"<SandboxFile(id={self.id}, sandbox_id={self.sandbox_id}, "
            f"path='{self.path}', file_type='{self.file_type}')>"
        )
