"""
API contract tests for terminal routes.

Strategy: monkeypatch TerminalService at the module level, return SimpleNamespace
objects whose attributes match what TerminalSessionResponse expects.
"""

import pytest
from datetime import datetime, timezone
from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user_from_headers
from app.api.v1.terminals import routes as terminal_routes
from app.infrastructure.db.session import get_db_session
from app.services.terminal_service import (
    TerminalClosedError,
    TerminalLimitError,
    TerminalNotFoundError,
)
from app.domain.projects.exceptions import ProjectNotFoundError, SandboxNotFoundError


# ---------------------------------------------------------------------------
# Schema-compatible fake objects
# ---------------------------------------------------------------------------

_NOW = datetime(2026, 3, 8, 12, 0, 0, tzinfo=timezone.utc)


def _fake_session(session_id="abc123", status="active") -> dict:
    """Dict matching TerminalSessionResponse fields."""
    return {
        "session_id": session_id,
        "project_id": 42,
        "title": "Terminal",
        "shell": "/bin/bash",
        "cwd": "/home/krum",
        "status": status,
        "cols": 120,
        "rows": 24,
        "started_at": _NOW,
        "last_activity_at": _NOW,
        "ended_at": None,
        "exit_code": None,
    }


def _fake_events(session_id="abc123") -> dict:
    return {
        "session_id": session_id,
        "events": [
            {
                "seq": 1,
                "event_type": "output",
                "stream": "stdout",
                "data": "hello",
                "created_at": _NOW,
            }
        ],
        "has_more": False,
    }


# ---------------------------------------------------------------------------
# App fixture
# ---------------------------------------------------------------------------


def _build_app(user=None) -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(terminal_routes.router, prefix="/api/v1/terminals")

    async def _fake_db():
        yield SimpleNamespace()

    test_app.dependency_overrides[get_db_session] = _fake_db

    if user is not None:
        async def _fake_user():
            return user
        test_app.dependency_overrides[get_current_user_from_headers] = _fake_user

    return test_app


@pytest.fixture
def terminal_client():
    """Authenticated test client (user id=1)."""
    user = SimpleNamespace(id=1, email="user@krum.dev")
    app = _build_app(user=user)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, app
    app.dependency_overrides.clear()


@pytest.fixture
def unauth_client():
    """Client with NO user override – exercises real auth dependency."""
    app = _build_app(user=None)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _inject_service(monkeypatch, fake):
    """Replace TerminalService in the routes module."""
    monkeypatch.setattr(terminal_routes, "TerminalService", lambda db: fake)


# ---------------------------------------------------------------------------
# Auth guard
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestTerminalAuthGuard:
    def test_create_terminal_requires_auth(self, unauth_client):
        response = unauth_client.post(
            "/api/v1/terminals/42", json={"title": "Test"}
        )
        assert response.status_code == 401

    def test_list_terminals_requires_auth(self, unauth_client):
        response = unauth_client.get("/api/v1/terminals/42")
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# POST /{project_id} – create terminal session
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestCreateTerminal:
    def test_create_terminal_returns_201(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def create_session(self, **kwargs):
                return _fake_session()

        _inject_service(monkeypatch, FakeService())

        response = client.post(
            "/api/v1/terminals/42", json={"title": "My Terminal"}
        )

        assert response.status_code == 201
        data = response.json()
        assert data["session_id"] == "abc123"
        assert data["status"] == "active"

    def test_create_terminal_project_not_found(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def create_session(self, **kwargs):
                raise ProjectNotFoundError("nope")

        _inject_service(monkeypatch, FakeService())

        response = client.post(
            "/api/v1/terminals/999", json={"title": "Test"}
        )

        assert response.status_code == 404

    def test_create_terminal_sandbox_not_found(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def create_session(self, **kwargs):
                raise SandboxNotFoundError("nope")

        _inject_service(monkeypatch, FakeService())

        response = client.post(
            "/api/v1/terminals/42", json={"title": "Test"}
        )

        assert response.status_code == 404

    def test_create_terminal_quota_exceeded(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def create_session(self, **kwargs):
                raise TerminalLimitError("too many")

        _inject_service(monkeypatch, FakeService())

        response = client.post(
            "/api/v1/terminals/42", json={"title": "Test"}
        )

        assert response.status_code == 429


# ---------------------------------------------------------------------------
# GET /{project_id} – list terminals
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestListTerminals:
    def test_list_terminals_success(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def list_sessions(self, **kwargs):
                return [_fake_session(), _fake_session(session_id="def456")]

        _inject_service(monkeypatch, FakeService())

        response = client.get("/api/v1/terminals/42")

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 2
        assert len(data["sessions"]) == 2

    def test_list_terminals_project_not_found(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def list_sessions(self, **kwargs):
                raise ProjectNotFoundError("nope")

        _inject_service(monkeypatch, FakeService())

        response = client.get("/api/v1/terminals/999")
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# GET /{project_id}/{session_id} – get terminal
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestGetTerminal:
    def test_get_terminal_success(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def get_session(self, **kwargs):
                return _fake_session()

        _inject_service(monkeypatch, FakeService())

        response = client.get("/api/v1/terminals/42/abc123")

        assert response.status_code == 200
        assert response.json()["session_id"] == "abc123"

    def test_get_terminal_not_found(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def get_session(self, **kwargs):
                raise TerminalNotFoundError("nope")

        _inject_service(monkeypatch, FakeService())

        response = client.get("/api/v1/terminals/42/nonexistent")
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# DELETE /{project_id}/{session_id} – close terminal
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestCloseTerminal:
    def test_close_terminal_success(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def close_session(self, **kwargs):
                return _fake_session(status="closed")

        _inject_service(monkeypatch, FakeService())

        response = client.delete("/api/v1/terminals/42/abc123")

        assert response.status_code == 200
        assert response.json()["status"] == "closed"


# ---------------------------------------------------------------------------
# POST /{project_id}/{session_id}/input – execute command (REST fallback)
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestSendInput:
    def test_send_input_success(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def execute_command(self, **kwargs):
                return {"exit_code": 0, "output": "ok\n", "seq_start": 1, "seq_end": 2}

        _inject_service(monkeypatch, FakeService())

        response = client.post(
            "/api/v1/terminals/42/abc123/input", json={"data": "echo ok"}
        )

        assert response.status_code == 200
        assert response.json()["exit_code"] == 0

    def test_send_input_session_closed(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def execute_command(self, **kwargs):
                raise TerminalClosedError("closed")

        _inject_service(monkeypatch, FakeService())

        response = client.post(
            "/api/v1/terminals/42/abc123/input", json={"data": "ls"}
        )

        assert response.status_code == 409


# ---------------------------------------------------------------------------
# GET /{project_id}/{session_id}/events – replay events
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestGetEvents:
    def test_get_events_success(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def get_events(self, **kwargs):
                return _fake_events()

        _inject_service(monkeypatch, FakeService())

        response = client.get("/api/v1/terminals/42/abc123/events")

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == "abc123"
        assert len(data["events"]) == 1

    def test_get_events_not_found(self, terminal_client, monkeypatch):
        client, _ = terminal_client

        class FakeService:
            async def get_events(self, **kwargs):
                raise TerminalNotFoundError("nope")

        _inject_service(monkeypatch, FakeService())

        response = client.get("/api/v1/terminals/42/nonexistent/events")
        assert response.status_code == 404
