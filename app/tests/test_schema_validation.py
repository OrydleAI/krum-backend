"""
Standalone tests for repository auto-clone schema validation.
Does not require full app initialization or database.
"""

from datetime import datetime, timezone
from pydantic import ValidationError
import pytest

from app.schemas.project import ProjectCreate, ProjectResponse


def test_project_create_with_repo():
    """Should accept github_owner and github_repo_name together."""
    data = ProjectCreate(
        name="Test Project",
        description="Test",
        github_owner="reactjs",
        github_repo_name="react",
    )
    assert data.github_owner == "reactjs"
    assert data.github_repo_name == "react"


def test_project_create_without_repo():
    """Should accept project without repo fields."""
    data = ProjectCreate(
        name="Test Project",
        description="Test",
        github_owner=None,
        github_repo_name=None,
    )
    assert data.github_owner is None
    assert data.github_repo_name is None


def test_project_create_missing_owner():
    """Should reject if only github_repo_name is provided."""
    with pytest.raises(ValidationError) as exc_info:
        ProjectCreate(
            name="Test Project",
            github_owner=None,
            github_repo_name="react",
        )
    error_msg = str(exc_info.value)
    assert "Both github_owner and github_repo_name must be provided together" in error_msg


def test_project_create_missing_repo_name():
    """Should reject if only github_owner is provided."""
    with pytest.raises(ValidationError) as exc_info:
        ProjectCreate(
            name="Test Project",
            github_owner="reactjs",
            github_repo_name=None,
        )
    error_msg = str(exc_info.value)
    assert "Both github_owner and github_repo_name must be provided together" in error_msg


def test_project_response_with_repo():
    """ProjectResponse should include github_owner and github_repo_name."""
    now = datetime.now(timezone.utc)
    response = ProjectResponse(
        id=1,
        name="Test",
        description="Test",
        status="active",
        user_id=1,
        sandbox_id=None,
        latest_thread_id=None,
        langgraph_thread_count=0,
        created_at=now,
        updated_at=now,
        github_owner="reactjs",
        github_repo_name="react",
    )
    
    assert response.github_owner == "reactjs"
    assert response.github_repo_name == "react"


def test_project_response_without_repo():
    """ProjectResponse should work without repo fields."""
    now = datetime.now(timezone.utc)
    response = ProjectResponse(
        id=1,
        name="Test",
        description="Test",
        status="active",
        user_id=1,
        sandbox_id=None,
        latest_thread_id=None,
        langgraph_thread_count=0,
        created_at=now,
        updated_at=now,
        github_owner=None,
        github_repo_name=None,
    )
    
    assert response.github_owner is None
    assert response.github_repo_name is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
