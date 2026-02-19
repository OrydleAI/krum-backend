"""
API contract tests for the tools execute endpoint.

POST /api/v1/tools/{project_id}/execute is the PRIMARY endpoint used by
KrumDaytonaBackend in krum-langgraph. Every agent command routes through here.

What these tests protect:
- The response shape matches the ExecuteResponse schema (output, exit_code, truncated).
- 500 is returned when execution raises an unexpected exception.
- 422 is returned for invalid request body or path parameters.
- project_id is forwarded exactly to the service without modification.
- Cache stats and invalidation endpoints return expected shapes.

The service layer is fully mocked via FastAPI dependency_overrides so tests
run without any sandbox or database connection.
"""

import pytest
from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.tools import routes as tools_routes
from app.api.v1.tools.routes import get_tools_service
from app.infrastructure.db.session import get_db_session
from app.services.tools import get_sandbox_cache


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_tools_app(service_instance) -> FastAPI:
    """Build a minimal app with only the tools router, injecting a fake service."""
    test_app = FastAPI()
    test_app.include_router(tools_routes.router, prefix="/api/v1/tools")

    async def _no_db():
        yield SimpleNamespace()

    async def _fake_service():
        return service_instance

    test_app.dependency_overrides[get_db_session] = _no_db
    test_app.dependency_overrides[get_tools_service] = _fake_service
    return test_app


@pytest.fixture
def success_service():
    """A service that always succeeds with a valid execute response."""
    class _FakeService:
        async def execute(self, project_id: int, command: str):
            return {"output": f"ran: {command}\n", "exit_code": 0, "truncated": False}

        async def command_execute(self, project_id, command, cwd=None, env=None, timeout=None):
            return {"success": True, "data": {"output": "ok"}, "error": None}

    return _FakeService()


@pytest.fixture
def failing_service():
    """A service that always raises an unexpected exception."""
    class _FakeService:
        async def execute(self, project_id: int, command: str):
            raise RuntimeError("Daytona unreachable")

        async def command_execute(self, project_id, command, cwd=None, env=None, timeout=None):
            raise RuntimeError("also broken")

    return _FakeService()


@pytest.fixture
def tracking_service():
    """Records calls so tests can assert on arguments."""
    class _TrackingService:
        calls: list[dict] = []

        async def execute(self, project_id: int, command: str):
            self.calls.append({"project_id": project_id, "command": command})
            return {"output": "", "exit_code": 0, "truncated": False}

    svc = _TrackingService()
    svc.calls = []
    return svc


@pytest.fixture
def success_client(success_service):
    app = _make_tools_app(success_service)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def failing_client(failing_service):
    app = _make_tools_app(failing_service)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /{project_id}/execute – primary active endpoint
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestExecuteEndpoint:
    """POST /{project_id}/execute is the single active endpoint for agent tool calls."""

    def test_successful_execute_returns_output_exit_code_truncated(self, success_client):
        """Response must contain output, exit_code, and truncated fields —
        the exact shape KrumDaytonaBackend parses to extract command results."""
        # Arrange + Act
        response = success_client.post(
            "/api/v1/tools/42/execute",
            json={"command": "echo hello"},
        )

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert "output" in data
        assert "exit_code" in data
        assert "truncated" in data
        assert data["exit_code"] == 0
        assert data["truncated"] is False

    def test_execute_embeds_command_in_output(self, success_client):
        """Service receives the exact command string from the request body."""
        # Arrange + Act
        response = success_client.post(
            "/api/v1/tools/42/execute",
            json={"command": "ls -la"},
        )

        # Assert
        assert response.status_code == 200
        assert "ls -la" in response.json()["output"]

    def test_execute_returns_500_on_unexpected_service_exception(self, failing_client):
        """Unhandled service errors must surface as 500, not swallowed silently."""
        # Arrange + Act
        response = failing_client.post(
            "/api/v1/tools/42/execute",
            json={"command": "ls"},
        )

        # Assert
        assert response.status_code == 500
        assert "Execute failed" in response.json()["detail"]

    def test_execute_missing_command_field_returns_422(self, success_client):
        """Pydantic validation must reject requests missing the required 'command' field."""
        # Arrange + Act
        response = success_client.post(
            "/api/v1/tools/42/execute",
            json={},  # missing 'command'
        )

        # Assert
        assert response.status_code == 422

    def test_execute_non_integer_project_id_returns_422(self, success_client):
        """Path parameter project_id must be validated as integer."""
        # Arrange + Act
        response = success_client.post(
            "/api/v1/tools/not-a-number/execute",
            json={"command": "ls"},
        )

        # Assert
        assert response.status_code == 422

    def test_execute_passes_correct_project_id_to_service(self, tracking_service):
        """Route must forward the path project_id exactly — no coercion or default."""
        # Arrange
        app = _make_tools_app(tracking_service)
        with TestClient(app, raise_server_exceptions=False) as client:
            # Act
            client.post("/api/v1/tools/777/execute", json={"command": "pwd"})

        # Assert
        assert len(tracking_service.calls) == 1
        assert tracking_service.calls[0]["project_id"] == 777

    def test_execute_passes_exact_command_string_to_service(self, tracking_service):
        """Route must not transform or trim the command string."""
        # Arrange
        app = _make_tools_app(tracking_service)
        with TestClient(app, raise_server_exceptions=False) as client:
            # Act
            client.post(
                "/api/v1/tools/42/execute",
                json={"command": "  ls -la /workspace  "},
            )

        # Assert
        assert tracking_service.calls[0]["command"] == "  ls -la /workspace  "


# ---------------------------------------------------------------------------
# Cache management endpoints
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestCacheEndpoints:
    """Cache diagnostics endpoints support ops without touching sandbox logic."""

    def test_cache_stats_returns_stat_fields(
        self, success_client, monkeypatch: pytest.MonkeyPatch
    ):
        """GET /cache/stats must return a dict with operational diagnostic fields."""
        # Arrange
        fake_cache = SimpleNamespace(
            get_stats=lambda: {
                "total_entries": 5,
                "valid_entries": 4,
                "expired_entries": 1,
                "ttl_seconds": 300,
            }
        )
        monkeypatch.setattr(tools_routes, "get_sandbox_cache", lambda: fake_cache)

        # Act
        response = success_client.get("/api/v1/tools/cache/stats")

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert data["total_entries"] == 5
        assert data["valid_entries"] == 4
        assert data["expired_entries"] == 1

    def test_invalidate_cache_calls_invalidate_with_project_id(
        self, success_client, monkeypatch: pytest.MonkeyPatch
    ):
        """POST /cache/invalidate/{id} must call invalidate(project_id) on the cache."""
        # Arrange
        invalidated: list[int] = []
        fake_cache = SimpleNamespace(invalidate=lambda pid: invalidated.append(pid))
        monkeypatch.setattr(tools_routes, "get_sandbox_cache", lambda: fake_cache)

        # Act
        response = success_client.post("/api/v1/tools/cache/invalidate/42")

        # Assert
        assert response.status_code == 200
        assert 42 in invalidated

    def test_invalidate_cache_returns_confirmation_message(
        self, success_client, monkeypatch: pytest.MonkeyPatch
    ):
        """Invalidation response must contain a message field."""
        # Arrange
        fake_cache = SimpleNamespace(invalidate=lambda pid: None)
        monkeypatch.setattr(tools_routes, "get_sandbox_cache", lambda: fake_cache)

        # Act
        response = success_client.post("/api/v1/tools/cache/invalidate/10")

        # Assert
        assert "message" in response.json()
