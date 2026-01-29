"""
Account model for OAuth provider accounts.
"""

from typing import Optional

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.db.base import Base


class AccountModel(Base):
    """Account model for OAuth provider accounts linked to users."""

    __tablename__ = "account"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(255), nullable=False)
    provider: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_account_id: Mapped[str] = mapped_column(String(255), nullable=False)
    refresh_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    access_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expires_at: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    token_type: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    scope: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    id_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    session_state: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Relationships
    user = relationship("UserModel", back_populates="accounts")

    # Constraints
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "provider_account_id",
            name="accounts_provider_provider_account_id_key",
        ),
        Index("idx_accounts_provider", "provider", "provider_account_id"),
        Index("idx_accounts_user_id", "user_id"),
    )

    def __repr__(self) -> str:
        return f"<Account(id={self.id}, provider='{self.provider}', user_id={self.user_id})>"
