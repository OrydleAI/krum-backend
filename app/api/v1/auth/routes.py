"""
Auth routes for session validation.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.session import get_db
from app.schemas.auth import ValidateSessionResponse
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/validate",
    response_model=ValidateSessionResponse,
    summary="Validate NextAuth session token",
    description="""
    Validates a NextAuth session token against the database.
    
    **IMPORTANT**: Session token must be sent in the `X-Session-Token` header ONLY.
    Do NOT send it in the request body.
    
    This endpoint is used by the Next.js BFF layer to verify that a user's session
    is valid before proxying requests to the FastAPI backend.
    
    FastAPI does NOT issue tokens - it only validates tokens issued by NextAuth.
    """,
)
async def validate_session(
    x_session_token: Annotated[str, Header(alias="X-Session-Token")],
    db: AsyncSession = Depends(get_db),
) -> ValidateSessionResponse:
    """
    Validate session token from NextAuth.
    
    Args:
        x_session_token: Session token from NextAuth (header only)
        db: Database session
        
    Returns:
        Validation response with user info
        
    Raises:
        HTTPException: 401 if session is invalid
    """
    auth_service = AuthService(db)
    user_info = await auth_service.validate_session(x_session_token)
    
    if not user_info:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    return ValidateSessionResponse(**user_info)
