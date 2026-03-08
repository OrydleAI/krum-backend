"""
Synchronous tool implementations for Daytona sandbox operations.

Provides LangGraph-compatible tool functions for file system and
process operations. Each tool returns a standardized response format:
{
    "success": bool,
    "error": str | None,
    "data": Any
}

Flow:
1. project_id passed from LangGraph state config
2. SandboxService.get_sandbox_id_cached() → cache hit or DB lookup
3. DaytonaClient.get_sandbox() → Daytona SDK sandbox instance
4. Execute tool operation on sandbox
5. Return standardized {success, error, data} response

NOTE: Service methods remain async to integrate with FastAPI async ecosystem.
DeepAgents Phase 1 methods (download_files, upload_files, execute) use sync
Daytona SDK calls wrapped in asyncio.to_thread for non-blocking operation.
"""

import logging
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.infrastructure.daytona.client import get_daytona_client, DaytonaClient
from app.domain.projects.exceptions import SandboxNotFoundError
from app.services.sandbox_service import SandboxService

logger = logging.getLogger(__name__)


def _get_work_dir() -> str:
    """Get configured sandbox working directory."""
    settings = get_settings()
    return settings.sandbox_work_dir


def tool_response(success: bool, data: Any = None, error: Optional[str] = None) -> Dict[str, Any]:
    """Create standardized tool response."""
    return {
        "success": success,
        "error": error,
        "data": data,
    }


# ---------------------------------------------------------------------------
# Lightweight in-memory cache: project_id → user_id
# ---------------------------------------------------------------------------

_PROJECT_USER_CACHE_TTL = 300  # 5 minutes default

class _ProjectUserCache:
    """Thread-safe TTL cache for project_id → user_id mappings."""

    def __init__(self, ttl_seconds: int = _PROJECT_USER_CACHE_TTL) -> None:
        self._ttl = timedelta(seconds=ttl_seconds)
        self._data: Dict[int, tuple[int, datetime]] = {}  # project_id → (user_id, expires_at)
        self._lock = Lock()

    def get(self, project_id: int) -> Optional[int]:
        with self._lock:
            entry = self._data.get(project_id)
            if entry is None:
                return None
            user_id, expires_at = entry
            if datetime.now(timezone.utc) > expires_at:
                del self._data[project_id]
                return None
            return user_id

    def set(self, project_id: int, user_id: int) -> None:
        with self._lock:
            self._data[project_id] = (user_id, datetime.now(timezone.utc) + self._ttl)

    def invalidate(self, project_id: int) -> None:
        with self._lock:
            self._data.pop(project_id, None)


_project_user_cache = _ProjectUserCache()


