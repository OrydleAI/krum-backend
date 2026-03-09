"""
Session repository for session data access.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.models.session import SessionModel


class SessionRepository:
    """Repository for session data access."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_token(self, session_token: str) -> Optional[SessionModel]:
        """Get session by token."""
        result = await self.db.execute(
            select(SessionModel).where(SessionModel.session_token == session_token)
        )
        return result.scalar_one_or_none()

    async def is_valid(self, session_token: str) -> bool:
        """Check if session token is valid and not expired."""
        session = await self.get_by_token(session_token)
        if not session:
            return False
        
        return session.expires > datetime.now(timezone.utc)

    async def get_user_id(self, session_token: str) -> Optional[int]:
        """Get user ID from valid session token."""
        result = await self.db.execute(
            select(SessionModel.user_id)
            .where(SessionModel.session_token == session_token)
            .where(SessionModel.expires > datetime.now(timezone.utc))
        )
        return result.scalar_one_or_none()
