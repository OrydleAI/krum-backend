"""
Core configuration module.

Handles all application settings using pydantic-settings.
Loads from environment variables and .env files.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application settings.
    
    All settings are loaded from environment variables or .env file.
    Settings are validated using Pydantic.
    
    Architectural principle: Configuration is immutable at runtime.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = Field(default="KRUM Backend", alias="APP_NAME")
    app_version: str = Field(default="0.1.0", alias="APP_VERSION")
    environment: Literal["local", "staging", "production"] = Field(
        default="local", alias="ENVIRONMENT"
    )
    debug: bool = Field(default=False, alias="DEBUG")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # Server
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8000, alias="PORT")
    reload: bool = Field(default=False, alias="RELOAD")

    # CORS
    cors_origins: list[str] = Field(
        default=["http://localhost:3000"], alias="CORS_ORIGINS"
    )
    cors_credentials: bool = Field(default=True, alias="CORS_CREDENTIALS")

    # Database - Async (for SQLAlchemy)
    database_url: PostgresDsn = Field(
        default="postgresql+asyncpg://user:password@localhost:5432/krum",
        alias="DATABASE_URL",
    )
    database_pool_size: int = Field(default=20, alias="DATABASE_POOL_SIZE")
    database_max_overflow: int = Field(default=10, alias="DATABASE_MAX_OVERFLOW")
    database_pool_timeout: int = Field(default=30, alias="DATABASE_POOL_TIMEOUT")
    database_pool_recycle: int = Field(default=3600, alias="DATABASE_POOL_RECYCLE")
    database_echo: bool = Field(default=False, alias="DATABASE_ECHO")

    # Security
    secret_key: str = Field(
        default="change-me-in-production-use-openssl-rand-hex-32",
        alias="SECRET_KEY",
    )
    access_token_expire_minutes: int = Field(
        default=30, alias="ACCESS_TOKEN_EXPIRE_MINUTES"
    )
    refresh_token_expire_days: int = Field(
        default=7, alias="REFRESH_TOKEN_EXPIRE_DAYS"
    )
    algorithm: str = Field(default="HS256", alias="ALGORITHM")

    # Frontend
    frontend_url: str = Field(default="http://localhost:3000", alias="FRONTEND_URL")

    # Daytona
    daytona_api_key: str = Field(
        default="", 
        alias="DAYTONA_API_KEY",
        description="Daytona API key for sandbox management",
    )
    daytona_api_url: str = Field(
        default="https://app.daytona.io/api",
        alias="DAYTONA_API_URL",
        description="Daytona API URL",
    )
    daytona_target: str = Field(
        default="us",
        alias="DAYTONA_TARGET",
        description="Daytona target region (us, eu)",
    )
    daytona_default_snapshot: str = Field(
        default="daytonaio/ai-starter:latest",
        alias="DAYTONA_DEFAULT_SNAPSHOT",
        description="Default snapshot image for sandboxes",
    )
    daytona_auto_stop_interval: int = Field(
        default=15,
        alias="DAYTONA_AUTO_STOP_INTERVAL",
        description="Auto-stop interval in minutes",
    )
    sandbox_work_dir: str = Field(
        default="/home/krum",
        alias="SANDBOX_WORK_DIR",
        description="Working directory to create in sandbox",
    )
    
    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: str | list[str]) -> list[str]:
        """Parse CORS origins from JSON array or comma-separated string."""
        import json
        
        if isinstance(v, str):
            # Try to parse as JSON first
            v = v.strip()
            if v.startswith("["):
                try:
                    return json.loads(v)
                except json.JSONDecodeError:
                    pass
            # Fall back to comma-separated
            return [origin.strip() for origin in v.split(",")]
        return v

    @property
    def is_production(self) -> bool:
        """Check if running in production environment."""
        return self.environment == "production"

    @property
    def is_development(self) -> bool:
        """Check if running in development environment."""
        return self.environment in ("local", "staging")


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


# Convenience export
settings = get_settings()
