"""Core module for application-wide concerns."""

from app.core.config import get_settings, settings
from app.core.logging import get_logger, setup_logging

__all__ = [
    "settings",
    "get_settings",
    "get_logger",
    "setup_logging",
]
