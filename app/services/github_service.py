import time
import jwt
import httpx
import logging
from typing import Optional, Dict, Any
from datetime import datetime, timezone

from app.core.config import get_settings

logger = logging.getLogger(__name__)

class GitHubAuthError(Exception):
    """Raised when GitHub authentication fails."""
    pass

class GitHubService:
    """
    Service for GitHub App operations.
    
    Handles JWT signing for the App and exchanging it for 
    dynamic installation access tokens (IAT).
    """

    def __init__(self):
        self.settings = get_settings()
        # Set reasonable timeout to prevent hanging requests
        timeout = httpx.Timeout(30.0, connect=10.0, read=20.0, write=10.0)
        self._client = httpx.AsyncClient(
            base_url="https://api.github.com",
            timeout=timeout
        )

    def _generate_jwt(self) -> str:
        """
        Generate a JWT for the GitHub App.
        
        This JWT proves our platform's identity to GitHub.
        """
        if not self.settings.github_app_id or not self.settings.github_app_private_key:
            raise GitHubAuthError("GitHub App ID or Private Key not configured")

        now = int(time.time())
        payload = {
            "iat": now - 60,  # Issued 60s in the past to allow for clock drift
            "exp": now + (10 * 60),  # Valid for 10 minutes
            "iss": self.settings.github_app_id,
        }

        try:
            # Handle private key with escaped newlines
            private_key = self.settings.github_app_private_key.replace("\\n", "\n")
            return jwt.encode(payload, private_key, algorithm="RS256")
        except Exception as e:
            logger.error("Failed to sign GitHub JWT: %s", e)
            raise GitHubAuthError(f"JWT signing failed: {str(e)}")

    async def get_installation_token(self, installation_id: int) -> str:
        """
        Get a dynamic, short-lived access token for a specific user installation.
        
        This is the "Room Key" for a specific user's repositories.
        """
        jwt_token = self._generate_jwt()
        
        headers = {
            "Authorization": f"Bearer {jwt_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        try:
            response = await self._client.post(
                f"/app/installations/{installation_id}/access_tokens",
                headers=headers
            )
            
            if response.status_code != 201:
                logger.error("GitHub token request failed (%s): %s", response.status_code, response.text)
                raise GitHubAuthError(f"Failed to get installation token: {response.text}")

            data = response.json()
            
            # Validate that token is present in response
            if "token" not in data:
                logger.error(
                    "GitHub API response missing 'token' field. Response: %s",
                    data
                )
                raise GitHubAuthError(
                    f"GitHub API response missing 'token' field. "
                    f"Response body: {str(data)}"
                )
            
            return data["token"]
        except GitHubAuthError:
            # Re-raise GitHubAuthError without wrapping
            raise
        except Exception as e:
            logger.error("Error communicating with GitHub: %s", e, exc_info=True)
            raise GitHubAuthError(f"GitHub communication error: {str(e)}") from e

    async def close(self):
        """Close the underlying HTTP client."""
        await self._client.aclose()

    async def create_pr_from_agent_branch(
        self,
        token: str,
        owner: str,
        repo: str,
        head_branch: str,
        base_branch: str,
        title: str,
        body: str,
        labels: Optional[list[str]] = None,
    ) -> str:
        """
        Create a pull request from agent branch to base branch.

        Args:
            token: GitHub installation access token (not app JWT).
            owner: Repository owner username/org.
            repo: Repository name.
            head_branch: Source branch (agent branch, e.g., 'krum/agent/sandbox-123').
            base_branch: Target branch (e.g., 'main', 'develop').
            title: PR title.
            body: PR description body.
            labels: Optional list of labels to apply to the PR.

        Returns:
            PR URL (e.g., 'https://github.com/owner/repo/pull/123').

        Raises:
            GitHubPRCreationError: If PR creation fails.
            GitHubAuthError: If token is invalid or insufficient permissions.
        """
        from app.domain.projects.exceptions import (
            GitHubPRCreationError,
            GitHubAuthError as DomainGitHubAuthError,
        )

        headers = {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        payload = {
            "title": title,
            "body": body,
            "head": head_branch,
            "base": base_branch,
        }

        try:
            response = await self._client.post(
                f"/repos/{owner}/{repo}/pulls",
                headers=headers,
                json=payload,
            )

            if response.status_code == 401:
                logger.error("GitHub auth failed for PR creation (401): %s", response.text)
                raise DomainGitHubAuthError("Invalid GitHub token or insufficient permissions")

            if response.status_code == 403:
                logger.error("GitHub permission denied for PR creation (403): %s", response.text)
                raise DomainGitHubAuthError("Insufficient permissions to create PR")

            if response.status_code == 422:
                # Typically validation error (e.g., branch doesn't exist)
                logger.error("GitHub PR creation validation failed (422): %s", response.text)
                raise GitHubPRCreationError(f"PR creation validation failed: {response.text}")

            if response.status_code != 201:
                logger.error("GitHub PR creation failed (%s): %s", response.status_code, response.text)
                raise GitHubPRCreationError(f"PR creation failed: {response.text}")

            data = response.json()
            pr_url = data.get("html_url", "")
            if not pr_url:
                raise GitHubPRCreationError("GitHub API response missing 'html_url' field")

            # PR labels are applied through the Issues API after PR creation.
            pr_number = data.get("number")
            if labels and isinstance(pr_number, int):
                await self._add_labels_to_issue(
                    token=token,
                    owner=owner,
                    repo=repo,
                    issue_number=pr_number,
                    labels=labels,
                )
            elif labels:
                logger.warning(
                    "PR created but labels not applied because PR number is missing (owner=%s, repo=%s, head=%s)",
                    owner,
                    repo,
                    head_branch,
                )

            logger.info(
                "PR created successfully: %s (owner=%s, repo=%s, head=%s, base=%s)",
                pr_url, owner, repo, head_branch, base_branch
            )
            return pr_url

        except DomainGitHubAuthError:
            raise
        except GitHubPRCreationError:
            raise
        except Exception as e:
            logger.error("Error communicating with GitHub for PR creation: %s", e, exc_info=True)
            raise GitHubPRCreationError(f"GitHub communication error: {str(e)}") from e

    async def _add_labels_to_issue(
        self,
        token: str,
        owner: str,
        repo: str,
        issue_number: int,
        labels: list[str],
    ) -> None:
        """Apply labels to a PR via the GitHub Issues API endpoint."""
        if not labels:
            return

        headers = {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        try:
            response = await self._client.post(
                f"/repos/{owner}/{repo}/issues/{issue_number}/labels",
                headers=headers,
                json={"labels": labels},
            )
            if response.status_code not in (200, 201):
                logger.warning(
                    "Failed to apply labels to PR issue #%s (%s/%s): status=%s body=%s",
                    issue_number,
                    owner,
                    repo,
                    response.status_code,
                    response.text,
                )
        except Exception as e:
            logger.warning(
                "Error applying labels to PR issue #%s (%s/%s): %s",
                issue_number,
                owner,
                repo,
                e,
            )

    async def get_pr_by_branch(
        self,
        token: str,
        owner: str,
        repo: str,
        head_branch: str,
        base_branch: str,
    ) -> Optional[str]:
        """
        Check if a PR already exists for the given branch combination.

        Args:
            token: GitHub installation access token.
            owner: Repository owner.
            repo: Repository name.
            head_branch: Source branch to find PR for.
            base_branch: Target branch.

        Returns:
            PR URL if found, None otherwise.

        Raises:
            GitHubAuthError: If token is invalid.
        """
        from app.domain.projects.exceptions import GitHubAuthError as DomainGitHubAuthError

        headers = {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        try:
            # Query for open PRs with matching head branch
            params = {
                "head": f"{owner}:{head_branch}",
                "base": base_branch,
                "state": "open",
            }

            response = await self._client.get(
                f"/repos/{owner}/{repo}/pulls",
                headers=headers,
                params=params,
            )

            if response.status_code == 401:
                logger.error("GitHub auth failed looking up PR (401)")
                raise DomainGitHubAuthError("Invalid GitHub token")

            if response.status_code == 403:
                logger.error("GitHub permission denied looking up PR (403): %s", response.text)
                raise DomainGitHubAuthError("Insufficient GitHub permissions")

            if response.status_code != 200:
                logger.error("GitHub PR lookup failed (%s): %s", response.status_code, response.text)
                return None

            data = response.json()
            if isinstance(data, list) and len(data) > 0:
                # Return URL of the first matching PR
                return data[0].get("html_url")

            return None

        except DomainGitHubAuthError:
            raise
        except Exception as e:
            logger.error("Error looking up existing PR: %s", e, exc_info=True)
            return None

    async def get_or_create_pr(
        self,
        token: str,
        owner: str,
        repo: str,
        head_branch: str,
        base_branch: str,
        title: str,
        body: str,
        labels: Optional[list[str]] = None,
    ) -> tuple[str, bool]:
        """
        Get existing PR or create new one (idempotent).

        Args:
            token: GitHub installation access token.
            owner: Repository owner.
            repo: Repository name.
            head_branch: Source branch.
            base_branch: Target branch.
            title: PR title (used if creating).
            body: PR description (used if creating).
            labels: Labels to apply (used if creating).

        Returns:
            Tuple of (pr_url, was_created).
            - pr_url: The PR URL.
            - was_created: True if PR was newly created, False if returned existing PR.

        Raises:
            GitHubPRCreationError: If PR creation fails.
        """
        from app.domain.projects.exceptions import GitHubPRCreationError

        # Check if PR already exists
        existing_pr_url = await self.get_pr_by_branch(
            token, owner, repo, head_branch, base_branch
        )

        if existing_pr_url:
            logger.info("Existing PR found: %s (reusing)", existing_pr_url)
            return existing_pr_url, False

        # PR doesn't exist, create it. If another request races and creates it first,
        # fall back to lookup and return existing URL.
        try:
            new_pr_url = await self.create_pr_from_agent_branch(
                token, owner, repo, head_branch, base_branch, title, body, labels
            )
            return new_pr_url, True
        except GitHubPRCreationError as e:
            error_text = str(e).lower()
            if "already exists" in error_text or "a pull request already exists" in error_text:
                raced_pr_url = await self.get_pr_by_branch(
                    token, owner, repo, head_branch, base_branch
                )
                if raced_pr_url:
                    logger.info(
                        "Detected PR creation race, returning existing PR: %s",
                        raced_pr_url,
                    )
                    return raced_pr_url, False
            raise
