"""
Shared factory helpers for building test fixtures.

These produce lightweight SimpleNamespace/dict objects that mimic
the shape of ORM models without requiring a database connection.
Tests should verify *intended behaviour* – what the code is designed
to do – rather than merely asserting against implementation details.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional


# ---------------------------------------------------------------------------
# User factory
# ---------------------------------------------------------------------------

def make_user(
    *,
    id: int = 1,
    email: str = "testuser@krum.dev",
    name: str = "Test User",
) -> SimpleNamespace:
    """Build a minimal user-like object for dependency overrides."""
    return SimpleNamespace(id=id, email=email, name=name)


# ---------------------------------------------------------------------------
# Project factory
# ---------------------------------------------------------------------------

def make_project(
    *,
    id: int = 42,
    user_id: int = 1,
    name: str = "Test Project",
    description: Optional[str] = "A test project",
    sandbox_id: Optional[str] = "sbx-test-001",
    status: str = "active",
    is_deleted: bool = False,
    arch_canvas_data: Optional[dict] = None,
    arch_canvas_version: int = 0,
    latest_thread_id: Optional[str] = None,
    thread_count: int = 0,
    created_at: Optional[datetime] = None,
    updated_at: Optional[datetime] = None,
    sandbox: Optional[SimpleNamespace] = None,
    threads: Optional[list] = None,
) -> SimpleNamespace:
    """Build a project-like namespace.

    Intent: allows service/route tests to operate on a realistic
    project shape without hitting the database.
    """
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        id=id,
        user_id=user_id,
        name=name,
        description=description,
        sandbox_id=sandbox_id,
        status=status,
        is_deleted=is_deleted,
        arch_canvas_data=arch_canvas_data or {},
        arch_canvas_version=arch_canvas_version,
        latest_thread_id=latest_thread_id,
        thread_count=thread_count,
        created_at=created_at or now,
        updated_at=updated_at or now,
        sandbox=sandbox,
        threads=threads or [],
    )


# ---------------------------------------------------------------------------
# Thread factory
# ---------------------------------------------------------------------------

def make_thread(
    *,
    id: int = 1,
    project_id: int = 42,
    langgraph_thread_id: str = "lg-thread-abc",
    title: Optional[str] = "Thread 1",
    is_latest: bool = True,
    created_at: Optional[datetime] = None,
) -> SimpleNamespace:
    """Build a thread-like namespace.

    Intent: lets thread-service tests verify latest-flag semantics,
    ownership guards, and thread count invariants.
    """
    return SimpleNamespace(
        id=id,
        project_id=project_id,
        langgraph_thread_id=langgraph_thread_id,
        title=title,
        is_latest=is_latest,
        created_at=created_at or datetime.now(timezone.utc),
    )


# ---------------------------------------------------------------------------
# Sandbox factory
# ---------------------------------------------------------------------------

def make_sandbox(
    *,
    id: int = 1,
    project_id: int = 42,
    sandbox_id: str = "sbx-test-001",
    sandbox_state: str = "running",
    state_checked_at: Optional[datetime] = None,
    failure_count: int = 0,
    last_failure_at: Optional[datetime] = None,
    resources: Optional[dict] = None,
    error_message: Optional[str] = None,
) -> SimpleNamespace:
    """Build a sandbox-record-like namespace.

    Intent: lets sandbox-service tests exercise cache-hit/miss logic,
    auto-start paths, and circuit-breaker behaviour without Daytona.
    """
    return SimpleNamespace(
        id=id,
        project_id=project_id,
        sandbox_id=sandbox_id,
        sandbox_state=sandbox_state,
        state_checked_at=state_checked_at,
        failure_count=failure_count,
        last_failure_at=last_failure_at,
        resources=resources or {"cpu": 2, "memory": 4, "disk": 20},
        error_message=error_message,
    )


# ---------------------------------------------------------------------------
# Tool response helpers
# ---------------------------------------------------------------------------

def make_execute_response(
    *,
    output: str = "",
    exit_code: int = 0,
    truncated: bool = False,
) -> dict[str, Any]:
    """Build a minimal execute-endpoint response shape.

    Intent: verifies that /execute returns the documented contract.
    """
    return {
        "output": output,
        "exit_code": exit_code,
        "truncated": truncated,
    }
