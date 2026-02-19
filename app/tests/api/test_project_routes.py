"""
API contract tests for project and thread routes.

Tests here protect three surfaces:
1. Auth dependency – missing X-User-ID header must always return 401.
2. Project CRUD contracts – correct status codes, response shape, and error mapping.
3. Thread lifecycle contracts – create/list thread with ownership enforcement.

Strategy: the routes instantiate services directly via `ProjectService(db)` and
`ThreadService(db)`, so we patch at the module level using monkeypatch. Each fake
service returns a namespace whose attributes exactly match what Pydantic's
`model_validate(..., from_attributes=True)` needs.
"""

import pytest
from datetime import datetime, timezone
from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user_from_headers
from app.api.v1.projects import routes as project_routes
from app.domain.projects.exceptions import ProjectNotFoundError, ThreadNotFoundError
from app.infrastructure.db.session import get_db_session


# ---------------------------------------------------------------------------
# Schema-compatible fake objects
# (field names must match ProjectResponse / ThreadResponse exactly)
# ---------------------------------------------------------------------------

_NOW = datetime(2026, 2, 19, 12, 0, 0, tzinfo=timezone.utc)


def _fake_project(id: int = 42) -> SimpleNamespace:
    """Namespace with all fields required by ProjectResponse.model_validate()."""
    return SimpleNamespace(
        id=id,
        user_id=1,
        name="Test Project",
        description="A test project",
        status="active",
        sandbox_id="sbx-001",
        latest_thread_id=None,
        langgraph_thread_count=0,   # matches ProjectResponse field name
        created_at=_NOW,
        updated_at=_NOW,
        sandbox=None,               # Optional[ProjectSandboxResponse]
        threads=[],                 # list[ProjectThreadResponse]
    )


def _fake_thread(id: int = 1, lg_id: str = "lg-abc") -> SimpleNamespace:
    """Namespace with all fields required by ThreadResponse.model_validate()."""
    return SimpleNamespace(
        id=id,
        project_id=42,
        langgraph_thread_id=lg_id,
        title="Thread 1",
        is_latest=True,
        created_at=_NOW,
        last_message_at=_NOW,   # required by ThreadResponse
    )


# ---------------------------------------------------------------------------
# App fixture
# ---------------------------------------------------------------------------


def _build_app(user: SimpleNamespace | None = None) -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(project_routes.router, prefix="/api/v1")

    async def _fake_db():
        yield SimpleNamespace()

    test_app.dependency_overrides[get_db_session] = _fake_db

    if user is not None:
        async def _fake_user():
            return user
        test_app.dependency_overrides[get_current_user_from_headers] = _fake_user

    return test_app


@pytest.fixture
def project_client():
    """Authenticated test client (user id=1)."""
    user = SimpleNamespace(id=1, email="user@krum.dev")
    app = _build_app(user=user)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, app   # yield app so tests can set monkeypatches on module
    app.dependency_overrides.clear()


@pytest.fixture
def unauth_client():
    """Client with NO user override – exercises real auth dependency."""
    app = _build_app(user=None)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    app.dependency_overrides.clear()


# ── helpers ──────────────────────────────────────────────────────────────────

def _inject_project_service(monkeypatch, fake):
    """Replace ProjectService in the routes module."""
    monkeypatch.setattr(project_routes, "ProjectService", lambda db: fake)


def _inject_thread_service(monkeypatch, fake):
    """Replace ThreadService in the routes module."""
    monkeypatch.setattr(project_routes, "ThreadService", lambda db: fake)


