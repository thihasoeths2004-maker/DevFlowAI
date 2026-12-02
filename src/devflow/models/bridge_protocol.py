
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from devflow.models.contracts import (
    ModelProfile,
    ModelRequest,
    ModelResponse,
)

class ModelGeneratePayload(BaseModel):
    """Payload for an AI model generation request."""

    model_config = ConfigDict(extra="forbid")

    request: ModelRequest
    profile: ModelProfile

class BridgeRequest(BaseModel):
    """Message sent from Python to the VS Code extension."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    type: Literal["model.generate"]

    payload: ModelGeneratePayload

class BridgeError(BaseModel):
    """Structured error returned by the extension."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str

class BridgeResponse(BaseModel):
    """Response sent from VS Code back to Python."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    success: bool

    data: ModelResponse | None = None
    error: BridgeError | None = None