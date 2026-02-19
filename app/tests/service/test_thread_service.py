"""
Service tests for ThreadService – thread lifecycle and latest-flag integrity.

ThreadService is a critical business workflow layer:
- Creating a thread must atomically demote all sibling threads
  so exactly ONE thread per project carries is_latest=True.
- Listing/updating threads must enforce project ownership.
- update_latest_thread must correctly promote a new thread
  and demote the previous one.

All dependencies (repositories, DB session) are mocked so these
tests run deterministically without any database connection.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.projects.exceptions import ProjectNotFoundError, ThreadNotFoundError
from app.services.thread_service import ThreadService
from app.tests.factories import make_project, make_thread


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_db() -> MagicMock:
    db = MagicMock(spec=AsyncSession)
    db.commit = AsyncMock()
    return db


@pytest.fixture
def project_repo() -> MagicMock:
    repo = MagicMock()
    repo.get_by_id = AsyncMock()
    repo.update_latest_thread = AsyncMock()
    repo.increment_thread_count = AsyncMock()
    return repo


@pytest.fixture
def thread_repo() -> MagicMock:
    repo = MagicMock()
    repo.set_all_not_latest = AsyncMock()
    repo.create = AsyncMock()
    repo.get_by_project = AsyncMock()
    repo.get_by_project_paginated = AsyncMock()
    repo.get_by_langgraph_id = AsyncMock()
    repo.set_as_latest = AsyncMock()
    return repo


@pytest.fixture
def thread_service(mock_db, project_repo, thread_repo) -> ThreadService:
    svc = ThreadService(mock_db)
    svc.project_repo = project_repo
    svc.thread_repo = thread_repo
    return svc


# ---------------------------------------------------------------------------
# create_thread
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestCreateThread:
    """Creating a thread must preserve single-latest invariant."""

    async def test_create_thread_demotes_all_existing_threads_first(
        self, thread_service, project_repo, thread_repo
    ):
        """The core invariant: set_all_not_latest must be called before creation.

        This guarantees no two threads share is_latest=True.
        """
        # Arrange
        project = make_project(id=42, user_id=1)
        project_repo.get_by_id.return_value = project
        new_thread = make_thread(id=5, project_id=42, langgraph_thread_id="lg-new", is_latest=True)
        thread_repo.create.return_value = new_thread

        # Act
        result = await thread_service.create_thread(
            project_id=42,
            user_id=1,
            langgraph_thread_id="lg-new",
            title="New Thread",
        )

        # Assert – set_all_not_latest must be called before create
        thread_repo.set_all_not_latest.assert_called_once_with(42)
        thread_repo.create.assert_called_once()
        assert result.is_latest is True
        assert result.langgraph_thread_id == "lg-new"

    async def test_create_thread_updates_project_latest_thread_id(
        self, thread_service, project_repo, thread_repo
    ):
        """Project.latest_thread_id must be updated so the UI shows the newest thread."""
        # Arrange
        project_repo.get_by_id.return_value = make_project(id=42)
        thread_repo.create.return_value = make_thread(project_id=42, langgraph_thread_id="lg-abc")

        # Act
        await thread_service.create_thread(
            project_id=42, user_id=1, langgraph_thread_id="lg-abc"
        )

        # Assert
        project_repo.update_latest_thread.assert_called_once_with(42, "lg-abc")

    async def test_create_thread_increments_project_thread_count(
        self, thread_service, project_repo, thread_repo
    ):
        """Thread count on the project must increment so pagination totals stay correct."""
        # Arrange
        project_repo.get_by_id.return_value = make_project(id=42)
        thread_repo.create.return_value = make_thread(project_id=42)

        # Act
        await thread_service.create_thread(project_id=42, user_id=1, langgraph_thread_id="lg-x")

        # Assert
        project_repo.increment_thread_count.assert_called_once_with(42)

    async def test_create_thread_raises_project_not_found_when_not_owned(
        self, thread_service, project_repo
    ):
        """User B must not create threads in User A's project (ownership guard)."""
        # Arrange – repo returns None meaning project not found or wrong owner
        project_repo.get_by_id.return_value = None

        # Act + Assert
        with pytest.raises(ProjectNotFoundError):
            await thread_service.create_thread(
                project_id=99, user_id=999, langgraph_thread_id="lg-bad"
            )

    async def test_create_thread_commits_transaction(
        self, thread_service, mock_db, project_repo, thread_repo
    ):
        """Transaction must be committed so the new thread is durable."""
        # Arrange
        project_repo.get_by_id.return_value = make_project(id=42)
        thread_repo.create.return_value = make_thread(project_id=42)

        # Act
        await thread_service.create_thread(project_id=42, user_id=1, langgraph_thread_id="lg-y")

        # Assert
        mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------
