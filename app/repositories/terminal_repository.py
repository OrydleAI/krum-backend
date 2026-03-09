"""Repository for terminal session and event data access."""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.models.terminal_session import (
    TerminalEventModel,
    TerminalSessionModel,
)


class TerminalRepository:
    """Data access layer for terminal sessions and events."""

    def __init__(self, db: AsyncSession):
        self.db = db

    # =========================================================================
    # Session CRUD
    # =========================================================================

    async def create_session(
        self,
        session_id: str,
        project_id: int,
        user_id: int,
        sandbox_id: str,
        title: str = "Terminal",
        shell: str = "/bin/bash",
        cwd: str = "/home/krum",
        cols: int = 120,
        rows: int = 24,
    ) -> TerminalSessionModel:
        """Create a new terminal session record."""
        now = datetime.now(timezone.utc)
        session = TerminalSessionModel(
            session_id=session_id,
            project_id=project_id,
            user_id=user_id,
            sandbox_id=sandbox_id,
            title=title,
            shell=shell,
            cwd=cwd,
            status="active",
            cols=cols,
            rows=rows,
            started_at=now,
            last_activity_at=now,
        )
        self.db.add(session)
        await self.db.flush()
        await self.db.refresh(session)
        return session

    async def get_by_session_id(
        self, session_id: str
    ) -> Optional[TerminalSessionModel]:
        """Get a terminal session by its unique session_id."""
        result = await self.db.execute(
            select(TerminalSessionModel).where(
                TerminalSessionModel.session_id == session_id
            )
        )
        return result.scalar_one_or_none()

    async def list_by_project(
        self,
        project_id: int,
        user_id: int,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> list[TerminalSessionModel]:
        """List terminal sessions for a project/user, newest first."""
        query = (
            select(TerminalSessionModel)
            .where(
                TerminalSessionModel.project_id == project_id,
                TerminalSessionModel.user_id == user_id,
            )
            .order_by(TerminalSessionModel.started_at.desc())
            .limit(limit)
        )
        if status:
            query = query.where(TerminalSessionModel.status == status)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def count_active(self, project_id: int, user_id: int) -> int:
        """Count active terminal sessions for a project/user."""
        result = await self.db.execute(
            select(func.count(TerminalSessionModel.id)).where(
                TerminalSessionModel.project_id == project_id,
                TerminalSessionModel.user_id == user_id,
                TerminalSessionModel.status == "active",
            )
        )
        return result.scalar_one()

    async def update_cwd(self, session_id: str, cwd: str) -> None:
        """Update the tracked working directory for a session."""
        await self.db.execute(
            update(TerminalSessionModel)
            .where(TerminalSessionModel.session_id == session_id)
            .values(
                cwd=cwd,
                last_activity_at=datetime.now(timezone.utc),
            )
        )

    async def update_activity(self, session_id: str) -> None:
        """Touch last_activity_at timestamp."""
        await self.db.execute(
            update(TerminalSessionModel)
            .where(TerminalSessionModel.session_id == session_id)
            .values(last_activity_at=datetime.now(timezone.utc))
        )

    async def close_session(
        self, session_id: str, exit_code: Optional[int] = None
    ) -> None:
        """Mark a terminal session as closed."""
        now = datetime.now(timezone.utc)
        await self.db.execute(
            update(TerminalSessionModel)
            .where(TerminalSessionModel.session_id == session_id)
            .values(
                status="closed",
                exit_code=exit_code,
                ended_at=now,
                last_activity_at=now,
            )
        )

    async def close_all_for_sandbox(self, sandbox_id: str) -> int:
        """Close all active sessions tied to a sandbox. Returns count closed."""
        result = await self.db.execute(
            select(TerminalSessionModel).where(
                TerminalSessionModel.sandbox_id == sandbox_id,
                TerminalSessionModel.status == "active",
            )
        )
        sessions = result.scalars().all()
        now = datetime.now(timezone.utc)
        for s in sessions:
            s.status = "closed"
            s.ended_at = now
            s.last_activity_at = now
        await self.db.flush()
        return len(sessions)

    # =========================================================================
    # Events (append-only log)
    # =========================================================================

    async def next_seq(self, session_id: str) -> int:
        """Get the next sequence number for an event."""
        result = await self.db.execute(
            select(func.coalesce(func.max(TerminalEventModel.seq), 0)).where(
                TerminalEventModel.session_id == session_id
            )
        )
        return result.scalar_one() + 1

    async def append_event(
        self,
        session_id: str,
        seq: int,
        event_type: str,
        stream: str,
        data: str,
    ) -> TerminalEventModel:
        """Append a terminal event to the log."""
        event = TerminalEventModel(
            session_id=session_id,
            seq=seq,
            event_type=event_type,
            stream=stream,
            data=data,
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(event)
        await self.db.flush()
        return event

    async def get_events(
        self,
        session_id: str,
        after_seq: int = 0,
        limit: int = 1000,
    ) -> list[TerminalEventModel]:
        """Get events for replay, optionally after a given sequence."""
        result = await self.db.execute(
            select(TerminalEventModel)
            .where(
                TerminalEventModel.session_id == session_id,
                TerminalEventModel.seq > after_seq,
            )
            .order_by(TerminalEventModel.seq.asc())
            .limit(limit)
        )
        return list(result.scalars().all())
