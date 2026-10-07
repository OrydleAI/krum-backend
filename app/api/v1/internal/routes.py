"""
Internal API routes (service-to-service only).

Protected by X-Service-Key header validation.
Used by LangGraph and other internal services to notify FastAPI of events.
"""

import logging
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DBSessionDep, verify_service_key
from app.core.config import get_settings
from app.domain.projects.exceptions import (
    GitHubPRCreationError,
    GitHubAuthError,
    SandboxNotFoundError,
)
from app.repositories.sandbox_repository import SandboxRepository
from app.repositories.project_repository import ProjectRepository
from app.schemas.sandbox import CompletionCallbackRequest, CompletionCallbackResponse
from app.services.github_service import GitHubService
from app.workers.sandbox_cleanup_worker import queue_sandbox_destruction

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal", tags=["internal"], dependencies=[Depends(verify_service_key)])


@router.post(
    "/completion-callback",
    response_model=CompletionCallbackResponse,
    status_code=status.HTTP_200_OK,
    summary="Agent Completion Callback",
    description="""
    Internal endpoint for LangGraph to notify FastAPI that an agent run has completed.
    
    **Security:** Requires valid X-Service-Key header (service-to-service auth).
    
    **Flow:**
    1. LangGraph signals completion with sandbox_id and exit_code
    2. FastAPI creates PR from agent branch to base branch
    3. FastAPI updates sandbox status to 'completed' or 'failed'
    4. FastAPI queues async sandbox destruction
    5. Returns PR URL or error
    
    **Idempotency:** Safe to call multiple times for the same sandbox_id.
    If already completed, returns the existing completion state without error.
    """,
)
async def completion_callback(
    payload: CompletionCallbackRequest,
    db: DBSessionDep,
) -> CompletionCallbackResponse:
    """
    Handle agent execution completion.
    
    Args:
        payload: Completion notification with sandbox_id, exit_code, agent_output
        db: Database session
        
    Returns:
        CompletionCallbackResponse with pr_url and completion_status
        
    Raises:
        HTTPException: 400 if validation fails, 404 if sandbox not found.
        GitHubAuthError/GitHubPRCreationError are handled internally and return
        HTTP 200 with completion_status="success_no_pr" and an explanatory message.
    """
    sandbox_repo = SandboxRepository(db)
    project_repo = ProjectRepository(db)
    github_service: Optional[GitHubService] = None
    settings = None

    try:
        github_service = GitHubService()
        settings = get_settings()

        # 1. Validate sandbox exists
        sandbox = await sandbox_repo.get_by_sandbox_id(payload.sandbox_id)
        if not sandbox:
            logger.warning(
                "Completion callback for non-existent sandbox: %s",
                payload.sandbox_id,
            )
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Sandbox {payload.sandbox_id} not found",
            )

        # 2. Determine completion status
        completion_status = "success" if payload.exit_code == 0 else "failure"
        pr_url: Optional[str] = None
        response_message = (
            "Agent run completed successfully"
            if payload.exit_code == 0
            else "Agent run failed"
        )

        # 3. Create PR if agent succeeded (exit_code == 0)
        if payload.exit_code == 0:
            try:
                # Get project to resolve repo details
                project = await project_repo.get_by_id(sandbox.project_id)
                if not project:
                    logger.error(
                        "Completion callback: project not found for sandbox %s",
                        payload.sandbox_id,
                    )
                    raise HTTPException(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        detail="Project not found for sandbox",
                    )

                # TODO: Fetch installation token and repo metadata for project owner
                # This requires GitHub repository linking in ProjectModel (future phase)
                # For now, skip PR creation if repo metadata is unavailable
                installation_token = None  # Placeholder
                owner = None  # TODO: Get from project.github_owner (when added)
                repo_name = None  # TODO: Get from project.github_repo_name (when added)

                if installation_token and owner and repo_name:
                    # Use agent-reported branch (agent autonomously decided this)
                    # No fallback: if agent didn't report, it's an error in the agent layer
                    agent_branch = payload.agent_branch
                    base_branch = settings.github_completion_pr_base_branch

                    pr_title = f"Agent completion: {project.name} (sandbox {payload.sandbox_id[:8]})"
                    pr_body = (
                        f"# Agent Generated PR\n\n"
                        f"- **Sandbox ID**: {payload.sandbox_id}\n"
                        f"- **Project**: {project.name}\n"
                        f"- **Agent Branch**: {agent_branch}\n"
                        f"- **Target**: {base_branch}\n\n"
                    )
                    if payload.agent_output:
                        pr_body += f"## Agent Output\n\n{payload.agent_output}\n"

                    # Create or retrieve existing PR
                    pr_url, was_created = await github_service.get_or_create_pr(
                        token=installation_token,
                        owner=owner,
                        repo=repo_name,
                        head_branch=agent_branch,
                        base_branch=base_branch,
                        title=pr_title,
                        body=pr_body,
                        labels=settings.github_completion_pr_labels,
                    )

                    logger.info(
                        "PR %s for sandbox %s: %s",
                        "created" if was_created else "retrieved",
                        payload.sandbox_id,
                        pr_url,
                    )
                else:
                    # Repo metadata not available—skip PR creation
                    logger.warning(
                        "Skipping PR creation: repo metadata not configured for project %s (sandbox %s)",
                        sandbox.project_id,
                        payload.sandbox_id,
                    )
                    completion_status = "success_no_pr_metadata"
            except GitHubAuthError as e:
                logger.error(
                    "GitHub auth error creating PR for sandbox %s: %s",
                    payload.sandbox_id,
                    e,
                )
                # Don't fail the callback on GitHub auth errors—mark as success anyway
                # The upstream system can retry PR creation later
                completion_status = "success_no_pr"
                response_message = (
                    f"Agent run completed but PR was not created due to GitHub auth error: {e}"
                )
            except GitHubPRCreationError as e:
                logger.error(
                    "GitHub PR creation error for sandbox %s: %s",
                    payload.sandbox_id,
                    e,
                )
                # Similar to auth error: don't fail the callback
                completion_status = "success_no_pr"
                response_message = (
                    f"Agent run completed but PR creation failed: {e}"
                )
            except Exception as e:
                logger.error(
                    "Unexpected error creating PR for sandbox %s: %s",
                    payload.sandbox_id,
                    e,
                    exc_info=True,
                )
                # Don't fail the entire callback on PR creation errors
                completion_status = "success_no_pr"
                response_message = (
                    "Agent run completed but PR creation failed due to an unexpected error"
                )

        # 4. Update sandbox completion status atomically
        try:
            was_already_complete, updated_sandbox = await sandbox_repo.mark_as_complete(
                sandbox_id=payload.sandbox_id,
                completion_status=completion_status,
                pr_url=pr_url,
            )

            if not updated_sandbox:
                await db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Sandbox {payload.sandbox_id} not found",
                )

            await db.commit()

            if was_already_complete:
                existing_status = updated_sandbox.completion_status or completion_status
                logger.info(
                    "Completion callback received for already-completed sandbox: %s (status=%s, pr_url=%s)",
                    payload.sandbox_id,
                    existing_status,
                    updated_sandbox.pr_url,
                )
                return CompletionCallbackResponse(
                    completion_status=existing_status,
                    pr_url=updated_sandbox.pr_url,
                    message=f"Sandbox already completed with status '{existing_status}'",
                )

            logger.info(
                "Sandbox marked complete: %s (status=%s, pr_url=%s)",
                payload.sandbox_id,
                completion_status,
                pr_url,
            )
        except HTTPException:
            raise
        except Exception as e:
            logger.error(
                "Failed to mark sandbox complete: %s (error: %s)",
                payload.sandbox_id,
                e,
                exc_info=True,
            )
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to update sandbox completion status: {str(e)}",
            )

        # 5. Queue async cleanup
        try:
            await queue_sandbox_destruction(
                sandbox_id=payload.sandbox_id,
                queue_name=settings.sandbox_cleanup_queue_name,
            )
            logger.info(
                "Queued sandbox destruction for: %s",
                payload.sandbox_id,
            )
        except Exception as e:
            logger.error(
                "Failed to queue sandbox cleanup: %s (error: %s)",
                payload.sandbox_id,
                e,
                exc_info=True,
            )
            # Log but don't fail—sandbox can be cleaned up later

        # 6. Return success response
        return CompletionCallbackResponse(
            completion_status=completion_status,
            pr_url=pr_url,
            message=response_message,
        )

    finally:
        if github_service is not None:
            await github_service.close()
