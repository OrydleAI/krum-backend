"""Terminal session model for tracking interactive terminal sessions."""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db.base import Base


class TerminalSessionModel(Base):
    """Tracks interactive terminal sessions bound to project sandboxes."""

    __tablename__ = "terminal_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("user.id", ondelete="CASCADE"),
        nullable=False,
    )
    sandbox_id: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="Terminal")
    shell: Mapped[str] = mapped_column(String(50), nullable=False, default="/bin/bash")
    cwd: Mapped[str] = mapped_column(String(500), nullable=False, default="/home/krum")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active"
    )  # active | closed
    exit_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cols: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    rows: Mapped[int] = mapped_column(Integer, nullable=False, default=24)

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    ended_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("idx_terminal_sessions_project_user", "project_id", "user_id"),
        Index("idx_terminal_sessions_status", "status"),
        Index("idx_terminal_sessions_sandbox", "sandbox_id"),
    )

    def __repr__(self) -> str:
        return (
            f"<TerminalSession(id={self.id}, session_id='{self.session_id}', "
            f"project_id={self.project_id}, status='{self.status}')>"
        )


class TerminalEventModel(Base):
    """Append-only log of terminal input/output events for replay."""

    __tablename__ = "terminal_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("terminal_sessions.session_id", ondelete="CASCADE"),
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # input | output | system
    stream: Mapped[str] = mapped_column(
        String(20), nullable=False, default="stdout"
    )  # stdout | stderr | stdin | system
    data: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        Index("idx_terminal_events_session_seq", "session_id", "seq"),
    )

    def __repr__(self) -> str:
        return (
            f"<TerminalEvent(session_id='{self.session_id}', "
            f"seq={self.seq}, type='{self.event_type}')>"
        )
