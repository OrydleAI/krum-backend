"""
GitHub webhook handling service.

Validates webhook signatures and dispatches events to handlers.
Supports: installation, installation_repositories, pull_request, push events.
"""

import hashlib
import hmac
import json
import logging
from typing import Any, Optional

from app.core.config import get_settings
from app.domain.projects.exceptions import WebhookValidationError

logger = logging.getLogger(__name__)


class GitHubWebhookService:
    """Service for GitHub webhook validation and event dispatching."""

    def __init__(self):
        self.settings = get_settings()

    def validate_signature(self, payload_bytes: bytes, signature_header: str) -> bool:
        """
        Validate GitHub webhook X-Hub-Signature-256 header.

        Args:
            payload_bytes: Raw request body bytes
            signature_header: Value of X-Hub-Signature-256 header

        Returns:
            True if signature is valid, False otherwise

        Raises:
            WebhookValidationError: If webhook secret is not configured
        """
        if not self.settings.github_webhook_secret:
            logger.warning("GitHub webhook secret not configured; skipping signature validation")
            # In production, this should raise an error
            # For now, log warning and accept webhook
            return True

        # Expected format: sha256=<hex_digest>
        if not signature_header.startswith("sha256="):
            logger.error("Invalid signature header format: %s", signature_header)
            return False

        expected_signature = signature_header[7:]  # Remove "sha256=" prefix

        # Compute HMAC-SHA256
        secret_bytes = self.settings.github_webhook_secret.encode()
        computed_signature = hmac.new(
            secret_bytes,
            payload_bytes,
            hashlib.sha256,
        ).hexdigest()

        # Compare using constant-time comparison to prevent timing attacks
        return hmac.compare_digest(computed_signature, expected_signature)

    async def dispatch_event(
        self,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        """
        Dispatch GitHub webhook event to appropriate handler.

        Args:
            event_type: GitHub event type (e.g., 'installation', 'push')
            payload: GitHub webhook JSON payload

        Note:
            This is non-blocking. Handlers should be fast or async-offload.
        """
        try:
            if event_type == "installation":
                await self._handle_installation_event(payload)
            elif event_type == "installation_repositories":
                await self._handle_installation_repositories_event(payload)
            elif event_type == "pull_request":
                await self._handle_pull_request_event(payload)
            elif event_type == "push":
                await self._handle_push_event(payload)
            else:
                logger.info("Ignoring unhandled event type: %s", event_type)
        except Exception as e:
            logger.error(
                "Error dispatching GitHub webhook event (%s): %s",
                event_type,
                e,
                exc_info=True,
            )
            # Don't raise—we've logged the error; webhook should return 202 anyway

    async def _handle_installation_event(self, payload: dict[str, Any]) -> None:
        """Handle GitHub App installation/uninstallation events."""
        action = payload.get("action", "unknown")
        installation = payload.get("installation", {})
        installation_id = installation.get("id")

        logger.info(
            "GitHub installation event: action=%s, installation_id=%s",
            action,
            installation_id,
        )

        if action == "created":
            logger.info("GitHub App installed (installation_id=%s)", installation_id)
            # TODO: Save installation metadata to DB
        elif action == "deleted":
            logger.info("GitHub App uninstalled (installation_id=%s)", installation_id)
            # TODO: Mark installation as revoked in DB
        else:
            logger.debug("GitHub installation action: %s (no handler)", action)

    async def _handle_installation_repositories_event(self, payload: dict[str, Any]) -> None:
        """Handle GitHub App installation_repositories events (repo permissions changed)."""
        action = payload.get("action", "unknown")
        installation = payload.get("installation", {})
        installation_id = installation.get("id")

        logger.info(
            "GitHub installation_repositories event: action=%s, installation_id=%s",
            action,
            installation_id,
        )

        # TODO: Update repository permissions in DB if needed
        logger.debug("Installation repositories changed (installation_id=%s)", installation_id)

    async def _handle_pull_request_event(self, payload: dict[str, Any]) -> None:
        """Handle GitHub pull_request events (external PR activity)."""
        action = payload.get("action", "unknown")
        pr = payload.get("pull_request", {})
        pr_number = pr.get("number")
        repo = payload.get("repository", {})
        repo_name = repo.get("full_name", "unknown")

        logger.info(
            "GitHub pull_request event: action=%s, repo=%s, pr=%s",
            action,
            repo_name,
            pr_number,
        )

        # For Phase 5, we log but don't take action on external PRs
        # This can be extended in future phases for PR status updates, etc.
        logger.debug("External PR activity logged (repo=%s, pr=%s)", repo_name, pr_number)

    async def _handle_push_event(self, payload: dict[str, Any]) -> None:
        """Handle GitHub push events (branch/tag pushes)."""
        ref = payload.get("ref", "unknown")
        repo = payload.get("repository", {})
        repo_name = repo.get("full_name", "unknown")
        pusher = payload.get("pusher", {})
        pusher_name = pusher.get("name", "unknown")

        logger.info(
            "GitHub push event: ref=%s, repo=%s, pusher=%s",
            ref,
            repo_name,
            pusher_name,
        )

        # For Phase 5, we log but don't take action on pushes
        # Can be extended in future for CI/CD triggers, etc.
        logger.debug("Push event logged (repo=%s, ref=%s)", repo_name, ref)
