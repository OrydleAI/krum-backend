"""
Project Thread model for LangGraph thread metadata.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.db.base import Base


class ProjectThreadModel(Base):
    """Project thread model for tracking LangGraph threads."""

    __tablename__ = "project_threads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    langgraph_thread_id: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False
    )
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    last_message_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    project = relationship("ProjectModel", back_populates="threads")

    # Indexes
    __table_args__ = (
        Index("idx_project_threads_langgraph_id", "langgraph_thread_id"),
        Index("idx_project_threads_latest", "project_id", "is_latest"),
        Index("idx_project_threads_project_id", "project_id"),
    )

    def __repr__(self) -> str:
        return f"<ProjectThread(id={self.id}, project_id={self.project_id}, langgraph_thread_id='{self.langgraph_thread_id}')>"
