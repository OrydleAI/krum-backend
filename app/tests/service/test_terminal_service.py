"""
Service tests for TerminalService – session lifecycle, command execution, and sandbox coupling.

Strategy: real TerminalService instances with AsyncMock repositories.
Tests verify the logic paths: ownership checks, quotas, cwd tracking, event persistence.
"""

import pytest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.projects.exceptions import ProjectNotFoundError, SandboxNotFoundError
from app.services.terminal_service import (
    MAX_ACTIVE_TERMINALS_PER_PROJECT,
    TerminalClosedError,
    TerminalLimitError,
    TerminalNotFoundError,
    TerminalService,
    _CWD_MARKER,
    _build_wrapped_command,
    _parse_command_output,
)
from app.services.terminal_security import CommandSecurityError


# ---------------------------------------------------------------------------
# Helpers / Factories
# ---------------------------------------------------------------------------

_NOW = datetime(2026, 3, 8, 12, 0, 0, tzinfo=timezone.utc)


def _make_service(mock_db=None) -> TerminalService:
    if mock_db is None:
        mock_db = MagicMock(spec=AsyncSession)
        mock_db.commit = AsyncMock()
        mock_db.refresh = AsyncMock()
    svc = TerminalService(mock_db)
    return svc


def _make_project(id=42, user_id=1) -> SimpleNamespace:
    return SimpleNamespace(id=id, user_id=user_id, name="Test Project")


def _make_sandbox(project_id=42, sandbox_id="sbx-001") -> SimpleNamespace:
    return SimpleNamespace(
        id=1, project_id=project_id, sandbox_id=sandbox_id, sandbox_state="running"
    )


def _make_session_record(
    session_id="abc123",
    project_id=42,
    user_id=1,
    sandbox_id="sbx-001",
    status="active",
    cwd="/home/krum",
    shell="/bin/bash",
    cols=120,
    rows=24,
    title="Terminal",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=1,
        session_id=session_id,
        project_id=project_id,
        user_id=user_id,
        sandbox_id=sandbox_id,
        status=status,
        cwd=cwd,
        shell=shell,
        cols=cols,
        rows=rows,
        title=title,
        started_at=_NOW,
        last_activity_at=_NOW,
        ended_at=None,
        exit_code=None,
    )


def _make_event(seq=1, event_type="output", stream="stdout", data="hello") -> SimpleNamespace:
    return SimpleNamespace(
        seq=seq,
        event_type=event_type,
        stream=stream,
        data=data,
        created_at=_NOW,
    )


# ---------------------------------------------------------------------------
# create_session
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestCreateSession:
    """Session creation with ownership, sandbox, and quota checks."""

    async def test_create_session_success(self):
        """Happy path: project exists, sandbox exists, under quota."""
        svc = _make_service()
        svc.project_repo.get_by_id = AsyncMock(return_value=_make_project())
        svc.sandbox_repo.get_by_project_id = AsyncMock(return_value=_make_sandbox())
        svc.terminal_repo.count_active = AsyncMock(return_value=0)
        svc.terminal_repo.create_session = AsyncMock(return_value=_make_session_record())
        svc.terminal_repo.next_seq = AsyncMock(return_value=1)
        svc.terminal_repo.append_event = AsyncMock()

        result = await svc.create_session(project_id=42, user_id=1)

        assert result["session_id"] == "abc123"
        assert result["status"] == "active"
        svc.terminal_repo.create_session.assert_awaited_once()
        svc.db.commit.assert_awaited_once()

    async def test_create_session_project_not_found(self):
        """Must raise ProjectNotFoundError when project doesn't exist."""
        svc = _make_service()
        svc.project_repo.get_by_id = AsyncMock(return_value=None)

        with pytest.raises(ProjectNotFoundError):
            await svc.create_session(project_id=999, user_id=1)

    async def test_create_session_sandbox_not_found(self):
        """Must raise SandboxNotFoundError when no sandbox exists."""
        svc = _make_service()
        svc.project_repo.get_by_id = AsyncMock(return_value=_make_project())
        svc.sandbox_repo.get_by_project_id = AsyncMock(return_value=None)

        with pytest.raises(SandboxNotFoundError):
            await svc.create_session(project_id=42, user_id=1)

    async def test_create_session_quota_exceeded(self):
        """Must raise TerminalLimitError when at max active terminals."""
        svc = _make_service()
        svc.project_repo.get_by_id = AsyncMock(return_value=_make_project())
        svc.sandbox_repo.get_by_project_id = AsyncMock(return_value=_make_sandbox())
        svc.terminal_repo.count_active = AsyncMock(
            return_value=MAX_ACTIVE_TERMINALS_PER_PROJECT
        )

        with pytest.raises(TerminalLimitError):
            await svc.create_session(project_id=42, user_id=1)


