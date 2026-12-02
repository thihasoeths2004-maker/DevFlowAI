
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from devflow.core.contracts import AgentResult

class AgentRequest(BaseModel):
    """Input provided to an agent."""

    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1)
    inputs: dict[str, Any] = Field(default_factory=dict)

class AgentContext(BaseModel):
    """Context and project information available to an agent."""

    model_config = ConfigDict(extra="forbid")

    workspace: Path
    run_id: str

    project_info: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

class Agent(Protocol):
    """Common execution interface for all DevFlow agents."""

    async def run(
        self,
        request: AgentRequest,
        context: AgentContext,
    ) -> AgentResult:
        """Execute the agent and return a structured result."""
        ...