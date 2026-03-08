"""Terminal session service.

Manages the lifecycle of interactive terminal sessions bound to sandboxes.
Each session tracks its own cwd and persists all I/O events for replay.

Every user command is wrapped in ``/bin/bash`` so that the sandbox behaves
like a real interactive shell (cd, env vars, pipes, redirects all work).
A unique sentinel is appended after the command so that the output can be
split into *user-visible output* and the *post-command cwd*.  An env file
is sourced / saved between commands so that ``export`` and friends persist
across separate exec() calls.
"""

import logging
import secrets
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.domain.projects.exceptions import ProjectNotFoundError, SandboxNotFoundError
from app.repositories.project_repository import ProjectRepository
from app.repositories.sandbox_repository import SandboxRepository
from app.repositories.terminal_repository import TerminalRepository
from app.repositories.daytona_repository import DaytonaRepository
from app.services.terminal_security import CommandSecurityError, validate_command

logger = logging.getLogger(__name__)

MAX_ACTIVE_TERMINALS_PER_PROJECT = 5
COMMAND_TIMEOUT = 30  # seconds

# Sentinel echoed after every command to split user output from cwd.
_CWD_MARKER = "<<<__KRUM_CWD_SENTINEL__>>>"


def _build_wrapped_command(command: str, session_id: str) -> str:
    """Wrap *command* for bash execution with env persistence + cwd capture.

    The wrapper:
    1. Sets ``TERM=xterm-256color`` so programs produce colour output.
    2. Sources the per-session env file (preserves ``export`` across calls).
    3. Runs the user's command.
    4. Saves the current exit-code.
    5. Dumps exported variables back to the env file.
    6. Prints a unique marker followed by ``pwd`` so we can extract the
       post-command working directory from the combined output.
    7. Exits with the original exit-code so that callers see the real status.
    """
    env_file = f"/tmp/.krum_env_{session_id}"
    # Standard single-quote escape: replace ' with '\''
    escaped = command.replace("'", "'\\''")
    return (
        f"/bin/bash -c '"
        f"export TERM=xterm-256color; "
        f"[ -f {env_file} ] && source {env_file} 2>/dev/null; "
        f"{escaped}; "
        f"__krum_ec=$?; "
        f"declare -x > {env_file} 2>/dev/null; "
        f"echo {_CWD_MARKER}; "
        f"pwd; "
        f"exit $__krum_ec"
        f"'"
    )


def _parse_command_output(raw: str, fallback_cwd: str) -> tuple:
    """Split raw exec output into (user_output, new_cwd).

    Everything before the last occurrence of ``_CWD_MARKER`` is user output.
    The line after it is the result of ``pwd``.  If the marker is absent
    (e.g. timeout or bash not found), we return the raw output unchanged
    and keep the previous cwd.
    """
    idx = raw.rfind(_CWD_MARKER)
    if idx < 0:
        return raw, fallback_cwd

    user_output = raw[:idx]
    if user_output.endswith("\n"):
        user_output = user_output[:-1]

    after = raw[idx + len(_CWD_MARKER):].strip()
    new_cwd = after.split("\n")[-1].strip() if after else fallback_cwd
    # Sanity-check: pwd always returns an absolute path
    if not new_cwd.startswith("/"):
        new_cwd = fallback_cwd
    return user_output, new_cwd


class TerminalSessionError(Exception):
    """Base exception for terminal operations."""


class TerminalNotFoundError(TerminalSessionError):
    """Terminal session not found."""


class TerminalLimitError(TerminalSessionError):
    """Too many active terminals."""


class TerminalClosedError(TerminalSessionError):
    """Operation on a closed terminal session."""


