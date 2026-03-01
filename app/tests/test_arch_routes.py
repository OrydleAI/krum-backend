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
    assert payload["arch_canvas_data"]["version"] == 2
    assert payload["arch_canvas_data"]["nodes"] == {}
    assert payload["arch_canvas_data"]["edges"] == {}
    assert payload["arch_canvas_data"]["stickyNotes"] == {}
    view = payload["arch_canvas_data"]["views"][payload["arch_canvas_data"]["activeViewId"]]
    assert view["meta"]["canvas"]["zoom"] == 1
    assert view["meta"]["canvas"]["pan"] == {"x": 0, "y": 0}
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
                "version": 2,
                "nodes": {
                    "n1": {"id": "n1", "type": "default", "data": {"label": "n1"}},
                    "n2": {"id": "n2", "type": "default", "data": {"label": "n2"}},
                },
                "edges": {
                    "e1": {
                        "id": "e1",
                        "source": {"nodeId": "n1", "handle": "right"},
                        "dest": {"nodeId": "n2", "handle": "left"},
                        "name": "Sends data to",
                    }
                },
                "stickyNotes": {},
                "views": {
                    "view_default": {
                        "id": "view_default",
                        "name": "Main View",
                        "nodeIds": ["n1", "n2"],
                        "edgeIds": ["e1"],
                        "layout": {"n1": {"x": 0, "y": 0}, "n2": {"x": 180, "y": 0}},
                        "groupState": {},
                        "scopeNodeId": None,
                        "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
                    }
                },
                "activeViewId": "view_default",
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
                "version": 2,
                "nodes": {
                    "n1": {"id": "n1", "type": "default", "data": {"label": "n1"}},
                    "n2": {"id": "n2", "type": "default", "data": {"label": "n2"}},
                },
                "edges": {
                    "e1": {
                        "id": "e1",
                        "source": {"nodeId": "n1", "handle": "right"},
                        "dest": {"nodeId": "n2", "handle": "left"},
                        "name": "Sends data to",
                    }
                },
                "stickyNotes": {},
                "views": {
                    "view_default": {
                        "id": "view_default",
                        "name": "Main View",
                        "nodeIds": ["n1", "n2"],
                        "edgeIds": ["e1"],
                        "layout": {"n1": {"x": 0, "y": 0}, "n2": {"x": 180, "y": 0}},
                        "groupState": {},
                        "scopeNodeId": None,
                        "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
                    }
                },
                "activeViewId": "view_default",
            },
            "base_version": 2,
        },
    )

    assert response.status_code == 200
    assert response.headers["etag"] == 'W/"arch-42-3"'
    payload = response.json()
    assert payload["project_id"] == 42
    assert payload["arch_canvas_version"] == 3
    assert payload["arch_canvas_data"]["version"] == 2
    assert "n1" in payload["arch_canvas_data"]["nodes"]
    assert payload["arch_canvas_data"]["stickyNotes"] == {}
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
                    "version": 2,
                    "nodes": {
                        "server-node": {"id": "server-node", "type": "default", "data": {"label": "server-node"}},
                        "sink-node": {"id": "sink-node", "type": "default", "data": {"label": "sink-node"}},
                    },
                    "edges": {
                        "e1": {
                            "id": "e1",
                            "source": {"nodeId": "server-node", "handle": "right"},
                            "dest": {"nodeId": "sink-node", "handle": "left"},
                            "name": "server label",
                        }
                    },
                    "stickyNotes": {},
                    "views": {
                        "view_default": {
                            "id": "view_default",
                            "name": "Main View",
                            "nodeIds": ["server-node", "sink-node"],
                            "edgeIds": ["e1"],
                            "layout": {"server-node": {"x": 0, "y": 0}, "sink-node": {"x": 220, "y": 0}},
                            "groupState": {},
                            "scopeNodeId": None,
                            "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
                        }
                    },
                    "activeViewId": "view_default",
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
    assert payload["current_data"]["version"] == 2
    assert "server-node" in payload["current_data"]["nodes"]
    assert payload["current_data"]["stickyNotes"] == {}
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
    assert payload["arch_canvas_data"]["version"] == 2
    assert payload["arch_canvas_data"]["nodes"] == {}
    assert payload["arch_canvas_data"]["edges"] == {}
    assert payload["arch_canvas_data"]["stickyNotes"] == {}


def test_get_project_arch_returns_v2_payload_when_stored_as_v2(
    arch_client, monkeypatch: pytest.MonkeyPatch
):
    """GET /projects/{id}/arch should preserve v2 payload shape when data is v2."""

    class FakeArchService:
        def __init__(self, db):
            self.db = db

        async def get_arch_canvas(self, project_id: int, user_id: int):
            assert project_id == 42
            assert user_id == 777
            return SimpleNamespace(
                id=42,
                arch_canvas_data={
                    "version": 2,
                    "nodes": {
                        "g1": {"id": "g1", "type": "group", "data": {"label": "Group"}},
                    },
                    "edges": {},
                    "stickyNotes": {},
                    "views": {
                        "view_default": {
                            "id": "view_default",
                            "name": "Main",
                            "layout": {"g1": {"x": 10, "y": 20}},
                            "groupState": {"g1": {"collapsed": True}},
                            "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
                        }
                    },
                    "activeViewId": "view_default",
                },
                arch_canvas_version=7,
                updated_at=datetime(2026, 2, 11, 12, 0, 0, tzinfo=timezone.utc),
            )

    monkeypatch.setattr(project_routes, "ArchService", FakeArchService)

    response = arch_client.get("/api/v1/projects/42/arch")

    assert response.status_code == 200
    payload = response.json()
    assert payload["arch_canvas_data"]["version"] == 2
    assert payload["arch_canvas_data"]["nodes"]["g1"]["type"] == "group"
    assert payload["arch_canvas_data"]["views"]["view_default"]["groupState"]["g1"]["collapsed"] is True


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
