# Tools Service Module

This module provides AI-compatible tool functions for Daytona sandbox operations. It exposes file system and process operations that can be called by LangGraph agents.

I HAVE TO VERIFY THE TOOLS AUTH SYSTEM.

## Architecture

```
tools/
├── __init__.py           # Module exports
├── README.md             # This file
├── sync_tools.py         # Synchronous tool implementations
└── async_tools.py        # Async tool implementations (future)
```

## Flow: project_id → Tool Execution

```
┌─────────────────┐     ┌───────────────────────┐     ┌────────────────┐
│  LangGraph      │     │   SandboxService      │     │  DaytonaClient │
│  (project_id)   │────▶│  get_sandbox_id_cached│────▶│  get_sandbox() │
└─────────────────┘     │  (cache or DB lookup) │     └────────────────┘
                        └───────────────────────┘              │
                                                               ▼
┌─────────────────┐     ┌───────────────────────┐     ┌────────────────┐
│  Tool Response  │◀────│   SyncToolsService    │◀────│  sandbox.fs.*  │
│  {success,      │     │   file_read(), etc.   │     │  sandbox.proc.*│
│   error, data}  │     └───────────────────────┘     └────────────────┘
└─────────────────┘
```

## Sandbox Caching

The caching layer is integrated into `SandboxService` (not standalone). It caches `project_id → sandbox_id` mappings with 5-minute TTL.

```python
from app.services.sandbox_service import SandboxService, get_sandbox_cache

# Use via SandboxService (recommended)
sandbox_service = SandboxService(db)
sandbox_id = await sandbox_service.get_sandbox_id_cached(project_id)

# Direct cache access (for stats/invalidation)
cache = get_sandbox_cache()
cache.invalidate(project_id)  # Call on sandbox delete
print(cache.get_stats())
```

## Available Tools

### File System Tools

| Tool Name | Description | Daytona SDK Method |
|-----------|-------------|-------------------|
| `file_read` | Read file content from sandbox | `sandbox.fs.download_file()` |
| `file_write` | Write content to file in sandbox | `sandbox.fs.upload_file()` |
| `file_delete` | Delete file from sandbox | `sandbox.fs.delete_file()` |
| `file_search_content` | Search file contents (grep-like) | `sandbox.fs.find_files()` |
| `file_find` | Find files by glob pattern | `sandbox.fs.search_files()` |
| `file_replace_content` | Search & replace in files | `sandbox.fs.replace_in_files()` |
| `directory_list` | List directory contents | `sandbox.fs.list_files()` |
| `directory_create` | Create directory | `sandbox.fs.create_folder()` |

### Process Tools

| Tool Name | Description | Daytona SDK Method |
|-----------|-------------|-------------------|
| `command_execute` | Execute shell command | `sandbox.process.exec()` |

## Tool Response Format

All tools return a standardized response format:

```python
{
    "success": bool,      # Whether the operation succeeded
    "error": str | None,  # Error message if failed
    "data": Any           # Operation result data
}
```

## Usage with LangGraph

The tools are designed to be called from LangGraph agents. The `project_id` is passed via LangGraph state configuration, and the backend handles:

1. Looking up `sandbox_id` from cache (or DB if cache miss)
2. Getting the Daytona sandbox instance
3. Executing the tool operation
4. Returning standardized response

### Current DeepAgents API Call (Primary)

```
POST /api/v1/tools/{project_id}/execute
{
    "command": "ls -la /"
}
```

### Response

```json
{
    "output": "total 8\ndrwxr-xr-x 2 root root 4096 Jan  1 00:00 .",
    "exit_code": 0,
    "truncated": false
}
```

### Legacy API Calls (Not used by current deepagents flow)

- `GET /api/v1/tools/`
- `POST /api/v1/tools/{project_id}/tool/execute`
- Per-tool endpoints under:
  - `/api/v1/tools/{project_id}/file/*`
  - `/api/v1/tools/{project_id}/directory`
  - `/api/v1/tools/{project_id}/command`

## Adding New Tools

1. Add the tool method to `SyncToolsService` in `sync_tools.py`
2. Register the tool in the `TOOLS` mapping
3. Add corresponding async version in `async_tools.py` (optional)
4. Update this README

## Dependencies

- `daytona` - Daytona Python SDK
- `sqlalchemy` - Database access for sandbox lookup
- `cachetools` - TTL cache implementation
