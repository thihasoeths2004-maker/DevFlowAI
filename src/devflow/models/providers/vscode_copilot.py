
from uuid import uuid4

from devflow.models.base import ModelProvider
from devflow.models.bridge_client import BridgeClient
from devflow.models.bridge_protocol import (
    BridgeRequest,
    ModelGeneratePayload,
)
from devflow.models.contracts import (
    ModelProfile,
    ModelRequest,
    ModelResponse,
)

class VSCodeCopilotProvider:
    """Uses GitHub Copilot through the VS Code extension bridge."""

    provider_id = "vscode-copilot"

    def __init__(self, bridge: BridgeClient | None = None) -> None:
        self._bridge = bridge or BridgeClient()

    async def generate(
        self,
        request: ModelRequest,
        profile: ModelProfile,
    ) -> ModelResponse:
        """Generate a response using VS Code's Copilot integration."""

        bridge_request = BridgeRequest(
            id=str(uuid4()),
            type="model.generate",
            payload=ModelGeneratePayload(
                request=request,
                profile=profile,
            ),
        )

        return await self._bridge.send(bridge_request)

    async def close(self) -> None:
        """No persistent resources need to be released."""
        return None