class SyncToolsService:
    """
    Synchronous tools service for Daytona sandbox operations.
    
    All methods are designed to be called with a project_id, which is
    used to look up the sandbox_id via SandboxService (with caching).
    
    Flow:
        project_id → SandboxService.get_sandbox_id_cached() → DaytonaClient → tool op
    """
    
    def __init__(self, db: AsyncSession):
        self.db = db
        self._sandbox_service = SandboxService(db)
        self._daytona: Optional[DaytonaClient] = None
    
    @property
    def daytona(self) -> DaytonaClient:
        """Lazy-load Daytona client."""
        if self._daytona is None:
            self._daytona = get_daytona_client()
        return self._daytona
    
    async def _get_sandbox(self, project_id: int):
        """
        Get Daytona sandbox instance for project.
        
        Automatically ensures sandbox is running before returning.
        Uses cached sandbox_id lookup to avoid DB hits on every tool call.
        """
        # Get sandbox_id from cache (or DB on miss) - FAST PATH
        sandbox_id = await self._sandbox_service.get_sandbox_id_cached(project_id)
        
        # Get user_id from cache, falling back to DB on miss
        user_id = _project_user_cache.get(project_id)
        if user_id is None:
            project = await self._sandbox_service.project_repo.get_by_id(project_id)
            if not project:
                raise SandboxNotFoundError(f"Project {project_id} not found")
            user_id = project.user_id
            _project_user_cache.set(project_id, user_id)
        
        # Ensure sandbox is running (uses its own cache with 30s TTL)
        await self._sandbox_service.ensure_sandbox_running(project_id, user_id)
        
        # Return sandbox instance using cached sandbox_id
        return await self._sandbox_service.daytona_repo.get_sandbox(sandbox_id)
    
    # =========================================================================
    # Legacy direct tool methods
    # =========================================================================
    
    async def file_read(self, project_id: int, path: str) -> Dict[str, Any]:
        """
        Read file content from sandbox.
        
        Args:
            project_id: Project ID
            path: File path relative to workspace
            
        Returns:
            Tool response with file content in data.content
        """
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            full_path = f"{work_dir}/{path}" if not path.startswith("/") else path
            
            content = await self._sandbox_service.daytona_repo.download_file(sandbox, full_path)
            decoded_content = content.decode("utf-8")
            
            logger.info("[file_read] Read %d chars from %s", len(decoded_content), path)
            return tool_response(True, data={"content": decoded_content})
            
        except SandboxNotFoundError as e:
            logger.error("[file_read] Sandbox not found: %s", e)
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error("[file_read] Error reading %s: %s", path, e)
            return tool_response(False, error=f"Failed to read file: {str(e)}")
    
    async def file_write(
        self,
        project_id: int,
        path: str,
        content: str,
    ) -> Dict[str, Any]:
        """
        Write content to file in sandbox.
        
        Args:
            project_id: Project ID
            path: File path relative to workspace
            content: Content to write
            
        Returns:
            Tool response with bytes_written in data
        """
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            full_path = f"{work_dir}/{path}" if not path.startswith("/") else path
            
            encoded = content.encode("utf-8")
            await self._sandbox_service.daytona_repo.upload_file(
                sandbox, encoded, full_path
            )
            
            logger.info("[file_write] Wrote %d bytes to %s", len(encoded), path)
            return tool_response(True, data={"bytes_written": len(encoded), "path": path})
            
        except SandboxNotFoundError as e:
            logger.error("[file_write] Sandbox not found: %s", e)
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error("[file_write] Error writing %s: %s", path, e)
            return tool_response(False, error=f"Failed to write file: {str(e)}")
    
    async def file_delete(
        self,
        project_id: int,
        path: str,
        recursive: bool = False,
    ) -> Dict[str, Any]:
        """
        Delete file from sandbox.
        
        Args:
            project_id: Project ID
            path: File path relative to workspace
            recursive: If True, delete directories recursively
            
        Returns:
            Tool response indicating success
        """
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            full_path = f"{work_dir}/{path}" if not path.startswith("/") else path
            
            await self._sandbox_service.daytona_repo.delete_file(
                sandbox, full_path, recursive=recursive
            )
            
            logger.info("[file_delete] Deleted %s (recursive=%s)", path, recursive)
            return tool_response(True, data={"deleted": path})
            
        except SandboxNotFoundError as e:
            logger.error("[file_delete] Sandbox not found: %s", e)
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error("[file_delete] Error deleting %s: %s", path, e)
            return tool_response(False, error=f"Failed to delete file: {str(e)}")
    
    async def file_search_content(
        self,
        project_id: int,
        path: str,
        pattern: str,
    ) -> Dict[str, Any]:
        """
        Search for pattern in file contents (grep-like).
        
        Args:
            project_id: Project ID
            path: Directory or file path to search
            pattern: Search pattern to match
            
        Returns:
            Tool response with matches list
        """
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            full_path = f"{work_dir}/{path}" if not path.startswith("/") else path
            
            matches = await self._sandbox_service.daytona_repo.find_files(
                sandbox, full_path, pattern
            )
            
            results = [
                {
                    "file": m.file,
                    "line": m.line,
                    "content": m.content,
                }
                for m in matches
            ]
            
            logger.info("[file_search_content] Found %d matches for '%s' in %s", len(results), pattern, path)
            return tool_response(True, data={"matches": results, "count": len(results)})
            
        except SandboxNotFoundError as e:
            logger.error("[file_search_content] Sandbox not found: %s", e)
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error("[file_search_content] Error searching %s: %s", path, e)
            return tool_response(False, error=f"Failed to search files: {str(e)}")
    
    async def file_find(
        self,
        project_id: int,
        path: str,
        pattern: str,
    ) -> Dict[str, Any]:
        """
        Find files by glob pattern.
        
        Args:
            project_id: Project ID
            path: Root directory to search from
            pattern: Glob pattern (e.g., "*.py", "test_*")
            
        Returns:
            Tool response with matching file paths
        """
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            full_path = f"{work_dir}/{path}" if not path.startswith("/") else path
            
            result = await self._sandbox_service.daytona_repo.search_files(
                sandbox, full_path, pattern
            )
            files = result.files if hasattr(result, 'files') else []
            
            logger.info("[file_find] Found %d files matching '%s' in %s", len(files), pattern, path)
            return tool_response(True, data={"files": files, "count": len(files)})
            
        except SandboxNotFoundError as e:
            logger.error("[file_find] Sandbox not found: %s", e)
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error("[file_find] Error finding files in %s: %s", path, e)
            return tool_response(False, error=f"Failed to find files: {str(e)}")
    
    async def file_replace_content(
        self,
        project_id: int,
        files: List[str],
        pattern: str,
        new_value: str,
    ) -> Dict[str, Any]:
        """
        Search and replace in multiple files.
        
        Args:
            project_id: Project ID
            files: List of file paths to modify
            pattern: Pattern to search for
            new_value: Replacement text
            
        Returns:
            Tool response with replacement results
        """
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            
            # Convert relative paths to absolute
            full_paths = [
                f"{work_dir}/{f}" if not f.startswith("/") else f
                for f in files
            ]
            
            results = await self._sandbox_service.daytona_repo.replace_in_files(
                sandbox, full_paths, pattern, new_value
            )
            
            result_list = [
                {
                    "file": r.file,
                    "success": r.success,
                    "error": r.error if hasattr(r, 'error') else None,
                }
                for r in results
            ]
            
            success_count = sum(1 for r in result_list if r["success"])
            logger.info("[file_replace_content] Replaced '%s' in %d/%d files", pattern, success_count, len(files))
            
            return tool_response(
                True,
                data={
                    "results": result_list,
                    "success_count": success_count,
                    "total_files": len(files),
                }
            )
            
        except SandboxNotFoundError as e:
            logger.error("[file_replace_content] Sandbox not found: %s", e)
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error("[file_replace_content] Error replacing in files: %s", e)
            return tool_response(False, error=f"Failed to replace in files: {str(e)}")
    
    async def directory_list(
        self,
        project_id: int,
        path: str = "",
    ) -> Dict[str, Any]:
        """
        List directory contents.
        
        Args:
            project_id: Project ID
            path: Directory path relative to workspace
            
        Returns:
            Tool response with file/directory listing
        """
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            full_path = f"{work_dir}/{path}".rstrip("/") if path else work_dir
            
            files = await self._sandbox_service.daytona_repo.list_files(
                sandbox, full_path
            )
            
            entries = [
                {
                    "name": f.name,
                    "is_dir": f.is_dir,
                    "size": f.size,
                    "mode": f.mode,
                    "mod_time": f.mod_time,
                }
                for f in files
            ]
            
            logger.info("[directory_list] Listed %d entries in %s", len(entries), path or "/")
            return tool_response(True, data={"entries": entries, "count": len(entries)})
            
        except SandboxNotFoundError as e:
            logger.error("[directory_list] Sandbox not found: %s", e)
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error("[directory_list] Error listing %s: %s", path, e)
            return tool_response(False, error=f"Failed to list directory: {str(e)}")
    
    async def directory_create(
        self,
        project_id: int,
        path: str,
        mode: str = "755",
    ) -> Dict[str, Any]:
        """
        Create directory in sandbox.
        
        Args:
            project_id: Project ID
            path: Directory path relative to workspace
            mode: Permissions in octal (default: 755)
            
        Returns:
            Tool response indicating success
        """
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            full_path = f"{work_dir}/{path}" if not path.startswith("/") else path
            
            await self._sandbox_service.daytona_repo.create_folder(
                sandbox, full_path, mode
            )
            
            logger.info("[directory_create] Created directory %s with mode %s", path, mode)
            return tool_response(True, data={"created": path, "mode": mode})
            
        except SandboxNotFoundError as e:
            logger.error("[directory_create] Sandbox not found: %s", e)
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error("[directory_create] Error creating %s: %s", path, e)
            return tool_response(False, error=f"Failed to create directory: {str(e)}")
    
    # =========================================================================
    # Process Tools
    # =========================================================================
    
    async def command_execute(
        self,
        project_id: int,
        command: str,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute shell command in sandbox (legacy per-tool route).
        
        Args:
            project_id: Project ID
            command: Shell command to execute
            cwd: Working directory (relative to workspace)
            env: Environment variables
            timeout: Timeout in seconds (0 = no timeout)
            
        Returns:
            Tool response with stdout, stderr, exit_code

        Note:
            Not used by current deepagents flow. Kept for legacy route
            compatibility (`POST /api/v1/tools/{project_id}/command`).
        """
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            
            # Build working directory
            exec_cwd = None
            if cwd:
                exec_cwd = f"{work_dir}/{cwd}" if not cwd.startswith("/") else cwd
            else:
                exec_cwd = work_dir
            
            result = await self._sandbox_service.daytona_repo.execute_command(
                sandbox,
                command,
                cwd=exec_cwd,
                timeout=timeout,
            )
            
            logger.info("[command_execute] Executed '%s' with exit code %s", command, result['exit_code'])
            return tool_response(
                success=result["exit_code"] == 0,
                data=result,
                error=None if result["exit_code"] == 0 else f"Command exited with code {result['exit_code']}",
            )
            
        except SandboxNotFoundError as e:
            logger.error("[command_execute] Sandbox not found: %s", e)
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error("[command_execute] Error executing '%s': %s", command, e)
            return tool_response(False, error=f"Failed to execute command: {str(e)}")

    # =========================================================================
    # DeepAgents Integration Methods (Phase 1)
    # =========================================================================
    
    async def download_files(
        self,
        project_id: int,
        paths: List[str],
    ) -> List[Dict[str, Any]]:
        """
        Batch download files using Daytona's native batch API.
        
        Returns base64-encoded content for JSON transport.
        For future middleware support (SummarizationMiddleware).
        
        Args:
            project_id: Project ID
            paths: List of file paths to download
            
        Returns:
            List of FileDownloadResponse dicts
        """
        import asyncio
        import base64
        from daytona import FileDownloadRequest
        
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            
            # Convert relative paths to absolute and create mapping
            full_paths = [
                f"{work_dir}/{p}" if not p.startswith("/") else p
                for p in paths
            ]
            # Map absolute paths back to original requested paths
            path_mapping = {full: orig for full, orig in zip(full_paths, paths)}
            
            def _batch_download():
                """Sync wrapper for Daytona batch download."""
                # Use Daytona's native batch download API
                download_requests = [
                    FileDownloadRequest(source=path) for path in full_paths
                ]
                return sandbox.fs.download_files(download_requests)
            
            # Execute batch download in thread to avoid blocking
            daytona_responses = await asyncio.to_thread(_batch_download)
            
            # Convert to our response format with base64 encoding
            # Map resp.source (absolute) back to original requested path
            results = []
            for resp in daytona_responses:
                # Get original requested path
                original_path = path_mapping.get(resp.source, resp.source)
                
                if resp.result is not None:  # Handle empty files correctly
                    b64_content = base64.b64encode(resp.result).decode("utf-8")
                    results.append({
                        "path": original_path,
                        "content": b64_content,
                        "error": None,
                    })
                    logger.info("[download_files] Downloaded %s (%d bytes)", original_path, len(resp.result))
                else:
                    results.append({
                        "path": original_path,
                        "content": None,
                        "error": "Download failed",
                    })
                    logger.error("[download_files] Failed to download %s", original_path)
            
            return results
            
        except Exception as e:
            logger.error("[download_files] Batch download error: %s", e)
            return [
                {"path": p, "content": None, "error": str(e)}
                for p in paths
            ]
    
    async def upload_files(
        self,
        project_id: int,
        files: List[Dict[str, str]],
    ) -> List[Dict[str, Any]]:
        """
        Batch upload files using Daytona's native batch API.
        
        Expects base64-encoded content from JSON request, decodes to bytes for Daytona.
        For future middleware support (SkillsMiddleware, MemoryMiddleware).
        
        Args:
            project_id: Project ID
            files: List of dicts with 'path' and 'content' (base64-encoded)
            
        Returns:
            List of FileUploadResponse dicts
        """
        import asyncio
        import base64
        import binascii
        from daytona import FileUpload
        
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            
            # Validate and decode all base64 content first
            decoded_files: List[tuple] = []
            results: List[Dict[str, Any]] = []
            
            for file_item in files:
                path = file_item["path"]
                full_path = f"{work_dir}/{path}" if not path.startswith("/") else path
                
                try:
                    # Validate base64 encoding
                    content_bytes = base64.b64decode(file_item["content"], validate=True)
                    decoded_files.append((full_path, content_bytes, path))
                    results.append({"path": path, "error": None})
                except (binascii.Error, ValueError) as e:
                    logger.error("[upload_files] Invalid base64 for %s: %s", path, e)
                    results.append({
                        "path": path,
                        "error": f"Invalid base64 encoding: {str(e)}",
                    })
            
            def _batch_upload():
                """Sync wrapper for Daytona batch upload."""
                # Use Daytona's native batch upload API
                upload_requests = [
                    FileUpload(source=content, destination=full_path)
                    for full_path, content, _ in decoded_files
                ]
                sandbox.fs.upload_files(upload_requests)
            
            # Execute batch upload in thread if we have valid files
            if decoded_files:
                await asyncio.to_thread(_batch_upload)
                logger.info("[upload_files] Uploaded %d files", len(decoded_files))
            
            return results
            
        except Exception as e:
            logger.error("[upload_files] Batch upload error: %s", e)
            return [
                {"path": f["path"], "error": str(e)}
                for f in files
            ]
    
    async def execute(
        self,
        project_id: int,
        command: str,
    ) -> Dict[str, Any]:
        """
        Execute shell command in sandbox (DeepAgents-compatible).
        
        This is the PRIMARY method used by KrumDaytonaBackend.execute().
        All file operations from BaseSandbox (read, write, edit, ls, grep, glob)
        route through this endpoint.
        
        Args:
            project_id: Project ID
            command: Shell command to execute
            
        Returns:
            ExecuteResponse dict with output, exit_code, truncated
        """
        import asyncio
        
        try:
            sandbox = await self._get_sandbox(project_id)
            work_dir = _get_work_dir()
            
            def _execute_sync():
                """Sync wrapper for Daytona process.exec."""
                # Execute with working directory set directly
                result = sandbox.process.exec(
                    command, 
                    cwd=work_dir,
                    timeout=30 * 60
                )
                return result
            
            # Execute in thread to avoid blocking (Daytona SDK is sync)
            result = await asyncio.to_thread(_execute_sync)
            
            # Daytona combines stdout/stderr in result.result
            # Per deepagents_cli/integrations/daytona.py line 59
            output = result.result
            exit_code = result.exit_code
            
            # Truncate large output to avoid wasting LLM context tokens
            MAX_OUTPUT_SIZE = 100_000  # ~100KB
            truncated = False
            if len(output) > MAX_OUTPUT_SIZE:
                output = output[:MAX_OUTPUT_SIZE] + "\n\n... [output truncated]"
                truncated = True
            
            logger.info("[execute] Command exited with code %s", exit_code)
            
            return {
                "output": output,
                "exit_code": exit_code,
                "truncated": truncated,
            }
            
        except Exception as e:
            logger.error("[execute] Error executing '%s': %s", command, e)
            return {
                "output": f"Error: {str(e)}",
                "exit_code": 1,
                "truncated": False,
            }


# Tool registry mapping tool names to method references
TOOL_REGISTRY: Dict[str, str] = {
    "file_read": "file_read",
    "file_write": "file_write",
    "file_delete": "file_delete",
    "file_search_content": "file_search_content",
    "file_find": "file_find",
    "file_replace_content": "file_replace_content",
    "directory_list": "directory_list",
    "directory_create": "directory_create",
    "command_execute": "command_execute",
}


def get_available_tools() -> List[str]:
    """Get list of available tool names."""
    return list(TOOL_REGISTRY.keys())
