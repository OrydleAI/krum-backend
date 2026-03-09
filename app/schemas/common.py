"""
Common Pydantic schemas used across endpoints.
"""

from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Health check response."""

    status: Literal["healthy", "ready", "degraded", "unhealthy"] = Field(
        ..., description="Health status of the service"
    )
    service: str = Field(..., description="Service name")
    version: str = Field(..., description="Service version")
    environment: str = Field(..., description="Current environment")


class MessageResponse(BaseModel):
    """Generic message response."""

    message: str = Field(..., description="Response message")