# ---------------------------------------------------------------------------
# get_session
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestGetSession:
    """Session retrieval with ownership verification."""

    async def test_get_session_success(self):
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(
            return_value=_make_session_record()
        )

        result = await svc.get_session("abc123", user_id=1)

        assert result["session_id"] == "abc123"

    async def test_get_session_not_found(self):
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(return_value=None)

        with pytest.raises(TerminalNotFoundError):
            await svc.get_session("nonexistent", user_id=1)

    async def test_get_session_wrong_user(self):
        """Ownership check: user_id mismatch must raise not-found."""
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(
            return_value=_make_session_record(user_id=1)
        )

        with pytest.raises(TerminalNotFoundError):
            await svc.get_session("abc123", user_id=999)


# ---------------------------------------------------------------------------
# list_sessions
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestListSessions:
    async def test_list_sessions_success(self):
        svc = _make_service()
        svc.project_repo.get_by_id = AsyncMock(return_value=_make_project())
        svc.terminal_repo.list_by_project = AsyncMock(
            return_value=[_make_session_record(), _make_session_record(session_id="def456")]
        )

        result = await svc.list_sessions(project_id=42, user_id=1)

        assert len(result) == 2

    async def test_list_sessions_project_not_found(self):
        svc = _make_service()
        svc.project_repo.get_by_id = AsyncMock(return_value=None)

        with pytest.raises(ProjectNotFoundError):
            await svc.list_sessions(project_id=999, user_id=1)


# ---------------------------------------------------------------------------
# close_session
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestCloseSession:
    async def test_close_session_success(self):
        svc = _make_service()
        record = _make_session_record()
        closed_record = _make_session_record(status="closed")
        svc.terminal_repo.get_by_session_id = AsyncMock(
            side_effect=[record, closed_record]
        )
        svc.terminal_repo.close_session = AsyncMock()
        svc.terminal_repo.next_seq = AsyncMock(return_value=2)
        svc.terminal_repo.append_event = AsyncMock()

        result = await svc.close_session("abc123", user_id=1)

        assert result["status"] == "closed"
        svc.terminal_repo.close_session.assert_awaited_once()
        svc.db.commit.assert_awaited()

    async def test_close_already_closed_is_idempotent(self):
        """Closing a closed session should just return the session."""
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(
            return_value=_make_session_record(status="closed")
        )

        result = await svc.close_session("abc123", user_id=1)

        assert result["status"] == "closed"

    async def test_close_session_wrong_user(self):
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(
            return_value=_make_session_record(user_id=1)
        )

        with pytest.raises(TerminalNotFoundError):
            await svc.close_session("abc123", user_id=999)