# get_project_threads
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestGetProjectThreads:
    async def test_returns_threads_when_project_is_owned(
        self, thread_service, project_repo, thread_repo
    ):
        """Authenticated project owners can list their threads."""
        # Arrange
        project_repo.get_by_id.return_value = make_project(id=42)
        threads = [make_thread(id=1), make_thread(id=2, is_latest=False)]
        thread_repo.get_by_project.return_value = threads

        # Act
        result = await thread_service.get_project_threads(project_id=42, user_id=1)

        # Assert
        assert len(result) == 2
        thread_repo.get_by_project.assert_called_once_with(42)

    async def test_raises_project_not_found_for_unowned_project(
        self, thread_service, project_repo
    ):
        """A user cannot list threads of a project they do not own."""
        # Arrange
        project_repo.get_by_id.return_value = None

        # Act + Assert
        with pytest.raises(ProjectNotFoundError):
            await thread_service.get_project_threads(project_id=99, user_id=777)


# ---------------------------------------------------------------------------
# update_latest_thread
# ---------------------------------------------------------------------------


@pytest.mark.service
class TestUpdateLatestThread:
    async def test_promotes_target_thread_and_demotes_others(
        self, thread_service, project_repo, thread_repo
    ):
        """Switching active thread must call set_as_latest so UI shows correct thread."""
        # Arrange
        project_repo.get_by_id.return_value = make_project(id=42)
        target_thread = make_thread(id=7, project_id=42, langgraph_thread_id="lg-target")
        thread_repo.get_by_langgraph_id.return_value = target_thread

        # Act
        await thread_service.update_latest_thread(
            project_id=42, user_id=1, langgraph_thread_id="lg-target"
        )

        # Assert
        thread_repo.set_as_latest.assert_called_once_with(7, 42)
        project_repo.update_latest_thread.assert_called_once_with(42, "lg-target")

    async def test_raises_thread_not_found_for_unknown_langgraph_id(
        self, thread_service, project_repo, thread_repo
    ):
        """Promoting a non-existent thread ID must fail fast with a clear error."""
        # Arrange
        project_repo.get_by_id.return_value = make_project(id=42)
        thread_repo.get_by_langgraph_id.return_value = None

        # Act + Assert
        with pytest.raises(ThreadNotFoundError):
            await thread_service.update_latest_thread(
                project_id=42, user_id=1, langgraph_thread_id="lg-ghost"
            )

    async def test_raises_thread_not_found_when_thread_belongs_to_different_project(
        self, thread_service, project_repo, thread_repo
    ):
        """A thread from project 99 must not be promotable in project 42 (cross-project guard)."""
        # Arrange
        project_repo.get_by_id.return_value = make_project(id=42)
        wrong_project_thread = make_thread(id=7, project_id=99, langgraph_thread_id="lg-other")
        thread_repo.get_by_langgraph_id.return_value = wrong_project_thread

        # Act + Assert
        with pytest.raises(ThreadNotFoundError):
            await thread_service.update_latest_thread(
                project_id=42, user_id=1, langgraph_thread_id="lg-other"
            )
