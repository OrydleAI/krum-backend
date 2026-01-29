"""
Auth service for session validation.
"""

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.models.user import UserModel
from app.repositories.session_repository import SessionRepository
from app.repositories.user_repository import UserRepository


class AuthService:
    """Service for authentication operations."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.session_repo = SessionRepository(db)
        self.user_repo = UserRepository(db)

    async def validate_session(
        self, session_token: str
    ) -> Optional[dict]:
        """
        Validate session token and return user info.
        
        Args:
            session_token: Session token from NextAuth
            
        Returns:
            Dict with user info if valid, None otherwise
        """
        # Check if session is valid
        if not await self.session_repo.is_valid(session_token):
            return None

        # Get user from session
        user = await self.user_repo.get_by_session_token(session_token)
        if not user:
            return None

        return {
            "valid": True,
            "user_id": user.id,
            "email": user.email,
            "name": user.name,
            "email_verified": user.email_verified,
        }