# ---------------------------------------------------------------------------
# execute_command
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestExecuteCommand:
    """Command execution: event persistence, cwd tracking, error cases."""

    async def test_execute_command_success(self):
        svc = _make_service()
        record = _make_session_record()
        svc.terminal_repo.get_by_session_id = AsyncMock(return_value=record)
        svc.terminal_repo.next_seq = AsyncMock(side_effect=[1, 2])
        svc.terminal_repo.append_event = AsyncMock()
        svc.terminal_repo.update_activity = AsyncMock()
        svc.daytona_repo.get_sandbox = AsyncMock(return_value="sandbox_obj")
        # Wrapped command returns user output + marker + cwd
        svc.daytona_repo.execute_command = AsyncMock(
            return_value={
                "result": f"file.txt\n{_CWD_MARKER}\n/home/krum\n",
                "exit_code": 0,
            }
        )
        svc.terminal_repo.update_cwd = AsyncMock()

        result = await svc.execute_command("abc123", user_id=1, command="ls")

        assert result["exit_code"] == 0
        assert result["output"] == "file.txt"
        assert result["seq_start"] == 1
        assert result["seq_end"] == 2
        # Two events logged: input + output
        assert svc.terminal_repo.append_event.await_count == 2
        # Only one exec call (no separate pwd calls)
        assert svc.daytona_repo.execute_command.await_count == 1

    async def test_execute_command_tracks_cd(self):
        """cd commands should trigger cwd update via the marker approach."""
        svc = _make_service()
        record = _make_session_record(cwd="/home/krum")
        svc.terminal_repo.get_by_session_id = AsyncMock(return_value=record)
        svc.terminal_repo.next_seq = AsyncMock(side_effect=[1, 2])
        svc.terminal_repo.append_event = AsyncMock()
        svc.terminal_repo.update_activity = AsyncMock()
        svc.terminal_repo.update_cwd = AsyncMock()
        svc.daytona_repo.get_sandbox = AsyncMock(return_value="sandbox_obj")
        # cd produces no user output, but pwd after marker shows new dir
        svc.daytona_repo.execute_command = AsyncMock(
            return_value={
                "result": f"{_CWD_MARKER}\n/home/krum/src\n",
                "exit_code": 0,
            }
        )

        result = await svc.execute_command("abc123", user_id=1, command="cd src")

        assert result["exit_code"] == 0
        assert result["output"] == ""
        svc.terminal_repo.update_cwd.assert_awaited_once_with(
            "abc123", "/home/krum/src"
        )
        # Single exec call
        assert svc.daytona_repo.execute_command.await_count == 1

    async def test_execute_cd_and_ls(self):
        """Compound commands like 'cd src && ls' should track cwd."""
        svc = _make_service()
        record = _make_session_record(cwd="/home/krum")
        svc.terminal_repo.get_by_session_id = AsyncMock(return_value=record)
        svc.terminal_repo.next_seq = AsyncMock(side_effect=[1, 2])
        svc.terminal_repo.append_event = AsyncMock()
        svc.terminal_repo.update_activity = AsyncMock()
        svc.terminal_repo.update_cwd = AsyncMock()
        svc.daytona_repo.get_sandbox = AsyncMock(return_value="sandbox_obj")
        svc.daytona_repo.execute_command = AsyncMock(
            return_value={
                "result": f"main.py\nutils.py\n{_CWD_MARKER}\n/home/krum/src\n",
                "exit_code": 0,
            }
        )

        result = await svc.execute_command(
            "abc123", user_id=1, command="cd src && ls"
        )

        assert result["output"] == "main.py\nutils.py"
        svc.terminal_repo.update_cwd.assert_awaited_once_with(
            "abc123", "/home/krum/src"
        )

    async def test_execute_command_no_marker_fallback(self):
        """If marker is missing (e.g. timeout), raw output is returned."""
        svc = _make_service()
        record = _make_session_record()
        svc.terminal_repo.get_by_session_id = AsyncMock(return_value=record)
        svc.terminal_repo.next_seq = AsyncMock(side_effect=[1, 2])
        svc.terminal_repo.append_event = AsyncMock()
        svc.terminal_repo.update_activity = AsyncMock()
        svc.terminal_repo.update_cwd = AsyncMock()
        svc.daytona_repo.get_sandbox = AsyncMock(return_value="sandbox_obj")
        svc.daytona_repo.execute_command = AsyncMock(
            return_value={"result": "partial output", "exit_code": -1}
        )

        result = await svc.execute_command("abc123", user_id=1, command="sleep 100")

        assert result["output"] == "partial output"
        # cwd should not change
        svc.terminal_repo.update_cwd.assert_not_awaited()

    async def test_execute_env_var_persistence(self):
        """The wrapped command uses bash with an env file for persistence."""
        svc = _make_service()
        record = _make_session_record(session_id="sess1")
        svc.terminal_repo.get_by_session_id = AsyncMock(return_value=record)
        svc.terminal_repo.next_seq = AsyncMock(side_effect=[1, 2])
        svc.terminal_repo.append_event = AsyncMock()
        svc.terminal_repo.update_activity = AsyncMock()
        svc.terminal_repo.update_cwd = AsyncMock()
        svc.daytona_repo.get_sandbox = AsyncMock(return_value="sandbox_obj")
        svc.daytona_repo.execute_command = AsyncMock(
            return_value={
                "result": f"{_CWD_MARKER}\n/home/krum\n",
                "exit_code": 0,
            }
        )

        await svc.execute_command(
            "sess1", user_id=1, command="export MY_VAR=hello"
        )

        # Verify the wrapped command includes env file and bash
        call_args = svc.daytona_repo.execute_command.call_args
        wrapped_cmd = call_args[0][1]  # second positional arg
        assert "/bin/bash -c" in wrapped_cmd
        assert "/tmp/.krum_env_sess1" in wrapped_cmd
        assert "declare -x" in wrapped_cmd

    async def test_execute_command_session_not_found(self):
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(return_value=None)

        with pytest.raises(TerminalNotFoundError):
            await svc.execute_command("nonexistent", user_id=1, command="ls")

    async def test_execute_command_session_closed(self):
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(
            return_value=_make_session_record(status="closed")
        )

        with pytest.raises(TerminalClosedError):
            await svc.execute_command("abc123", user_id=1, command="ls")

    async def test_execute_command_wrong_user(self):
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(
            return_value=_make_session_record(user_id=1)
        )

        with pytest.raises(TerminalNotFoundError):
            await svc.execute_command("abc123", user_id=999, command="ls")

    async def test_execute_command_blocked_by_security(self):
        """Commands blocked by security policy must raise CommandSecurityError."""
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(
            return_value=_make_session_record()
        )

        with pytest.raises(CommandSecurityError):
            await svc.execute_command("abc123", user_id=1, command="sudo rm -rf /")

    async def test_execute_safe_command_passes_security(self):
        """Normal commands like 'ls' should pass security and execute."""
        svc = _make_service()
        record = _make_session_record()
        svc.terminal_repo.get_by_session_id = AsyncMock(return_value=record)
        svc.terminal_repo.next_seq = AsyncMock(side_effect=[1, 2])
        svc.terminal_repo.append_event = AsyncMock()
        svc.terminal_repo.update_activity = AsyncMock()
        svc.daytona_repo.get_sandbox = AsyncMock(return_value="sandbox_obj")
        svc.daytona_repo.execute_command = AsyncMock(
            return_value={
                "result": f"file.txt\n{_CWD_MARKER}\n/home/krum\n",
                "exit_code": 0,
            }
        )
        svc.terminal_repo.update_cwd = AsyncMock()

        result = await svc.execute_command("abc123", user_id=1, command="ls")
        assert result["exit_code"] == 0
        assert result["output"] == "file.txt"


