"""
Route tests for project arch canvas endpoints.
"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user_from_headers
from app.api.v1.projects import routes as project_routes
from app.domain.projects.exceptions import ArchVersionConflictError, ProjectNotFoundError
from app.infrastructure.db.session import get_db_session


@pytest.fixture
def arch_client():
    """Create a lightweight app exposing only project routes for arch endpoint tests."""
    test_app = FastAPI()
    test_app.include_router(project_routes.router, prefix="/api/v1")

    async def _override_current_user():
        return SimpleNamespace(id=777)

    async def _override_db():
        yield SimpleNamespace()

    test_app.dependency_overrides[get_current_user_from_headers] = _override_current_user
    test_app.dependency_overrides[get_db_session] = _override_db

    with TestClient(test_app) as client:
        yield client

    test_app.dependency_overrides.clear()


def test_get_project_arch_returns_payload_and_etag(arch_client, monkeypatch: pytest.MonkeyPatch):
    """GET /projects/{id}/arch returns canvas payload/version and expected ETag."""

    class FakeArchService:
        def __init__(self, db):
            self.db = db

        async def get_arch_canvas(self, project_id: int, user_id: int):
            assert project_id == 42
            assert user_id == 777
            return SimpleNamespace(
                id=42,
                arch_canvas_data={"nodes": [], "edges": []},
                arch_canvas_version=0,
                updated_at=datetime(2026, 2, 11, 12, 0, 0, tzinfo=timezone.utc),
            )

    monkeypatch.setattr(project_routes, "ArchService", FakeArchService)

    response = arch_client.get("/api/v1/projects/42/arch")

    assert response.status_code == 200
    assert response.headers["etag"] == 'W/"arch-42-0"'
    payload = response.json()
    assert payload["project_id"] == 42
    assert payload["arch_canvas_data"]["nodes"] == []
    assert payload["arch_canvas_data"]["connections"] == {}
    assert payload["arch_canvas_data"]["stickyNotes"] == []
    assert payload["arch_canvas_data"]["meta"]["canvas"]["zoom"] == 1
    assert payload["arch_canvas_data"]["meta"]["canvas"]["pan"] == {"x": 0, "y": 0}
    assert payload["arch_canvas_version"] == 0
    assert "updated_at" in payload


def test_put_project_arch_increments_version_and_sets_etag(
    arch_client, monkeypatch: pytest.MonkeyPatch
):
    """PUT /projects/{id}/arch returns updated version and ETag after successful write."""

    class FakeArchService:
        def __init__(self, db):
            self.db = db

        async def update_arch_canvas(
            self,
            project_id: int,
            user_id: int,
            arch_canvas_data: dict,
            base_version: int,
        ):
            assert project_id == 42
            assert user_id == 777
            assert base_version == 2
            assert arch_canvas_data == {
                "nodes": [{"id": "n1"}],
                "connections": {
                    "n1": {"LR": [{"dest-node": "n2", "type": "LR", "index": 0, "label": "Sends data to"}]}
                },
                "stickyNotes": [],
                "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
            }
            return SimpleNamespace(
                id=42,
                arch_canvas_data=arch_canvas_data,
                arch_canvas_version=3,
                updated_at=datetime(2026, 2, 11, 12, 5, 0, tzinfo=timezone.utc),
            )

    monkeypatch.setattr(project_routes, "ArchService", FakeArchService)

    response = arch_client.put(
        "/api/v1/projects/42/arch",
        json={
            "arch_canvas_data": {
                "nodes": [{"id": "n1"}],
                "connections": {
                    "n1": {"LR": [{"dest-node": "n2", "type": "LR", "index": 0, "label": "Sends data to"}]}
                },
                "stickyNotes": [],
                "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
            },
            "base_version": 2,
        },
    )

    assert response.status_code == 200
    assert response.headers["etag"] == 'W/"arch-42-3"'
    payload = response.json()
    assert payload["project_id"] == 42
    assert payload["arch_canvas_version"] == 3
    assert payload["arch_canvas_data"]["nodes"][0]["id"] == "n1"
    assert payload["arch_canvas_data"]["connections"]["n1"]["LR"][0]["label"] == "Sends data to"
    assert payload["arch_canvas_data"]["stickyNotes"] == []
    assert "updated_at" in payload


def test_put_project_arch_returns_409_conflict_payload(
    arch_client, monkeypatch: pytest.MonkeyPatch
):
    """PUT /projects/{id}/arch returns conflict schema when version is stale."""

    class FakeArchService:
        def __init__(self, db):
            self.db = db

        async def update_arch_canvas(
            self,
            project_id: int,
            user_id: int,
            arch_canvas_data: dict,
            base_version: int,
        ):
            raise ArchVersionConflictError(
                project_id=project_id,
                current_version=9,
                current_data={
                    "nodes": [{"id": "server-node"}],
                    "connections": {
                        "server-node": {
                            "LR": [{"dest-node": "sink-node", "type": "LR", "index": 0, "label": "server label"}]
                        }
                    },
                    "stickyNotes": [],
                    "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
                },
                updated_at=datetime(2026, 2, 11, 12, 10, 0, tzinfo=timezone.utc),
            )

    monkeypatch.setattr(project_routes, "ArchService", FakeArchService)

    response = arch_client.put(
        "/api/v1/projects/42/arch",
        json={
            "arch_canvas_data": {"nodes": [{"id": "local-node"}], "edges": []},
            "base_version": 4,
        },
    )

    assert response.status_code == 409
    payload = response.json()
    assert payload["error"] == "version_conflict"
    assert payload["project_id"] == 42
    assert payload["current_version"] == 9
    assert payload["current_data"]["nodes"][0]["id"] == "server-node"
    assert payload["current_data"]["connections"]["server-node"]["LR"][0]["label"] == "server label"
    assert payload["current_data"]["stickyNotes"] == []
    assert "updated_at" in payload
    assert "base_version is stale" in payload["message"]


def test_get_project_arch_returns_404_when_project_not_owned(
    arch_client, monkeypatch: pytest.MonkeyPatch
):
    """GET /projects/{id}/arch returns 404 when project is missing or not owned."""

    class FakeArchService:
        def __init__(self, db):
            self.db = db

        async def get_arch_canvas(self, project_id: int, user_id: int):
            assert project_id == 42
            assert user_id == 777
            raise ProjectNotFoundError("Project 42 not found")

    monkeypatch.setattr(project_routes, "ArchService", FakeArchService)

    response = arch_client.get("/api/v1/projects/42/arch")

    assert response.status_code == 404
    payload = response.json()
    assert payload["detail"] == "Project 42 not found"


def test_get_project_arch_normalizes_empty_payload(arch_client, monkeypatch: pytest.MonkeyPatch):
    """GET /projects/{id}/arch should normalize empty/malformed payloads."""

    class FakeArchService:
        def __init__(self, db):
            self.db = db

        async def get_arch_canvas(self, project_id: int, user_id: int):
            assert project_id == 42
            assert user_id == 777
            return SimpleNamespace(
                id=42,
                arch_canvas_data={},
                arch_canvas_version=0,
                updated_at=datetime(2026, 2, 11, 12, 0, 0, tzinfo=timezone.utc),
            )

    monkeypatch.setattr(project_routes, "ArchService", FakeArchService)

    response = arch_client.get("/api/v1/projects/42/arch")

    assert response.status_code == 200
    payload = response.json()
    assert payload["arch_canvas_data"] == {
        "nodes": [],
        "connections": {},
        "stickyNotes": [],
        "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
    }


def test_put_project_arch_returns_404_when_project_not_owned(
    arch_client, monkeypatch: pytest.MonkeyPatch
):
    """PUT /projects/{id}/arch returns 404 when project is missing or not owned."""

    class FakeArchService:
        def __init__(self, db):
            self.db = db

        async def update_arch_canvas(
            self,
            project_id: int,
            user_id: int,
            arch_canvas_data: dict,
            base_version: int,
        ):
            assert project_id == 42
            assert user_id == 777
            assert arch_canvas_data == {"nodes": [], "edges": []}
            assert base_version == 0
            raise ProjectNotFoundError("Project 42 not found")

    monkeypatch.setattr(project_routes, "ArchService", FakeArchService)

    response = arch_client.put(
        "/api/v1/projects/42/arch",
        json={
            "arch_canvas_data": {"nodes": [], "edges": []},
            "base_version": 0,
        },
    )

    assert response.status_code == 404
    payload = response.json()
    assert payload["detail"] == "Project 42 not found"
