
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

class AgentImplementation(BaseModel):
    """Describes how an agent is implemented."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["builtin"]

    target: str | None = None

    settings: dict[str, Any] = Field(default_factory=dict)

class AgentDefinition(BaseModel):
    """Configuration and identity of a registered agent."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1)
    category: str = Field(min_length=1)
    description: str = Field(min_length=1)

    implementation: AgentImplementation

    instructions: str | None = None

    capabilities: list[str] = Field(default_factory=list)

    input_contract: str = "generic"
    output_contract: str = "generic"

    model_profile: str = "default"

    enabled: bool = True

class AgentArtifact(BaseModel):
    """A file or other artifact produced or changed by an agent."""

    model_config = ConfigDict(extra="forbid")

    path: str

    kind: Literal[
        "created",
        "modified",
        "deleted",
        "report",
        "other",
    ]

    media_type: str | None = None
    description: str | None = None

class AgentError(BaseModel):
    """A structured error returned by an agent."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    recoverable: bool = False

class AgentResult(BaseModel):
    """Common result envelope for every agent."""

    model_config = ConfigDict(extra="forbid")

    agent_id: str

    status: Literal[
        "succeeded",
        "failed",
        "cancelled",
        "needs_input",
    ]

    summary: str = ""

    # Different agents can return different output structures.
    output: dict[str, Any] = Field(default_factory=dict)

    artifacts: list[AgentArtifact] = Field(default_factory=list)

    errors: list[AgentError] = Field(default_factory=list)

    metadata: dict[str, Any] = Field(default_factory=dict)