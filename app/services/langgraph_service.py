"""
LangGraph service for orchestrating agent execution via LangGraph API.

Handles all communication with LangGraph server including:
- Retry logic with exponential backoff (1s, 5s, 25s)
- Timeout handling with asyncio.wait_for
- Circuit breaker pattern for resilience
- Request tracing with X-Request-ID header
- Structured logging for observability
"""

import asyncio
import logging
import threading
import time
from typing import Optional

import httpx

from app.core.config import Settings, get_settings
from app.core.logging import request_id_ctx
from app.domain.projects.exceptions import (
    LangGraphError,
    LangGraphUnavailableError,
    LangGraphValidationError,
    LangGraphTimeoutError,
)
from app.schemas.langgraph import (
    LangGraphRunInput,
    LangGraphRunRequest,
    LangGraphRunResponse,
)


# Circuit breaker shared state (module-level singleton)
class CircuitBreakerState:
    """Thread-safe circuit breaker state shared across all LangGraphService instances."""
    
    def __init__(self):
        self._lock = threading.Lock()
        self._consecutive_failures = 0
        self._is_circuit_open = False
        self._last_failure_time = None
        self._open_timeout_seconds = 30  # Stay open for 30s before trying half-open
    
    def reset(self) -> None:
        """Reset circuit breaker to initial state (for testing)."""
        with self._lock:
            self._consecutive_failures = 0
            self._is_circuit_open = False
            self._last_failure_time = None
    
    def check_and_fail(self, threshold: int) -> bool:
        """Check if circuit is open and increment failure count. Returns True if open."""
        with self._lock:
            # Check if we should try to recover (half-open state)
            if self._is_circuit_open and self._last_failure_time:
                time_since_failure = time.time() - self._last_failure_time
                if time_since_failure > self._open_timeout_seconds:
                    # Try to recover (half-open)
                    self._is_circuit_open = False
                    self._consecutive_failures = 0
                    return False
                else:
                    # Still open
                    return True
            
            # Not open, increment failure counter
            self._consecutive_failures += 1
            self._last_failure_time = time.time()
            
            if self._consecutive_failures >= threshold:
                self._is_circuit_open = True
            
            return False  # Not immediately open, let the caller process it
    
    def success(self) -> None:
        """Reset circuit breaker on success."""
        with self._lock:
            self._consecutive_failures = 0
            self._is_circuit_open = False
            self._last_failure_time = None
    
    def is_open(self) -> bool:
        """Check if circuit is currently open."""
        with self._lock:
            if self._is_circuit_open and self._last_failure_time:
                time_since_failure = time.time() - self._last_failure_time
                if time_since_failure > self._open_timeout_seconds:
                    # Expired timeout, transition to half-open
                    return False
            return self._is_circuit_open
    
    def get_state(self) -> tuple:
        """Get current state for logging."""
        with self._lock:
            return (self._consecutive_failures, self._is_circuit_open)


# Global circuit breaker instance
_circuit_breaker = CircuitBreakerState()


