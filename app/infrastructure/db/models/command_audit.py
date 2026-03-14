"""Command audit log model for tracking all terminal command executions."""

from datetime import datetime, timezone

from sqlalchemy import DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db.base import Base


class CommandAuditModel(Base):
    """Immutable audit log of every command executed in a terminal session.

    Persists: raw command, parsed command, timing, exit code, and security
    filter decision. Sensitive values matching SECRET|TOKEN|KEY|PASSWORD
    are redacted before write.

    Retention: 90 days default (configurable per enterprise plan).
    """

    __tablename__ = "command_audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_command: Mapped[str] = mapped_column(Text, nullable=False)
    parsed_command: Mapped[str] = mapped_column(Text, nullable=False)
    exit_code: Mapped[int] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=True)
    security_decision: Mapped[str] = mapped_column(
        String(20), nullable=False, default="ALLOWED"
    )  # ALLOWED | BLOCKED
    rule_matched: Mapped[str] = mapped_column(
        String(255), nullable=True
    )  # e.g. "blocked_exact:sudo" or "pattern:..."
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        Index("idx_audit_session", "session_id"),
        Index("idx_audit_user", "user_id"),
        Index("idx_audit_timestamp", "timestamp"),
        Index("idx_audit_security", "security_decision"),
    )

    def __repr__(self) -> str:
        return (
            f"<CommandAudit(session_id='{self.session_id}', "
            f"decision='{self.security_decision}', "
            f"cmd='{self.raw_command[:40]}')>"
        )
