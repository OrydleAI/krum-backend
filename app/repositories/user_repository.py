"""
User repository for data access operations.
"""

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.models.user import UserModel


class UserRepository:
    """Repository for user data access."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, user_id: int) -> Optional[UserModel]:
        """Get user by ID."""
        result = await self.db.execute(
            select(UserModel).where(UserModel.id == user_id)
        )
        return result.scalar_one_or_none()

    async def get_by_email(self, email: str) -> Optional[UserModel]:
        """Get user by email."""
        result = await self.db.execute(
            select(UserModel).where(UserModel.email == email)
        )
        return result.scalar_one_or_none()

    async def get_by_session_token(self, session_token: str) -> Optional[UserModel]:
        """
        Get user by session token.
        Joins session table to find active user.
        """
        from app.infrastructure.db.models.session import SessionModel
        from datetime import datetime, timezone

        result = await self.db.execute(
            select(UserModel)
            .join(SessionModel, SessionModel.user_id == UserModel.id)
            .where(SessionModel.session_token == session_token)
            .where(SessionModel.expires > datetime.now(timezone.utc))
        )
        return result.scalar_one_or_none()
