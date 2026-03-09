"""
FastAPI dependencies for cross-cutting concerns.
"""

import hmac
from typing import Annotated, Optional

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.infrastructure.db.session import get_db_session
from app.infrastructure.db.models.user import UserModel

DBSessionDep = Annotated[AsyncSession, Depends(get_db_session)]


async def verify_service_key(
    x_service_key: Annotated[Optional[str], Header(alias="X-Service-Key")] = None,
) -> None:
    """Validate that the request carries a valid service-to-service key.

    Used to protect internal endpoints (e.g. /tools/) that should only be
    called by trusted backend services like krum-langgraph.
    """
    expected = get_settings().langgraph_service_key

    # In development, skip auth if no key is configured
    if not expected:
        return

    if not x_service_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Service-Key header",
        )

    if not hmac.compare_digest(x_service_key, expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid service key",
        )


async def get_current_user_from_headers(
    x_user_id: Annotated[Optional[str], Header(alias="X-User-ID")] = None,
    x_user_email: Annotated[Optional[str], Header(alias="X-User-Email")] = None,
    db: AsyncSession = Depends(get_db_session),
) -> UserModel:
    """
    Dependency to get current user from trusted BFF headers.
    
    The Next.js BFF validates the JWT session and passes user info
    via trusted headers. This is secure because:
    1. FastAPI only accepts requests from the BFF (CORS restricted)
    2. The BFF is server-side and validates the session
    
    Args:
        x_user_id: User ID from BFF (validated JWT)
        x_user_email: User email from BFF (validated JWT)
        db: Database session
        
    Returns:
        Current user model
        
    Raises:
        HTTPException: 401 if user info is missing or user not found
    """
    from app.repositories.user_repository import UserRepository
    
    if not x_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    try:
        user_id = int(x_user_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user ID",
        )
    
    # Get user from database
    user_repo = UserRepository(db)
    user = await user_repo.get_by_id(user_id)
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    
    return user


# Type alias for current user dependency
CurrentUser = Annotated[UserModel, Depends(get_current_user_from_headers)]

# Alias for backward compatibility
CurrentUserDep = CurrentUser