class TerminalService:
    """Service for terminal session lifecycle and command execution."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.project_repo = ProjectRepository(db)
        self.sandbox_repo = SandboxRepository(db)
        self.terminal_repo = TerminalRepository(db)
        self.daytona_repo = DaytonaRepository()

    # =========================================================================
    # Session lifecycle
    # =========================================================================

    async def create_session(
        self,
        project_id: int,
        user_id: int,
        title: str = "Terminal",
        shell: str = "/bin/bash",
        cols: int = 120,
        rows: int = 24,
    ) -> dict:
        """Create a new terminal session.

        Verifies project ownership, ensures sandbox is running, enforces
        the per-project terminal limit, then persists and returns the session.
        """
        # Ownership check
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        # Sandbox must exist
        sandbox_record = await self.sandbox_repo.get_by_project_id(project_id)
        if not sandbox_record:
            raise SandboxNotFoundError(
                f"No sandbox found for project {project_id}"
            )

        # Quota check
        active_count = await self.terminal_repo.count_active(project_id, user_id)
        if active_count >= MAX_ACTIVE_TERMINALS_PER_PROJECT:
            raise TerminalLimitError(
                f"Maximum {MAX_ACTIVE_TERMINALS_PER_PROJECT} active terminals per project"
            )

        settings = get_settings()
        session_id = secrets.token_hex(16)
        cwd = settings.sandbox_work_dir

        record = await self.terminal_repo.create_session(
            session_id=session_id,
            project_id=project_id,
            user_id=user_id,
            sandbox_id=sandbox_record.sandbox_id,
            title=title,
            shell=shell,
            cwd=cwd,
            cols=cols,
            rows=rows,
        )

        # Log system event
        seq = await self.terminal_repo.next_seq(session_id)
        await self.terminal_repo.append_event(
            session_id=session_id,
            seq=seq,
            event_type="system",
            stream="system",
            data=f"Terminal session started (shell={shell}, cwd={cwd})",
        )

        await self.db.commit()
        logger.info(
            "Terminal session %s created for project %d",
            session_id,
            project_id,
        )

        return self._session_to_dict(record)

    async def get_session(
        self, session_id: str, user_id: int
    ) -> dict:
        """Get a terminal session with ownership verification."""
        record = await self.terminal_repo.get_by_session_id(session_id)
        if not record or record.user_id != user_id:
            raise TerminalNotFoundError(f"Terminal session {session_id} not found")
        return self._session_to_dict(record)

    async def list_sessions(
        self,
        project_id: int,
        user_id: int,
        status: Optional[str] = None,
    ) -> list[dict]:
        """List terminal sessions for a project."""
        # Ownership check
        project = await self.project_repo.get_by_id(project_id, user_id)
        if not project:
            raise ProjectNotFoundError(f"Project {project_id} not found")

        records = await self.terminal_repo.list_by_project(
            project_id, user_id, status=status
        )
        return [self._session_to_dict(r) for r in records]

    async def close_session(
        self, session_id: str, user_id: int
    ) -> dict:
        """Close a terminal session."""
        record = await self.terminal_repo.get_by_session_id(session_id)
        if not record or record.user_id != user_id:
            raise TerminalNotFoundError(f"Terminal session {session_id} not found")

        if record.status == "closed":
            return self._session_to_dict(record)

        await self.terminal_repo.close_session(session_id, exit_code=0)

        seq = await self.terminal_repo.next_seq(session_id)
        await self.terminal_repo.append_event(
            session_id=session_id,
            seq=seq,
            event_type="system",
            stream="system",
            data="Terminal session closed by user",
        )
        await self.db.commit()

        logger.info("Terminal session %s closed", session_id)
        record = await self.terminal_repo.get_by_session_id(session_id)
        return self._session_to_dict(record)

    # =========================================================================
    # Command execution (the core interactive loop)
    # =========================================================================

    async def execute_command(
        self,
        session_id: str,
        user_id: int,
        command: str,
    ) -> dict:
        """Execute a command in the terminal session's sandbox.

        The command is wrapped in ``/bin/bash`` with environment persistence
        and a cwd sentinel so that ``cd``, ``export``, pipes, redirects and
        all other bash features work correctly across successive calls.

        Returns:
            dict with keys: exit_code, output, seq_start, seq_end
        """
        record = await self.terminal_repo.get_by_session_id(session_id)
        if not record or record.user_id != user_id:
            raise TerminalNotFoundError(f"Terminal session {session_id} not found")
        if record.status != "active":
            raise TerminalClosedError("Terminal session is closed")

        # Security validation
        validate_command(command)

        # Log input event
        seq = await self.terminal_repo.next_seq(session_id)
        await self.terminal_repo.append_event(
            session_id=session_id,
            seq=seq,
            event_type="input",
            stream="stdin",
            data=command,
        )
        seq_start = seq

        # Build wrapped command (bash + env + cwd marker)
        sandbox = await self.daytona_repo.get_sandbox(record.sandbox_id)
        wrapped = _build_wrapped_command(command, session_id)

        result = await self.daytona_repo.execute_command(
            sandbox, wrapped, cwd=record.cwd, timeout=COMMAND_TIMEOUT
        )

        raw_output = result.get("result", "")
        exit_code = result.get("exit_code", -1)

        # Split user-visible output from cwd capture
        user_output, new_cwd = _parse_command_output(raw_output, record.cwd)

        # Log output event
        seq = await self.terminal_repo.next_seq(session_id)
        await self.terminal_repo.append_event(
            session_id=session_id,
            seq=seq,
            event_type="output",
            stream="stdout",
            data=user_output,
        )
        seq_end = seq

        # Update cwd if it changed
        if new_cwd != record.cwd:
            await self.terminal_repo.update_cwd(session_id, new_cwd)

        await self.terminal_repo.update_activity(session_id)
        await self.db.commit()

        return {
            "exit_code": exit_code,
            "output": user_output,
            "seq_start": seq_start,
            "seq_end": seq_end,
        }

    # =========================================================================
    # Event replay
    # =========================================================================

    async def get_events(
        self,
        session_id: str,
        user_id: int,
        after_seq: int = 0,
        limit: int = 1000,
    ) -> dict:
        """Get terminal events for replay."""
        record = await self.terminal_repo.get_by_session_id(session_id)
        if not record or record.user_id != user_id:
            raise TerminalNotFoundError(f"Terminal session {session_id} not found")

        events = await self.terminal_repo.get_events(
            session_id, after_seq=after_seq, limit=limit + 1
        )

        has_more = len(events) > limit
        if has_more:
            events = events[:limit]

        return {
            "session_id": session_id,
            "events": [
                {
                    "seq": e.seq,
                    "event_type": e.event_type,
                    "stream": e.stream,
                    "data": e.data,
                    "created_at": e.created_at,
                }
                for e in events
            ],
            "has_more": has_more,
        }

    # =========================================================================
    # Sandbox coupling
    # =========================================================================

    async def close_all_for_sandbox(self, sandbox_id: str) -> int:
        """Close all active terminals tied to a sandbox (called on sandbox stop)."""
        count = await self.terminal_repo.close_all_for_sandbox(sandbox_id)
        if count:
            await self.db.commit()
            logger.info(
                "Closed %d terminal session(s) for sandbox %s", count, sandbox_id
            )
        return count

    # =========================================================================
    # Helpers
    # =========================================================================

    @staticmethod
    def _session_to_dict(record) -> dict:
        return {
            "session_id": record.session_id,
            "project_id": record.project_id,
            "title": record.title,
            "shell": record.shell,
            "cwd": record.cwd,
            "status": record.status,
            "cols": record.cols,
            "rows": record.rows,
            "started_at": record.started_at,
            "last_activity_at": record.last_activity_at,
            "ended_at": record.ended_at,
            "exit_code": record.exit_code,
        }