class LangGraphService:
    """
    Service for triggering and managing LangGraph agent execution runs.
    
    Owns all LangGraph API communication, retry logic, timeout handling.
    Circuit breaker state is shared across all instances via module-level singleton.
    
    Ensures resilience against transient failures while fast-failing on validation errors.
    
    Circuit breaker pattern (shared across all instances):
    - Tracks consecutive failures to LangGraph
    - Fails fast (raises LangGraphUnavailableError immediately) if threshold exceeded
    - Resets counter on successful response
    - After 30s timeout, enters half-open state to allow probe request
    
    Retry strategy:
    - Exponential backoff: 1s, 5s, 25s (3 retries, 4 attempts total)
    - Retries on: 5xx, timeout, connection errors
    - Does NOT retry on: 4xx (validation error), 401/403 (auth), 422 (malformed)
    """
    
    # Backoff delays in seconds for retry attempts (exponential)
    _BACKOFF_DELAYS = [1, 5, 25]  # seconds
    
    def __init__(self, settings: Optional[Settings] = None, logger: Optional[logging.Logger] = None):
        """
        Initialize LangGraphService.
        
        Args:
            settings: Settings instance (defaults to get_settings())
            logger: Logger instance (defaults to module logger)
        """
        self.settings = settings or get_settings()
        self.logger = logger or logging.getLogger(__name__)
        # Circuit breaker state is shared as module-level singleton
    
    async def trigger_programmer_run(
        self,
        project_id: str,
        sandbox_id: str,
        instruction: str,
        thread_id: str,
        user_id: str,
    ) -> LangGraphRunResponse:
        """
        Trigger a programmer agent run in LangGraph.
        
        Hands off execution to the agent after sandbox provisioning and token injection.
        The backend provides only the execution context; the agent autonomously decides:
        - Which branch to work on
        - How to structure its work  
        - Which tasks to execute and in what order
        
        ARCHITECTURAL CHANGE: This method no longer enforces branch naming or workflow
        decisions. Those decisions now belong entirely to the agent layer.
        
        Args:
            project_id: Project ID (for logging context)
            sandbox_id: Daytona sandbox ID where agent will execute
            instruction: Task instruction for the agent (WHAT to do)
            thread_id: LangGraph thread ID for this conversation
            user_id: User who requested the execution (for logging/auditing)
        
        Returns:
            LangGraphRunResponse with run_id and status
        
        Raises:
            LangGraphUnavailableError: Server unreachable or circuit open
            LangGraphValidationError: Request validation failed (4xx)
            LangGraphTimeoutError: Request timed out
            LangGraphError: Other API error
        """
        request_id = request_id_ctx.get("")
        context = {
            "request_id": request_id,
            "project_id": project_id,
            "sandbox_id": sandbox_id,
            "thread_id": thread_id,
        }
        # Note: user_id omitted from logs to prevent PII leakage (email address)
        
        # Check circuit breaker before attempting
        if _circuit_breaker.is_open():
            failures, _ = _circuit_breaker.get_state()
            self.logger.warning(
                "LangGraph circuit breaker is open (failures: %d); failing fast",
                failures,
                extra=context,
            )
            raise LangGraphUnavailableError(
                "Agent service temporarily unavailable (circuit breaker open). "
                "Please retry in 30 seconds."
            )
        
        # Build and validate request payload
        try:
            run_input = LangGraphRunInput(
                sandbox_id=sandbox_id,
                instruction=instruction,
                # NOTE: agent_branch is NOT provided here.
                # The agent autonomously decides its branch strategy based on:
                # - Workspace analysis
                # - Task requirements  
                # - Conflict avoidance
                # This preserves the User → Agent → System design pattern
                # where the backend provides infrastructure, not control.
            )
            request_payload = LangGraphRunRequest(input=run_input)
        except ValueError as e:
            self.logger.error(
                f"LangGraph request validation failed: {e}",
                extra=context,
            )
            raise LangGraphValidationError(f"Invalid agent request: {e}") from e
        
        # Retry loop with exponential backoff
        last_exception: Exception | None = None
        for attempt in range(1, len(self._BACKOFF_DELAYS) + 2):  # +2 for initial + 3 retries
            try:
                self.logger.debug(
                    f"Triggering LangGraph run (attempt {attempt}/4)",
                    extra=context,
                )
                
                response = await self._make_run_request(
                    thread_id=thread_id,
                    request_payload=request_payload,
                    request_id=request_id,
                )
                
                # Success: reset circuit breaker and return
                _circuit_breaker.success()
                self.logger.info(
                    f"LangGraph run triggered successfully; run_id={response.run_id}",
                    extra=context,
                )
                return response
            
            except LangGraphValidationError:
                # 4xx validation error: do not retry, fail immediately
                raise
            
            except (LangGraphTimeoutError, LangGraphUnavailableError, LangGraphError) as e:
                last_exception = e
                # Transient failure: check if we should retry
                if attempt < len(self._BACKOFF_DELAYS) + 1:
                    backoff_delay = self._BACKOFF_DELAYS[attempt - 1]
                    self.logger.warning(
                        f"LangGraph call failed (attempt {attempt}/4): {e}. "
                        f"Retrying in {backoff_delay}s",
                        extra=context,
                    )
                    await asyncio.sleep(backoff_delay)
                else:
                    # All retries exhausted: update circuit breaker and raise
                    was_already_open = _circuit_breaker.check_and_fail(
                        self.settings.langgraph_circuit_breaker_threshold
                    )
                    failures, is_open = _circuit_breaker.get_state()
                    
                    if is_open and not was_already_open:
                        self.logger.error(
                            f"LangGraph circuit breaker tripped after {failures} consecutive failures",
                            extra=context,
                        )
                    
                    self.logger.error(
                        f"LangGraph call failed after {attempt} attempts: {e}",
                        extra=context,
                    )
                    raise
        
        # This should never be reached (loop always returns or raises)
        if last_exception:
            raise last_exception
        raise LangGraphError("Unexpected state: retry loop completed without result")
    
    async def _make_run_request(
        self,
        thread_id: str,
        request_payload: LangGraphRunRequest,
        request_id: str,
    ) -> LangGraphRunResponse:
        """
        Make the actual HTTP request to LangGraph /runs endpoint.
        
        Args:
            thread_id: LangGraph thread ID
            request_payload: Validated request payload
            request_id: Request ID for tracing
        
        Returns:
            Parsed LangGraphRunResponse
        
        Raises:
            LangGraphTimeoutError: Request timed out
            LangGraphValidationError: 4xx response
            LangGraphUnavailableError: 5xx response or connection error
            LangGraphError: Other error
        """
        if not self.settings.langgraph_base_url:
            raise LangGraphValidationError(
                "LANGGRAPH_BASE_URL not configured; cannot trigger agent"
            )
        
        url = (
            f"{self.settings.langgraph_base_url.rstrip('/')}"
            f"/threads/{thread_id}/runs"
        )
        headers = {
            "Content-Type": "application/json",
            "X-Request-ID": request_id,
        }
        
        # Use httpx for async HTTP calls with timeout
        timeout = httpx.Timeout(
            self.settings.langgraph_request_timeout_seconds
        )
        
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    url,
                    json=request_payload.model_dump(),
                    headers=headers,
                )
                
                # Handle responses by status code
                if response.status_code == 200:
                    # Success
                    return LangGraphRunResponse.model_validate(response.json())
                
                elif 400 <= response.status_code < 500:
                    # Client error: validation failed, do not retry
                    detail = f"LangGraph returned {response.status_code}: {response.text}"
                    raise LangGraphValidationError(detail)
                
                elif response.status_code >= 500:
                    # Server error: retryable
                    detail = f"LangGraph returned {response.status_code}: {response.text}"
                    raise LangGraphUnavailableError(detail)
                
                else:
                    # Unexpected status
                    detail = f"Unexpected status {response.status_code}: {response.text}"
                    raise LangGraphError(detail)
        
        except httpx.TimeoutException as e:
            # Request timed out
            raise LangGraphTimeoutError(
                f"LangGraph request timed out after {self.settings.langgraph_request_timeout_seconds}s"
            ) from e
        
        except httpx.ConnectError as e:
            # Connection failed
            raise LangGraphUnavailableError(
                f"Could not connect to LangGraph: {e}"
            ) from e
        
        except httpx.RequestError as e:
            # Other request errors (DNS, TLS, etc.)
            raise LangGraphError(f"LangGraph request error: {e}") from e


def get_langgraph_service(
    settings: Optional[Settings] = None,
) -> LangGraphService:
    """
    Factory function to get LangGraphService instance.
    
    Can be used as a dependency in FastAPI routes:
    
        @router.post("/sandboxes")
        async def create_sandbox(
            service: LangGraphService = Depends(get_langgraph_service)
        ) -> SandboxResponse:
            ...
    """
    return LangGraphService(settings=settings)
