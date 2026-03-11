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
