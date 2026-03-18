"""Route tests for the new diagram agent endpoints.

Tests for:
  POST /{project_id}/diagram/manifest
  POST /{project_id}/diagram/read
  POST /{project_id}/diagram/operations
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.v1.tools import routes as tools_routes
from app.infrastructure.db.session import get_db_session
from app.schemas.arch import ManifestResponse, ReadDiagramResponse, SubmitOperationsResponse


@pytest.fixture
def diagram_client():
    """Create a lightweight app exposing only tool routes for diagram endpoint tests."""
    test_app = FastAPI()
    test_app.include_router(tools_routes.router, prefix="/api/v1/tools")

    async def _override_db():
        yield SimpleNamespace()

    test_app.dependency_overrides[get_db_session] = _override_db

    with TestClient(test_app) as client:
        yield client

    test_app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Manifest endpoint
# ---------------------------------------------------------------------------


class TestDiagramManifest:
    def test_manifest_returns_diagrams(self, diagram_client, monkeypatch):
        fake_response = ManifestResponse(
            c4_version=3,
            diagrams=[
                {
                    "id": "system-landscape",
                    "name": "System Landscape",
                    "kind": "context",
                    "linked_to_node": None,
                    "nodes": ["api-gateway", "auth-service"],
                },
            ],
        )

        class FakeArchService:
            def __init__(self, db):
                pass

            async def get_manifest(self, project_id):
                assert project_id == 42
                return fake_response

        monkeypatch.setattr(
            "app.api.v1.tools.routes.ArchService",
            FakeArchService,
            raising=False,
        )
        # We need to patch at the import site inside the route
        with patch(
            "app.services.arch_service.ArchService",
            FakeArchService,
        ):
            response = diagram_client.post("/api/v1/tools/42/diagram/manifest")

        assert response.status_code == 200
        data = response.json()
        assert data["c4_version"] == 3
        assert len(data["diagrams"]) == 1
        assert data["diagrams"][0]["id"] == "system-landscape"
        assert data["diagrams"][0]["nodes"] == ["api-gateway", "auth-service"]


# ---------------------------------------------------------------------------
# Read endpoint
# ---------------------------------------------------------------------------


class TestReadDiagram:
    def test_read_returns_topology(self, diagram_client, monkeypatch):
        fake_response = ReadDiagramResponse(
            c4_version=5,
            diagrams=[
                {
                    "id": "system-landscape",
                    "name": "System Landscape",
                    "kind": "context",
                    "nodes": [
                        {"id": "api-gw", "label": "API Gateway", "type": "system"},
                    ],
                    "edges": [
                        {"source": "api-gw", "target": "auth-svc", "label": "calls"},
                    ],
                },
            ],
        )

        class FakeArchService:
            def __init__(self, db):
                pass

            async def get_diagram_topology(self, project_id, view_ids):
                assert project_id == 42
                assert view_ids == ["system-landscape"]
                return fake_response

        with patch(
            "app.services.arch_service.ArchService",
            FakeArchService,
        ):
            response = diagram_client.post(
                "/api/v1/tools/42/diagram/read",
                json={"view_ids": ["system-landscape"]},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["c4_version"] == 5
        assert len(data["diagrams"]) == 1
        assert data["diagrams"][0]["nodes"][0]["id"] == "api-gw"


# ---------------------------------------------------------------------------
# Operations endpoint
# ---------------------------------------------------------------------------


class TestSubmitOperations:
    def test_submit_success(self, diagram_client, monkeypatch):
        fake_response = SubmitOperationsResponse(
            success=True,
            new_version=6,
            applied=2,
            errors=[],
        )

        class FakeArchService:
            def __init__(self, db):
                pass

            async def apply_operations(self, project_id, request):
                assert project_id == 42
                assert request.view_id == "system-landscape"
                assert request.base_version == 5
                return fake_response

        with patch(
            "app.services.arch_service.ArchService",
            FakeArchService,
        ):
            response = diagram_client.post(
                "/api/v1/tools/42/diagram/operations",
                json={
                    "view_id": "system-landscape",
                    "operations": [
                        {"op": "add_node", "params": {"id": "svc-1", "label": "Service 1", "type": "system"}},
                        {"op": "add_node", "params": {"id": "svc-2", "label": "Service 2", "type": "container"}},
                    ],
                    "base_version": 5,
                },
            )

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["new_version"] == 6
        assert data["applied"] == 2

    def test_submit_version_conflict(self, diagram_client, monkeypatch):
        class FakeArchService:
            def __init__(self, db):
                pass

            async def apply_operations(self, project_id, request):
                raise HTTPException(
                    status_code=409,
                    detail={"message": "Version conflict", "current_version": 7},
                )

        with patch(
            "app.services.arch_service.ArchService",
            FakeArchService,
        ):
            response = diagram_client.post(
                "/api/v1/tools/42/diagram/operations",
                json={
                    "view_id": "system-landscape",
                    "operations": [{"op": "add_node", "params": {"id": "svc", "label": "Svc", "type": "system"}}],
                    "base_version": 3,
                },
            )

        assert response.status_code == 409

    def test_submit_view_not_found_returns_failure(self, diagram_client, monkeypatch):
        """When target view is not found, should return success=false and not increment version."""
        fake_response = SubmitOperationsResponse(
            success=False,
            new_version=5,  # Same version, not incremented
            applied=0,
            errors=["Target view 'nonexistent-view' not found"],
        )

        class FakeArchService:
            def __init__(self, db):
                pass

            async def apply_operations(self, project_id, request):
                assert project_id == 42
                assert request.view_id == "nonexistent-view"
                return fake_response

        with patch(
            "app.services.arch_service.ArchService",
            FakeArchService,
        ):
            response = diagram_client.post(
                "/api/v1/tools/42/diagram/operations",
                json={
                    "view_id": "nonexistent-view",
                    "operations": [{"op": "add_node", "params": {"id": "svc", "label": "Svc", "type": "system"}}],
                    "base_version": 5,
                },
            )

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is False
        assert data["new_version"] == 5  # Version not incremented
        assert data["applied"] == 0
        assert "not found" in data["errors"][0]
