# DeepAgents Route Usage (Current Implementation)

This document marks which `tools` routes are used by the current deepagents flow.

## Actively Used

| Route | Status | Why |
|---|---|---|
| `POST /api/v1/tools/{project_id}/execute` | Active (primary) | Called by `KrumDaytonaBackend.execute()` in `krum-langgraph/backends/krum_backend.py`. |
| `POST /api/v1/tools/{project_id}/files/download` | Active (optional) | Called by `KrumDaytonaBackend.download_files()` for middleware/batch workflows. |
| `POST /api/v1/tools/{project_id}/files/upload` | Active (optional) | Called by `KrumDaytonaBackend.upload_files()` for middleware/batch workflows. |

## Not Used By Current DeepAgents Flow (Legacy/Operational)

| Route | Status | Notes |
|---|---|---|
| `GET /api/v1/tools/` | Legacy | Tool discovery endpoint from pre-deepagents tool-calling flow. |
| `POST /api/v1/tools/{project_id}/tool/execute` | Legacy | Generic named-tool execution endpoint. |
| `POST /api/v1/tools/{project_id}/file/read` | Legacy | Per-tool endpoint superseded by primary `execute` path. |
| `POST /api/v1/tools/{project_id}/file/write` | Legacy | Per-tool endpoint superseded by primary `execute` path. |
| `DELETE /api/v1/tools/{project_id}/file` | Legacy | Per-tool endpoint superseded by primary `execute` path. |
| `POST /api/v1/tools/{project_id}/file/search` | Legacy | Per-tool endpoint superseded by primary `execute` path. |
| `POST /api/v1/tools/{project_id}/file/find` | Legacy | Per-tool endpoint superseded by primary `execute` path. |
| `GET /api/v1/tools/{project_id}/directory` | Legacy | Per-tool endpoint superseded by primary `execute` path. |
| `POST /api/v1/tools/{project_id}/directory` | Legacy | Per-tool endpoint superseded by primary `execute` path. |
| `POST /api/v1/tools/{project_id}/command` | Legacy | Older command endpoint superseded by `/{project_id}/execute`. |
| `GET /api/v1/tools/cache/stats` | Operational utility | For diagnostics; not called by deepagents runtime flow. |
| `POST /api/v1/tools/cache/invalidate/{project_id}` | Operational utility | For manual cache maintenance; not called by deepagents runtime flow. |

## Reference

- `krum-backend/app/api/v1/tools/routes.py`
- `krum-langgraph/backends/krum_backend.py`
