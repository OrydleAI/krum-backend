"""
GitHub installation model for GitHub App integration metadata.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db.base import Base


class GitHubInstallationModel(Base):
    """GitHub App installation metadata for a user."""

    __tablename__ = "github_installations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    installation_id: Mapped[int] = mapped_column(
        BigInteger, unique=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    org_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    repo_selection: Mapped[Optional[list[str]]] = mapped_column(
        ARRAY(Text), nullable=True
    )
    installed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("idx_github_installations_user_id", "user_id"),
        Index("idx_github_installations_revoked_at", "revoked_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<GitHubInstallation(id={self.id}, installation_id={self.installation_id}, "
            f"user_id={self.user_id})>"
        )
