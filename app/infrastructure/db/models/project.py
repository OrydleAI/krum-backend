"""
Project model for user projects.
"""

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.db.base import Base


def _default_arch_canvas_data() -> dict[str, Any]:
    return {
        "version": 2,
        "nodes": {},
        "edges": {},
        # Legacy compatibility only; canonical sticky notes are view-scoped.
        "stickyNotes": {},
        "views": {
            "view_default": {
                "id": "view_default",
                "name": "Main View",
                "nodeIds": [],
                "edgeIds": [],
                "stickyNotes": {},
                "layout": {},
                "groupState": {},
                "scopeNodeId": None,
                "meta": {
                    "canvas": {
                        "zoom": 1,
                        "pan": {"x": 0, "y": 0},
                    }
                },
            }
        },
        "activeViewId": "view_default",
    }


class ProjectModel(Base):
    """Project model representing user projects."""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc)
    )
    latest_thread_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    langgraph_thread_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sandbox_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    arch_canvas_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=_default_arch_canvas_data
    )
    arch_canvas_version: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    github_owner: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )
    github_repo_name: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )

    # Relationships
    user = relationship("UserModel", back_populates="projects")
    threads = relationship(
        "ProjectThreadModel", 
        back_populates="project", 
        cascade="all, delete",
        foreign_keys="ProjectThreadModel.project_id"
    )
    sandbox = relationship(
        "ProjectSandboxModel",
        back_populates="project",
        cascade="all, delete",
        uselist=False,
        foreign_keys="ProjectSandboxModel.project_id"
    )

    # Indexes
    __table_args__ = (Index("idx_projects_user_id", "user_id"),)

    def __repr__(self) -> str:
        return f"<Project(id={self.id}, name='{self.name}', user_id={self.user_id})>"