# ---------------------------------------------------------------------------
# Auth guard
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestAuthGuard:
    def test_project_list_requires_user_id_header(self, unauth_client):
        """Routes protected by CurrentUser must return 401 when X-User-ID is absent."""
        # Arrange + Act
        response = unauth_client.get("/api/v1/projects")

        # Assert
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# POST /projects – create
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestCreateProject:
    def test_create_project_returns_201_with_project_id(
        self, project_client, monkeypatch: pytest.MonkeyPatch
    ):
        """Creating a project must return 201 with the project's id in the body."""
        client, _ = project_client

        # Arrange
        class FakeProjectService:
            async def create_project(self, user_id, name, description=None):
                return _fake_project(id=10)

        _inject_project_service(monkeypatch, FakeProjectService())

        # Act
        response = client.post(
            "/api/v1/projects",
            json={"name": "New Project", "description": "My app"},
        )

        # Assert
        assert response.status_code == 201
        data = response.json()
        assert data["id"] == 10
        assert data["name"] == "Test Project"

    def test_create_project_missing_name_returns_422(self, project_client):
        """Project name is required – missing it must be rejected by Pydantic."""
        client, _ = project_client

        # Arrange + Act
        response = client.post("/api/v1/projects", json={})

        # Assert
        assert response.status_code == 422

    def test_create_project_service_exception_returns_500(
        self, project_client, monkeypatch: pytest.MonkeyPatch
    ):
        """An unexpected service error on create must surface as 500, not swallowed."""
        client, _ = project_client

        class FakeProjectService:
            async def create_project(self, user_id, name, description=None):
                raise RuntimeError("DB connection lost")

        _inject_project_service(monkeypatch, FakeProjectService())

        # Act
        response = client.post("/api/v1/projects", json={"name": "X"})

        # Assert
        assert response.status_code == 500
        assert "Failed to create project" in response.json()["detail"]


# ---------------------------------------------------------------------------
# GET /projects/{id} – retrieve single
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestGetProject:
    def test_get_known_project_returns_200(
        self, project_client, monkeypatch: pytest.MonkeyPatch
    ):
        """GET a project the user owns must return 200 with the project data."""
        client, _ = project_client

        class FakeProjectService:
            async def get_project(self, project_id, user_id):
                return _fake_project(id=project_id)

        _inject_project_service(monkeypatch, FakeProjectService())

        # Act
        response = client.get("/api/v1/projects/42")

        # Assert
        assert response.status_code == 200
        assert response.json()["id"] == 42

    def test_get_unowned_project_returns_404(
        self, project_client, monkeypatch: pytest.MonkeyPatch
    ):
        """Attempting to fetch a project not owned by the caller must return 404."""
        client, _ = project_client

        class FakeProjectService:
            async def get_project(self, project_id, user_id):
                raise ProjectNotFoundError(f"Project {project_id} not found")

        _inject_project_service(monkeypatch, FakeProjectService())

        # Act
        response = client.get("/api/v1/projects/99")

        # Assert
        assert response.status_code == 404
        assert "99" in response.json()["detail"]


# ---------------------------------------------------------------------------
# DELETE /projects/{id} – soft delete
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestDeleteProject:
    def test_delete_owned_project_returns_204(
        self, project_client, monkeypatch: pytest.MonkeyPatch
    ):
        """Successful soft-delete must return 204 No Content."""
        client, _ = project_client

        class FakeProjectService:
            async def delete_project(self, project_id, user_id, background_tasks):
                return True  # soft delete succeeded

        _inject_project_service(monkeypatch, FakeProjectService())

        # Act
        response = client.delete("/api/v1/projects/42")

        # Assert
        assert response.status_code == 204

    def test_delete_unowned_project_returns_404(
        self, project_client, monkeypatch: pytest.MonkeyPatch
    ):
        """Attempting to delete a project not owned by the caller must return 404."""
        client, _ = project_client

        class FakeProjectService:
            async def delete_project(self, project_id, user_id, background_tasks):
                raise ProjectNotFoundError(f"Project {project_id} not found")

        _inject_project_service(monkeypatch, FakeProjectService())

        # Act
        response = client.delete("/api/v1/projects/99")

        # Assert
        assert response.status_code == 404
        assert "99" in response.json()["detail"]


