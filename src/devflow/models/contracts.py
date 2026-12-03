import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ModelRequest(BaseModel):
    """A request sent to an AI model provider."""

    model_config = ConfigDict(extra="forbid")

    system_message: str | None = None
    prompt: str = Field(min_length=1)

    # Optional schema when an agent needs structured JSON output.
    response_schema: dict[str, Any] | None = None

    metadata: dict[str, Any] = Field(default_factory=dict)

    def render_prompt(self) -> str:
        """Keep agent instructions and JSON requirements consistent across providers."""
        parts = []
        if self.system_message:
            parts.append("DEVFLOW AGENT INSTRUCTIONS:\n" + self.system_message)
        parts.append(self.prompt)
        if self.response_schema:
            parts.append(
                "REQUIRED RESPONSE JSON SCHEMA:\n"
                + json.dumps(self.response_schema, ensure_ascii=True)
                + "\nReturn one JSON value matching this schema, without Markdown or commentary."
            )
        return "\n\n".join(parts)


class ModelResponse(BaseModel):
    """A normalized response returned by a model provider."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str
    content: str

    model: str | None = None
    finish_reason: str | None = None

    usage: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ModelProfile(BaseModel):
    """Configuration for a particular model provider setup."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str

    provider_id: str
    model: str | None = None

    enabled: bool = True

    settings: dict[str, Any] = Field(default_factory=dict)
