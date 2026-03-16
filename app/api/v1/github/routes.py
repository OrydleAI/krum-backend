"""
GitHub webhook routes.

Receives GitHub App webhook events, validates signatures, and dispatches
to appropriate event handlers.
"""

import asyncio
import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Body, Header, HTTPException, status

from app.domain.projects.exceptions import WebhookValidationError
from app.services.github_webhook_service import GitHubWebhookService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/github", tags=["github"])


async def _dispatch_webhook_event(
    webhook_service: GitHubWebhookService,
    event_type: str,
    payload: dict[str, Any],
) -> None:
    """Wrapper for webhook event dispatch to keep task creation explicit."""
    await webhook_service.dispatch_event(event_type, payload)


def _log_dispatch_task_exception(
    task: asyncio.Task[None],
    event_type: str,
    delivery_id: str,
) -> None:
    """Log unhandled exceptions raised by webhook dispatch tasks."""
    if task.cancelled():
        return
    exc = task.exception()
    if exc:
        logger.error(
            "Unhandled exception in webhook dispatch task (event=%s, delivery=%s): %s",
            event_type,
            delivery_id,
            exc,
            exc_info=(type(exc), exc, exc.__traceback__),
        )


@router.post(
    "/webhook",
    status_code=status.HTTP_202_ACCEPTED,
    summary="GitHub Webhook Receiver",
    description="""
    Public endpoint to receive and process GitHub App webhook events.
    
    **Security:** Validates X-Hub-Signature-256 header using configured webhook secret.
    
    **Supported Events:**
    - installation: GitHub App installed/uninstalled
    - installation_repositories: Installation's repo permissions changed
    - pull_request: External PR activity
    - push: Commits pushed to repo
    
    **Response:** 202 Accepted (all events processed asynchronously, no error if handler fails)
    """,
)
async def github_webhook(
    x_hub_signature_256: Annotated[str, Header(alias="X-Hub-Signature-256")],
    x_github_event: Annotated[str, Header(alias="X-GitHub-Event")],
    x_github_delivery: Annotated[str, Header(alias="X-GitHub-Delivery")],
    body: bytes = Body(...),
) -> dict[str, str]:
    """
    Process GitHub webhook event.
    
    Args:
        x_hub_signature_256: HMAC-SHA256 signature header
        x_github_event: GitHub event type (e.g., 'installation', 'push')
        x_github_delivery: GitHub delivery UUID
        body: Raw request body (bytes)
        
    Returns:
        Dict with delivery UUID for logging
        
    Raises:
        HTTPException: 401 if signature validation fails
    """
    webhook_service = GitHubWebhookService()

    # 1. Validate signature
    try:
        if not webhook_service.validate_signature(body, x_hub_signature_256):
            logger.warning(
                "Invalid GitHub webhook signature (event=%s, delivery=%s)",
                x_github_event,
                x_github_delivery,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid webhook signature",
            )
    except HTTPException:
        raise
    except WebhookValidationError as e:
        logger.error("Webhook configuration error: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Webhook validation misconfigured",
        )
    except ValueError as e:
        logger.error("Signature validation error: %s", e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid signature header",
        )

    # 2. Parse payload
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as e:
        logger.warning("Invalid JSON in webhook payload: %s", e)
        # Don't fail—GitHub retries on 4xx, so accept and log
        return {"message": "Webhook accepted (malformed JSON logged)"}

    # 3. Dispatch event asynchronously (non-blocking)
    logger.info(
        "Processing GitHub webhook: event=%s, delivery=%s",
        x_github_event,
        x_github_delivery,
    )

    # Fire-and-forget task with explicit exception logging.
    dispatch_task = asyncio.create_task(
        _dispatch_webhook_event(webhook_service, x_github_event, payload)
    )
    dispatch_task.add_done_callback(
        lambda task: _log_dispatch_task_exception(task, x_github_event, x_github_delivery)
    )

    # 4. Return 202 Accepted immediately
    return {
        "message": "Webhook accepted",
        "event": x_github_event,
        "delivery": x_github_delivery,
    }
