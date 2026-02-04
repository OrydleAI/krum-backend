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
"""

import logging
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
        
        # Get project to extract user_id (still needs DB, but only once per session)
        # TODO: Consider caching user_id as well if this becomes a bottleneck
        project = await self._sandbox_service.project_repo.get_by_id(project_id)
        if not project:
            raise SandboxNotFoundError(f"Project {project_id} not found")
        
        # Ensure sandbox is running (uses its own cache with 30s TTL)
        await self._sandbox_service.ensure_sandbox_running(project_id, project.user_id)
        
        # Return sandbox instance using cached sandbox_id
        return await self._sandbox_service.daytona_repo.get_sandbox(sandbox_id)
    
    # =========================================================================
    # File System Tools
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
            
            logger.info(f"[file_read] Read {len(decoded_content)} chars from {path}")
            return tool_response(True, data={"content": decoded_content})
            
        except SandboxNotFoundError as e:
            logger.error(f"[file_read] Sandbox not found: {e}")
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error(f"[file_read] Error reading {path}: {e}")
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
            
            logger.info(f"[file_write] Wrote {len(encoded)} bytes to {path}")
            return tool_response(True, data={"bytes_written": len(encoded), "path": path})
            
        except SandboxNotFoundError as e:
            logger.error(f"[file_write] Sandbox not found: {e}")
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error(f"[file_write] Error writing {path}: {e}")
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
            
            logger.info(f"[file_delete] Deleted {path} (recursive={recursive})")
            return tool_response(True, data={"deleted": path})
            
        except SandboxNotFoundError as e:
            logger.error(f"[file_delete] Sandbox not found: {e}")
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error(f"[file_delete] Error deleting {path}: {e}")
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
            
            logger.info(f"[file_search_content] Found {len(results)} matches for '{pattern}' in {path}")
            return tool_response(True, data={"matches": results, "count": len(results)})
            
        except SandboxNotFoundError as e:
            logger.error(f"[file_search_content] Sandbox not found: {e}")
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error(f"[file_search_content] Error searching {path}: {e}")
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
            
            logger.info(f"[file_find] Found {len(files)} files matching '{pattern}' in {path}")
            return tool_response(True, data={"files": files, "count": len(files)})
            
        except SandboxNotFoundError as e:
            logger.error(f"[file_find] Sandbox not found: {e}")
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error(f"[file_find] Error finding files in {path}: {e}")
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
            logger.info(f"[file_replace_content] Replaced '{pattern}' in {success_count}/{len(files)} files")
            
            return tool_response(
                True,
                data={
                    "results": result_list,
                    "success_count": success_count,
                    "total_files": len(files),
                }
            )
            
        except SandboxNotFoundError as e:
            logger.error(f"[file_replace_content] Sandbox not found: {e}")
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error(f"[file_replace_content] Error replacing in files: {e}")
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
            
            logger.info(f"[directory_list] Listed {len(entries)} entries in {path or '/'}")
            return tool_response(True, data={"entries": entries, "count": len(entries)})
            
        except SandboxNotFoundError as e:
            logger.error(f"[directory_list] Sandbox not found: {e}")
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error(f"[directory_list] Error listing {path}: {e}")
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
            
            logger.info(f"[directory_create] Created directory {path} with mode {mode}")
            return tool_response(True, data={"created": path, "mode": mode})
            
        except SandboxNotFoundError as e:
            logger.error(f"[directory_create] Sandbox not found: {e}")
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error(f"[directory_create] Error creating {path}: {e}")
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
        Execute shell command in sandbox.
        
        Args:
            project_id: Project ID
            command: Shell command to execute
            cwd: Working directory (relative to workspace)
            env: Environment variables
            timeout: Timeout in seconds (0 = no timeout)
            
        Returns:
            Tool response with stdout, stderr, exit_code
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
            
            logger.info(f"[command_execute] Executed '{command}' with exit code {result['exit_code']}")
            return tool_response(
                success=result["exit_code"] == 0,
                data=result,
                error=None if result["exit_code"] == 0 else f"Command exited with code {result['exit_code']}",
            )
            
        except SandboxNotFoundError as e:
            logger.error(f"[command_execute] Sandbox not found: {e}")
            return tool_response(False, error=str(e))
        except Exception as e:
            logger.error(f"[command_execute] Error executing '{command}': {e}")
            return tool_response(False, error=f"Failed to execute command: {str(e)}")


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
