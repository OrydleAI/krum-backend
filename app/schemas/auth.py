"""
Auth response schemas.
"""

from pydantic import BaseModel, EmailStr


class ValidateSessionResponse(BaseModel):
    """Response for session validation."""

    valid: bool
    user_id: int
    email: EmailStr
    name: str | None = None
    email_verified: bool

    model_config = {
        "json_schema_extra": {
            "example": {
                "valid": True,
                "user_id": 1,
                "email": "user@example.com",
                "name": "John Doe",
                "email_verified": True,
            }
        }
    }