# ---------------------------------------------------------------------------
# GET /projects – list with pagination
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestListProjects:
    def test_list_projects_returns_paginated_shape(
        self, project_client, monkeypatch: pytest.MonkeyPatch
    ):
        """List endpoint must return a shape with 'projects', 'total', 'limit', 'offset'."""
        client, _ = project_client
        projects = [_fake_project(id=i) for i in range(1, 4)]

        class FakeProjectService:
            async def get_user_projects_paginated(
                self, user_id, limit=8, offset=0, load_relations=False
            ):
                return projects, len(projects)

        _inject_project_service(monkeypatch, FakeProjectService())

        # Act
        response = client.get("/api/v1/projects?limit=8&offset=0")

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert "projects" in data
        assert data["total"] == 3
        assert data["limit"] == 8
        assert data["offset"] == 0
        assert len(data["projects"]) == 3


# ---------------------------------------------------------------------------
# POST /projects/{id}/threads – create thread
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestCreateThread:
    def test_create_thread_returns_201_with_thread_data(
        self, project_client, monkeypatch: pytest.MonkeyPatch
    ):
        """POST /projects/{id}/threads must return 201 with thread details."""
        client, _ = project_client

        class FakeThreadService:
            async def create_thread(
                self, project_id, user_id, langgraph_thread_id, title=None
            ):
                return _fake_thread(id=1, lg_id=langgraph_thread_id)

        _inject_thread_service(monkeypatch, FakeThreadService())

        # Act
        response = client.post(
            "/api/v1/projects/42/threads",
            json={"langgraph_thread_id": "lg-abc", "title": "Thread 1"},
        )

        # Assert
        assert response.status_code == 201
        data = response.json()
        assert data["langgraph_thread_id"] == "lg-abc"
        assert data["is_latest"] is True

    def test_create_thread_missing_langgraph_id_returns_422(self, project_client):
        """langgraph_thread_id is required – missing it must fail validation."""
        client, _ = project_client

        # Arrange + Act
        response = client.post("/api/v1/projects/42/threads", json={})

        # Assert
        assert response.status_code == 422

    def test_create_thread_for_unowned_project_returns_404(
        self, project_client, monkeypatch: pytest.MonkeyPatch
    ):
        """Creating a thread in a project the user doesn't own must return 404."""
        client, _ = project_client

        class FakeThreadService:
            async def create_thread(
                self, project_id, user_id, langgraph_thread_id, title=None
            ):
                raise ProjectNotFoundError(f"Project {project_id} not found")

        _inject_thread_service(monkeypatch, FakeThreadService())

        # Act
        response = client.post(
            "/api/v1/projects/999/threads",
            json={"langgraph_thread_id": "lg-xyz"},
        )

        # Assert
        assert response.status_code == 404
        assert "999" in response.json()["detail"]


# ---------------------------------------------------------------------------
# GET /projects/{id}/threads – list threads
# ---------------------------------------------------------------------------


@pytest.mark.api
class TestGetProjectThreads:
    def test_list_threads_returns_paginated_thread_shape(
        self, project_client, monkeypatch: pytest.MonkeyPatch
    ):
        """GET /projects/{id}/threads must return threads, total, limit, offset."""
        client, _ = project_client
        threads = [_fake_thread(id=i, lg_id=f"lg-{i}") for i in range(1, 3)]

        class FakeThreadService:
            async def get_project_threads_paginated(
                self, project_id, user_id, limit=8, offset=0
            ):
                return threads, len(threads)

        _inject_thread_service(monkeypatch, FakeThreadService())

        # Act
        response = client.get("/api/v1/projects/42/threads")

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 2
        assert len(data["threads"]) == 2

    def test_list_threads_for_unowned_project_returns_404(
        self, project_client, monkeypatch: pytest.MonkeyPatch
    ):
        """Listing threads for an unowned project must return 404."""
        client, _ = project_client

        class FakeThreadService:
            async def get_project_threads_paginated(
                self, project_id, user_id, limit=8, offset=0
            ):
                raise ProjectNotFoundError(f"Project {project_id} not found")

        _inject_thread_service(monkeypatch, FakeThreadService())

        # Act
        response = client.get("/api/v1/projects/777/threads")

        # Assert
        assert response.status_code == 404
