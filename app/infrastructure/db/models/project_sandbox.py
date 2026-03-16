"""
Project Sandbox model for Daytona sandbox metadata.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.db.base import Base


class ProjectSandboxModel(Base):
    """Project sandbox model for tracking Daytona sandboxes."""

    __tablename__ = "project_sandboxes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        Integer, 
        ForeignKey("projects.id", ondelete="CASCADE"), 
        unique=True,
        nullable=False
    )
    sandbox_id: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False
    )
    sandbox_state: Mapped[str] = mapped_column(
        String(50), nullable=False, default="pending"
    )
    daytona_snapshot: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    resources: Mapped[Optional[dict]] = mapped_column(
        JSON, 
        nullable=True, 
        default=lambda: {"cpu": 2, "disk": 20, "memory": 4}
    )
    workspace_path: Mapped[str] = mapped_column(
        String(500), nullable=False, default="/workspace"
    )
    error_message: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc)
    )
    last_accessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    state_checked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failure_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    last_failure_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    auto_stop_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    
    # GitHub Integration & Completion Tracking
    pr_url: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    completion_status: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationships
    project = relationship("ProjectModel", back_populates="sandbox")

    # Indexes
    __table_args__ = (
        Index("idx_project_sandboxes_project_id", "project_id"),
        Index("idx_project_sandboxes_sandbox_id", "sandbox_id"),
        Index("idx_project_sandboxes_state", "sandbox_state"),
    )

    def __repr__(self) -> str:
        return f"<ProjectSandbox(id={self.id}, project_id={self.project_id}, sandbox_id='{self.sandbox_id}', state='{self.sandbox_state}')>"
