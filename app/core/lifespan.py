"""
Application lifespan management.

Handles startup and shutdown events for the FastAPI application.
Used for initializing and cleaning up resources like database connections,
background tasks, etc.
"""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI

from app.core.logging import get_logger

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan context manager for startup/shutdown."""
    # Import here to avoid circular imports
    from app.infrastructure.db.session import close_db, init_db
    
    # Import all models to register them with SQLAlchemy
    # This must happen before init_db() is called
    from app.infrastructure.db.models import (  # noqa: F401
        AccountModel,
        CommandAuditModel,
        ProjectModel,
        ProjectSandboxModel,
        ProjectThreadModel,
        SessionModel,
        UserModel,
        VerificationTokenModel,
    )
    
    # --- STARTUP ---
    logger.info("Starting up KRUM Backend...")
    await init_db()

    from app.workers import start_workers
    start_workers()
    
    # Initialize AsyncDaytona (optional - sandbox features disabled without API key)
    try:
        from app.infrastructure.daytona.client import get_async_daytona_client
        await get_async_daytona_client()
    except ValueError as e:
        logger.warning("Daytona not configured: %s. Sandbox features will be unavailable.", e)

    logger.info("Application startup complete")

    yield

    # --- SHUTDOWN ---
    logger.info("Shutting down KRUM Backend...")

    from app.workers import stop_workers
    await stop_workers()

    # Close AsyncDaytona (if it was initialized)
    try:
        from app.infrastructure.daytona.client import close_daytona_client
        await close_daytona_client()
    except Exception:
        pass

    await close_db()
    logger.info("Application shutdown complete")
