#!/usr/bin/env python
"""Quick test for repository auto-clone feature schema validation."""

import sys
from datetime import datetime, timezone
from pydantic import ValidationError

from app.schemas.project import ProjectCreate, ProjectResponse

print("=" * 70)
print("Testing Repository Auto-Clone Feature - Schema Validation")
print("=" * 70)

tests_passed = 0
tests_failed = 0

# Test 1: Create with repo
try:
    data = ProjectCreate(name="Test", github_owner="reactjs", github_repo_name="react")
    assert data.github_owner == "reactjs"
    assert data.github_repo_name == "react"
    print("✓ Test 1: Create with repo - PASSED")
    tests_passed += 1
except Exception as e:
    print(f"✗ Test 1: Create with repo - FAILED: {e}")
    tests_failed += 1

# Test 2: Create without repo
try:
    data = ProjectCreate(name="Test", description="No repo", github_owner=None, github_repo_name=None)
    assert data.github_owner is None
    assert data.github_repo_name is None
    print("✓ Test 2: Create without repo - PASSED")
    tests_passed += 1
except Exception as e:
    print(f"✗ Test 2: Create without repo - FAILED: {e}")
    tests_failed += 1

# Test 3: Reject missing owner
try:
    ProjectCreate(name="Test", github_owner=None, github_repo_name="react")
    print("✗ Test 3: Reject missing owner - FAILED (should have raised error)")
    tests_failed += 1
except ValidationError as e:
    if "must be provided together" in str(e):
        print("✓ Test 3: Reject missing owner - PASSED")
        tests_passed += 1
    else:
        print(f"✗ Test 3: Reject missing owner - FAILED (wrong error): {e}")
        tests_failed += 1

# Test 4: Reject missing repo name
try:
    ProjectCreate(name="Test", github_owner="reactjs", github_repo_name=None)
    print("✗ Test 4: Reject missing repo name - FAILED (should have raised error)")
    tests_failed += 1
except ValidationError as e:
    if "must be provided together" in str(e):
        print("✓ Test 4: Reject missing repo name - PASSED")
        tests_passed += 1
    else:
        print(f"✗ Test 4: Reject missing repo name - FAILED (wrong error): {e}")
        tests_failed += 1

# Test 5: Response with repo
try:
    now = datetime.now(timezone.utc)
    response = ProjectResponse(
        id=1, name="Test", description="Test", status="active", user_id=1,
        sandbox_id=None, latest_thread_id=None, langgraph_thread_count=0,
        created_at=now, updated_at=now,
        github_owner="reactjs", github_repo_name="react"
    )
    assert response.github_owner == "reactjs"
    assert response.github_repo_name == "react"
    print("✓ Test 5: Response with repo - PASSED")
    tests_passed += 1
except Exception as e:
    print(f"✗ Test 5: Response with repo - FAILED: {e}")
    tests_failed += 1

# Test 6: Response without repo
try:
    now = datetime.now(timezone.utc)
    response = ProjectResponse(
        id=1, name="Test", description="Test", status="active", user_id=1,
        sandbox_id=None, latest_thread_id=None, langgraph_thread_count=0,
        created_at=now, updated_at=now,
        github_owner=None, github_repo_name=None
    )
    assert response.github_owner is None
    assert response.github_repo_name is None
    print("✓ Test 6: Response without repo - PASSED")
    tests_passed += 1
except Exception as e:
    print(f"✗ Test 6: Response without repo - FAILED: {e}")
    tests_failed += 1

print("\n" + "=" * 70)
print(f"Results: {tests_passed} passed, {tests_failed} failed")
print("=" * 70)

sys.exit(0 if tests_failed == 0 else 1)
