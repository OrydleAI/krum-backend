"""Pydantic schemas for API request/response validation."""

from app.schemas.common import (
    HealthResponse,
    MessageResponse,
)

__all__ = [
    "HealthResponse",
    "MessageResponse",
]
