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
        alias="SECRET_KEY",
        description="Secret key for signing tokens. Generate with: openssl rand -hex 32",
    )

    @field_validator("secret_key", mode="before")
    @classmethod
    def validate_secret_key(cls, v: str | None) -> str:
        """Ensure SECRET_KEY is explicitly set and not the old insecure default."""
        insecure = "change-me-in-production-use-openssl-rand-hex-32"
        if not v or v == insecure:
            raise ValueError(
                "SECRET_KEY environment variable is required. "
                "Generate a secure key with: openssl rand -hex 32"
            )
        return v
    access_token_expire_minutes: int = Field(
        default=30, alias="ACCESS_TOKEN_EXPIRE_MINUTES"
    )
    refresh_token_expire_days: int = Field(
        default=7, alias="REFRESH_TOKEN_EXPIRE_DAYS"
    )
    algorithm: str = Field(default="HS256", alias="ALGORITHM")

    # Service-to-Service Auth
    langgraph_service_key: str = Field(
        default="",
        alias="LANGGRAPH_SERVICE_KEY",
        description="Shared secret for LangGraph-to-Backend service auth. Required in production.",
    )
    langgraph_base_url: str = Field(
        default="",
        alias="LANGGRAPH_BASE_URL",
        description="LangGraph server base URL for backend-initiated run handoff.",
    )
    langgraph_request_timeout_seconds: int = Field(
        default=30,
        alias="LANGGRAPH_REQUEST_TIMEOUT_SECONDS",
        description="Timeout for individual LangGraph API calls in seconds.",
    )
    langgraph_max_retries: int = Field(
        default=3,
        alias="LANGGRAPH_MAX_RETRIES",
        description="Maximum number of retries for transient LangGraph failures (exponential backoff).",
    )
    langgraph_circuit_breaker_threshold: int = Field(
        default=5,
        alias="LANGGRAPH_CIRCUIT_BREAKER_THRESHOLD",
        description="Consecutive LangGraph failures before circuit breaker trips and fails fast.",
    )

    # GitHub App Integration
    github_app_id: str = Field(
        default="",
        alias="GITHUB_APP_ID",
        description="GitHub App ID used to mint app JWTs.",
    )
    github_app_private_key: str = Field(
        default="",
        alias="GITHUB_APP_PRIVATE_KEY",
        description="GitHub App private key PEM used to sign app JWTs.",
    )
    github_webhook_secret: str = Field(
        default="",
        alias="GITHUB_WEBHOOK_SECRET",
        description="Webhook secret used to validate GitHub webhook signatures.",
    )
    github_api_base_url: str = Field(
        default="https://api.github.com",
        alias="GITHUB_API_BASE_URL",
        description="GitHub REST API base URL.",
    )
    github_completion_pr_base_branch: str = Field(
        default="main",
        alias="GITHUB_COMPLETION_PR_BASE_BRANCH",
        description="Target branch for completion PRs created from agent branches (e.g., 'main', 'develop').",
    )
    github_completion_pr_labels: list[str] = Field(
        default=["ai-generated", "agent-completion"],
        alias="GITHUB_COMPLETION_PR_LABELS",
        description="Labels to apply to PRs created on agent completion (comma-separated or JSON array).",
    )

    # Frontend
    frontend_url: str = Field(default="http://localhost:3000", alias="FRONTEND_URL")

    # Redis
    redis_url: str = Field(
        default="",
        alias="REDIS_URL",
        description="Redis URL for shared caching. Empty string disables Redis (falls back to in-memory).",
    )
    github_token_rate_limit_per_hour: int = Field(
        default=60,
        alias="GITHUB_TOKEN_RATE_LIMIT_PER_HOUR",
        description="Per-installation GitHub token issuance limit per hour.",
    )

    # Background Workers
    sandbox_cleanup_queue_name: str = Field(
        default="sandbox_destruction",
        alias="SANDBOX_CLEANUP_QUEUE_NAME",
        description="Queue name for async sandbox destruction jobs.",
    )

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

    # Workers
    worker_enabled: bool = Field(
        default=True,
        alias="WORKER_ENABLED",
        description="Enable background workers",
    )
    worker_sandbox_cleanup_interval: int = Field(
        default=300,
        alias="WORKER_SANDBOX_CLEANUP_INTERVAL",
        description="Sandbox cleanup check interval in seconds",
    )
    worker_sandbox_idle_timeout: int = Field(
        default=60,
        alias="WORKER_SANDBOX_IDLE_TIMEOUT",
        description="Minutes of inactivity before a sandbox is stopped",
    )
    worker_project_deletion_interval: int = Field(
        default=60,
        alias="WORKER_PROJECT_DELETION_INTERVAL",
        description="Project deletion check interval in seconds",
    )
    worker_health_monitor_interval: int = Field(
        default=600,
        alias="WORKER_HEALTH_MONITOR_INTERVAL",
        description="Health monitor check interval in seconds",
    )
    worker_max_retries: int = Field(
        default=3,
        alias="WORKER_MAX_RETRIES",
        description="Max consecutive retries before backing off",
    )
    worker_retry_delay: int = Field(
        default=30,
        alias="WORKER_RETRY_DELAY",
        description="Base retry delay in seconds (multiplied by attempt number)",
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

    @field_validator("github_completion_pr_labels", mode="before")
    @classmethod
    def parse_github_pr_labels(cls, v: str | list[str]) -> list[str]:
        """Parse GitHub PR labels from JSON array or comma-separated string."""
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
            return [label.strip() for label in v.split(",")]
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
