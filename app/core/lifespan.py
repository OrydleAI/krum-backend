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

    logger.info("Application startup complete")

    yield

    # --- SHUTDOWN ---
    logger.info("Shutting down KRUM Backend...")

    from app.workers import stop_workers
    await stop_workers()

    await close_db()
    logger.info("Application shutdown complete")