# ---------------------------------------------------------------------------
# get_events (replay)
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestGetEvents:
    async def test_get_events_success(self):
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(
            return_value=_make_session_record()
        )
        svc.terminal_repo.get_events = AsyncMock(
            return_value=[_make_event(seq=1), _make_event(seq=2)]
        )

        result = await svc.get_events("abc123", user_id=1)

        assert result["session_id"] == "abc123"
        assert len(result["events"]) == 2
        assert result["has_more"] is False

    async def test_get_events_pagination(self):
        """When more events than limit, has_more should be True."""
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(
            return_value=_make_session_record()
        )
        # Service fetches limit+1 to check has_more
        svc.terminal_repo.get_events = AsyncMock(
            return_value=[_make_event(seq=i) for i in range(3)]
        )

        result = await svc.get_events("abc123", user_id=1, limit=2)

        assert len(result["events"]) == 2
        assert result["has_more"] is True

    async def test_get_events_not_found(self):
        svc = _make_service()
        svc.terminal_repo.get_by_session_id = AsyncMock(return_value=None)

        with pytest.raises(TerminalNotFoundError):
            await svc.get_events("nonexistent", user_id=1)


# ---------------------------------------------------------------------------
# close_all_for_sandbox
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestCloseAllForSandbox:
    async def test_close_all_for_sandbox_with_sessions(self):
        svc = _make_service()
        svc.terminal_repo.close_all_for_sandbox = AsyncMock(return_value=3)

        count = await svc.close_all_for_sandbox("sbx-001")

        assert count == 3
        svc.db.commit.assert_awaited_once()

    async def test_close_all_for_sandbox_no_sessions(self):
        """When no sessions exist, commit should not be called."""
        svc = _make_service()
        svc.terminal_repo.close_all_for_sandbox = AsyncMock(return_value=0)

        count = await svc.close_all_for_sandbox("sbx-001")

        assert count == 0
        svc.db.commit.assert_not_awaited()


