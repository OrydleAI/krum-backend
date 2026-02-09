"""
Integration test for execute route with real Daytona sandbox.

This test requires:
1. Backend server running (uvicorn app.main:app --reload)
2. Database with project ID 87 that has an active sandbox
3. Daytona sandbox to be running and accessible

Run with: pytest app/tests/test_execute_integration.py -v -s
"""

import httpx
import pytest


@pytest.mark.integration
@pytest.mark.asyncio
async def test_execute_ls_real_sandbox():
    """
    Integration test: Execute 'ls' command in real Daytona sandbox for project 87.
    
    This makes a real HTTP call to the backend API and executes the command
    in the actual sandbox.
    """
    # Backend URL
    base_url = "http://localhost:8000"
    project_id = 87
    
    # Test data
    payload = {
        "command": "ls"
    }
    
    async with httpx.AsyncClient(timeout=120.0) as client:
        # Execute ls command in sandbox
        response = await client.post(
            f"{base_url}/api/v1/tools/{project_id}/execute",
            json=payload
        )
        
        # Assert successful response
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        
        data = response.json()
        
        # Verify response structure (ExecuteResponse)
        assert "output" in data, "Response missing 'output' field"
        assert "exit_code" in data, "Response missing 'exit_code' field"
        assert "truncated" in data, "Response missing 'truncated' field"
        
        # Verify successful execution
        assert data["exit_code"] == 0, f"Command failed with exit code {data['exit_code']}: {data['output']}"
        
        # Output should contain directory listing
        output = data["output"]
        print(f"\n=== Full Response ===")
        print(f"Exit Code: {data['exit_code']}")
        print(f"Truncated: {data['truncated']}")
        print(f"Output Length: {len(output)}")
        print(f"Output: '{output}'")
        print(f"=====================\n")
        
        # Note: Empty output is valid for 'ls' in an empty directory
        # Just verify we got a response
        assert not data["truncated"], "Output was truncated"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_execute_pwd_real_sandbox():
    """
    Integration test: Execute 'pwd' to verify working directory is set correctly.
    """
    base_url = "http://localhost:8000"
    project_id = 87
    
    payload = {
        "command": "pwd"
    }
    
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(
            f"{base_url}/api/v1/tools/{project_id}/execute",
            json=payload
        )
        
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        
        data = response.json()
        assert data["exit_code"] == 0, f"Command failed: {data['output']}"
        
        output = data["output"].strip()
        print(f"\n=== Working Directory ===")
        print(output)
        print(f"=========================\n")
        
        # Verify we're in /workspace (the configured work_dir)
        assert "/workspace" in output or "/project" in output, \
            f"Expected working directory to be /workspace or /project, got: {output}"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_execute_echo_real_sandbox():
    """
    Integration test: Execute 'echo' command to test simple output.
    """
    base_url = "http://localhost:8000"
    project_id = 87
    
    test_message = "Hello from Krum test!"
    payload = {
        "command": f"echo '{test_message}'"
    }
    
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(
            f"{base_url}/api/v1/tools/{project_id}/execute",
            json=payload
        )
        
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        
        data = response.json()
        assert data["exit_code"] == 0, f"Command failed: {data['output']}"
        
        output = data["output"].strip()
        print(f"\n=== Echo Output ===")
        print(output)
        print(f"===================\n")
        
        assert test_message in output, f"Expected '{test_message}' in output, got: {output}"
