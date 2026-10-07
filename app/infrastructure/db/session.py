"""
Async database session management.
"""

from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)
settings = get_settings()

# Global engine instance (initialized at startup)
_engine: AsyncEngine | None = None
_async_session_maker: async_sessionmaker[AsyncSession] | None = None
_db_available: bool = False  # Track degraded DB state
_db_error: Exception | None = None  # Store last DB error


def get_engine() -> AsyncEngine:
    """Get or create the async database engine."""
    global _engine

    if _engine is None:
        logger.info("Creating database engine...")
        _engine = create_async_engine(
            str(settings.database_url),
            echo=settings.database_echo,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout,
            pool_recycle=settings.database_pool_recycle,
            pool_pre_ping=True,  # Verify connections before using
        )
        logger.info("Database engine created")

    return _engine


def get_session_maker() -> async_sessionmaker[AsyncSession]:
    """Get or create the async session maker."""
    global _async_session_maker

    if _async_session_maker is None:
        engine = get_engine()
        _async_session_maker = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autocommit=False,
            autoflush=False,
        )

    return _async_session_maker


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Dependency for getting database session."""
    session_maker = get_session_maker()
    async with session_maker() as session:
        try:
            yield session
        except Exception as e:
            logger.error("Database session error: %s", e)
            await session.rollback()
            raise
        finally:
            await session.close()


# Alias for convenience
get_db = get_db_session


def is_db_available() -> bool:
    """Check if database is available (healthy)."""
    return _db_available


def get_db_error() -> Exception | None:
    """Get the last database error (useful for diagnostics)."""
    return _db_error


async def init_db() -> None:
    """Initialize database connection at startup with retry logic."""
    import asyncio
    from sqlalchemy import text
    
    global _db_available, _db_error
    
    logger.info("Initializing database...")
    
    # Create engine and session maker
    get_engine()
    get_session_maker()
    
    # Test connection with retries
    max_retries = 5
    retry_delay = 2  # seconds
    
    for attempt in range(1, max_retries + 1):
        try:
            session_maker = get_session_maker()
            async with session_maker() as session:
                await session.execute(text("SELECT 1"))
                logger.info("Database connection test successful")
                logger.info("Database initialized successfully")
                _db_available = True
                _db_error = None
                return
        except Exception as e:
            _db_error = e
            if attempt < max_retries:
                logger.warning(
                    f"Database connection attempt {attempt}/{max_retries} failed: {e}. "
                    f"Retrying in {retry_delay}s..."
                )
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 10)  # Exponential backoff, max 10s
            else:
                logger.error(
                    f"Database connection failed after {max_retries} attempts: {e}. "
                    "Starting in degraded mode - DB unavailable for requests."
                )
                _db_available = False
                # Check if fail-fast is enabled
                if getattr(settings, 'DATABASE_FAIL_FAST', False):
                    raise Exception(f"Database connection failed: {e}") from e
                # Otherwise allow app to start with degraded service
                return


async def close_db() -> None:
    """Close database connections at shutdown."""
    global _engine, _async_session_maker

    if _engine:
        logger.info("Closing database connections...")
        await _engine.dispose()
        _engine = None
        _async_session_maker = None
        logger.info("Database connections closed")