# ---------------------------------------------------------------------------
# _build_wrapped_command
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestBuildWrappedCommand:
    """Unit tests for the command wrapper function."""

    def test_wraps_in_bash(self):
        cmd = _build_wrapped_command("ls -la", "sess1")
        assert cmd.startswith("/bin/bash -c '")

    def test_includes_env_file(self):
        cmd = _build_wrapped_command("echo hello", "my_session")
        assert "/tmp/.krum_env_my_session" in cmd

    def test_includes_cwd_marker(self):
        cmd = _build_wrapped_command("pwd", "s1")
        assert _CWD_MARKER in cmd

    def test_includes_declare_for_env_persistence(self):
        cmd = _build_wrapped_command("export FOO=bar", "s1")
        assert "declare -x" in cmd

    def test_escapes_single_quotes(self):
        cmd = _build_wrapped_command("echo 'hello world'", "s1")
        assert "'\\''hello world'\\'" in cmd

    def test_sets_term_env(self):
        cmd = _build_wrapped_command("ls", "s1")
        assert "TERM=xterm-256color" in cmd

    def test_preserves_exit_code(self):
        cmd = _build_wrapped_command("false", "s1")
        assert "__krum_ec=$?" in cmd
        assert "exit $__krum_ec" in cmd


# ---------------------------------------------------------------------------
# _parse_command_output
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestParseCommandOutput:
    """Unit tests for output parsing with cwd marker."""

    def test_parses_output_and_cwd(self):
        raw = f"file1.txt\nfile2.txt\n{_CWD_MARKER}\n/home/krum\n"
        output, cwd = _parse_command_output(raw, "/fallback")
        assert output == "file1.txt\nfile2.txt"
        assert cwd == "/home/krum"

    def test_empty_output_with_cwd(self):
        """cd produces no user output."""
        raw = f"{_CWD_MARKER}\n/tmp\n"
        output, cwd = _parse_command_output(raw, "/home/krum")
        assert output == ""
        assert cwd == "/tmp"

    def test_no_marker_returns_raw(self):
        raw = "some partial output"
        output, cwd = _parse_command_output(raw, "/home/krum")
        assert output == "some partial output"
        assert cwd == "/home/krum"

    def test_invalid_cwd_uses_fallback(self):
        """If pwd somehow returns non-absolute path, fallback is used."""
        raw = f"output\n{_CWD_MARKER}\nrelative_path\n"
        output, cwd = _parse_command_output(raw, "/home/krum")
        assert output == "output"
        assert cwd == "/home/krum"

    def test_multiline_after_marker(self):
        """Only the last line after marker is used as cwd."""
        raw = f"output\n{_CWD_MARKER}\nextra line\n/real/cwd\n"
        output, cwd = _parse_command_output(raw, "/fallback")
        assert cwd == "/real/cwd"

    def test_trailing_newline_stripped_from_output(self):
        raw = f"hello\n{_CWD_MARKER}\n/tmp\n"
        output, cwd = _parse_command_output(raw, "/x")
        assert output == "hello"
        assert not output.endswith("\n")
