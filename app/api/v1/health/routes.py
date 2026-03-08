"""
Health check endpoints.
"""

from fastapi import APIRouter, status
from sqlalchemy import text

from app.api.deps import DBSessionDep
from app.core.config import settings
from app.schemas.common import HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Basic health check",
    description="Returns basic health status. Does not check dependencies.",
)
async def health_check() -> HealthResponse:
    """Basic liveness probe - does not check dependencies."""
    return HealthResponse(
        status="healthy",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
    )


@router.get(
    "/health/ready",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Readiness check",
    description="Checks if the application is ready to serve traffic (includes database check).",
)
async def readiness_check(db: DBSessionDep) -> HealthResponse:
    """Readiness probe - checks database connectivity."""
    try:
        await db.execute(text("SELECT 1"))
    except Exception as e:
        raise Exception(f"Database connection failed: {e}")

    return HealthResponse(
        status="ready",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
    )


@router.get(
    "/health/workers",
    status_code=status.HTTP_200_OK,
    summary="Worker health check",
    description="Returns health status of background workers.",
)
async def workers_health() -> dict:
    """Return health status for all background workers."""
    from app.workers import get_workers_health
    return get_workers_health()
