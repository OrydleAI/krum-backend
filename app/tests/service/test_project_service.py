"""
Service tests for ProjectService – project lifecycle and ownership guards.

ProjectService enforces:
- Only the owning user can read/update/delete their project.
- Soft-delete does NOT immediately destroy the sandbox; it schedules
  a background task so the API response stays fast.
- The background sandbox deletion runs in its own DB session, decoupled
  from the request-scoped session that is already closed at response time.

All infrastructure (repos, BackgroundTasks, DB) is mocked.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.projects.exceptions import ProjectNotFoundError
from app.services.project_service import ProjectService
from app.tests.factories import make_project


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_db():
    db = MagicMock(spec=AsyncSession)
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    return db


@pytest.fixture
def project_repo():
    repo = MagicMock()
    repo.create = AsyncMock()
    repo.get_by_id = AsyncMock()
    repo.get_by_id_with_relations = AsyncMock()
    repo.get_all_by_user = AsyncMock()
    repo.get_all_by_user_paginated = AsyncMock()
    repo.soft_delete = AsyncMock(return_value=True)
    repo.update = AsyncMock()
    repo.update_latest_thread = AsyncMock()
    repo.increment_thread_count = AsyncMock()
    return repo


@pytest.fixture
def sandbox_repo():
    repo = MagicMock()
    return repo


@pytest.fixture
def project_service(mock_db, project_repo, sandbox_repo) -> ProjectService:
    svc = ProjectService(mock_db)
    svc.project_repo = project_repo
    svc.sandbox_repo = sandbox_repo
    return svc


@pytest.fixture
def bg_tasks() -> BackgroundTasks:
    bt = MagicMock(spec=BackgroundTasks)
    bt.add_task = MagicMock()
    return bt


# ---------------------------------------------------------------------------
# create_project
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestCreateProject:
    async def test_creates_project_and_returns_model(self, project_service, project_repo, mock_db):
        """create_project must persist the project and return the refreshed record."""
        # Arrange
        created = make_project(id=10, user_id=1, name="My App")
        project_repo.create.return_value = created

        # Act
        result = await project_service.create_project(
            user_id=1, name="My App", description="desc"
        )

        # Assert
        project_repo.create.assert_called_once_with(
            user_id=1, name="My App", description="desc"
        )
        mock_db.commit.assert_called_once()
        assert result.name == "My App"

    async def test_refresh_loads_sandbox_and_threads_relations(
        self, project_service, project_repo, mock_db
    ):
        """Relations must be eagerly refreshed so callers get a complete object."""
        # Arrange
        created = make_project(id=10)
        project_repo.create.return_value = created

        # Act
        await project_service.create_project(user_id=1, name="Test")

        # Assert – refresh must include both relations
        mock_db.refresh.assert_called_once_with(
            created, attribute_names=["sandbox", "threads"]
        )


# ---------------------------------------------------------------------------
# get_project
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestGetProject:
    async def test_returns_project_for_correct_owner(self, project_service, project_repo):
        # Arrange
        project_repo.get_by_id_with_relations.return_value = make_project(id=42, user_id=1)

        # Act
        result = await project_service.get_project(project_id=42, user_id=1)

        # Assert
        assert result.id == 42

    async def test_raises_not_found_when_project_missing_or_wrong_owner(
        self, project_service, project_repo
    ):
        """get_project must surface ProjectNotFoundError for unknown/unowned projects
        rather than returning null – this maps to a 404 at the route layer."""
        # Arrange
        project_repo.get_by_id_with_relations.return_value = None

        # Act + Assert
        with pytest.raises(ProjectNotFoundError):
            await project_service.get_project(project_id=99, user_id=1)


# ---------------------------------------------------------------------------
# delete_project (soft delete + background sandbox cleanup)
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestDeleteProject:
    async def test_soft_delete_and_schedules_sandbox_background_task(
        self, project_service, project_repo, bg_tasks
    ):
        """Deleting a project with a sandbox must schedule background cleanup,
        not delete the sandbox synchronously (which would slow the API response)."""
        # Arrange
        project = make_project(id=42, sandbox_id="sbx-001")
        project_repo.get_by_id.return_value = project

        # Act
        result = await project_service.delete_project(
            project_id=42, user_id=1, background_tasks=bg_tasks
        )

        # Assert
        project_repo.soft_delete.assert_called_once_with(42)
        assert result is True
        # Background task must be scheduled
        bg_tasks.add_task.assert_called_once()
        # Verify it's scheduled with the right method and project ID
        called_args = bg_tasks.add_task.call_args
        assert called_args[0][0] == project_service._delete_sandbox_background
        assert called_args[0][1] == 42

    async def test_delete_project_without_sandbox_skips_background_task(
        self, project_service, project_repo, bg_tasks
    ):
        """A project with no sandbox must soft-delete cleanly with no background task."""
        # Arrange
        project = make_project(id=42, sandbox_id=None)
        project_repo.get_by_id.return_value = project

        # Act
        await project_service.delete_project(project_id=42, user_id=1, background_tasks=bg_tasks)

        # Assert
        bg_tasks.add_task.assert_not_called()

    async def test_delete_raises_not_found_when_project_not_owned(
        self, project_service, project_repo, bg_tasks
    ):
        """A user must not be able to delete a project they don't own."""
        # Arrange
        project_repo.get_by_id.return_value = None

        # Act + Assert
        with pytest.raises(ProjectNotFoundError):
            await project_service.delete_project(
                project_id=99, user_id=999, background_tasks=bg_tasks
            )

    async def test_soft_delete_commits_transaction(
        self, project_service, project_repo, mock_db, bg_tasks
    ):
        """The soft-delete commit must happen before the response is returned."""
        # Arrange
        project_repo.get_by_id.return_value = make_project(id=42, sandbox_id=None)

        # Act
        await project_service.delete_project(project_id=42, user_id=1, background_tasks=bg_tasks)

        # Assert
        mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------
# update_project
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestUpdateProject:
    async def test_update_returns_updated_project(self, project_service, project_repo):
        """update_project must verify ownership then apply the patch."""
        # Arrange
        existing = make_project(id=42, name="Old Name")
        updated = make_project(id=42, name="New Name")
        project_repo.get_by_id.return_value = existing
        project_repo.update.return_value = updated

        # Act
        result = await project_service.update_project(
            project_id=42, user_id=1, data={"name": "New Name"}
        )

        # Assert
        project_repo.update.assert_called_once_with(42, {"name": "New Name"})
        assert result.name == "New Name"

    async def test_update_raises_not_found_for_unowned_project(
        self, project_service, project_repo
    ):
        # Arrange
        project_repo.get_by_id.return_value = None

        # Act + Assert
        with pytest.raises(ProjectNotFoundError):
            await project_service.update_project(
                project_id=99, user_id=1, data={"name": "X"}
            )
