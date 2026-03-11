"""
Pydantic schemas for LangGraph integration.

Handles validation and serialization of requests/responses
between FastAPI and LangGraph server.
"""

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LangGraphRunInput(BaseModel):
    """
    Input payload sent to LangGraph programmer agent execution.
    
    This represents the task context and sandbox reference that
    the agent receives when it starts executing inside the sandbox.
    """
    
    sandbox_id: str = Field(
        ..., 
        description="Daytona sandbox ID where the agent will execute",
        min_length=1,
    )
    instruction: str = Field(
        ..., 
        description="Task instruction for the programmer agent to execute",
        min_length=1,
    )
    agent_branch: str = Field(
        ..., 
        description="Git branch name for the agent to create and push to (format: krum/agent/<sandbox_id>)",
    )

    @field_validator("agent_branch")
    @classmethod
    def validate_agent_branch(cls, v: str) -> str:
        """Ensure agent_branch follows the required format: krum/agent/<sandbox_id>."""
        if not v.startswith("krum/agent/"):
            raise ValueError(
                f"agent_branch must start with 'krum/agent/', got: {v}"
            )
        if len(v) <= len("krum/agent/"):
            raise ValueError(
                "agent_branch must include a sandbox ID after 'krum/agent/' prefix"
            )
        return v


class LangGraphRunRequest(BaseModel):
    """
    Request sent to POST /threads/{thread_id}/runs on LangGraph server.
    
    This wraps the input payload and specifies which agent to execute.
    """
    
    assistant_id: str = Field(
        default="programmer",
        description="LangGraph assistant ID to execute (always 'programmer' for git execution)",
    )
    input: LangGraphRunInput = Field(
        ...,
        description="Input context for the agent",
    )


class LangGraphRunResponse(BaseModel):
    """
    Response from LangGraph run creation endpoint.
    
    Structure may vary based on actual LangGraph API.
    This is a minimal schema; extend as needed when actual response is confirmed.
    """

    model_config = ConfigDict(extra="allow")
    
    run_id: str | None = Field(
        default=None,
        description="Unique run ID assigned by LangGraph",
    )
    status: str | None = Field(
        default=None,
        description="Run status (queued, running, completed, failed, etc.)",
    )
