"""Let Python agents request a model reply through their existing MCP session."""

from anyio import fail_after
from mcp.server.session import ServerSession
from mcp.shared.exceptions import McpError
from mcp.types import (
    ClientCapabilities,
    SamplingCapability,
    SamplingMessage,
    TextContent,
)

from devflow.models.contracts import ModelProfile, ModelRequest, ModelResponse


class CopilotModelError(RuntimeError):
    """Raised when the connected host cannot provide a usable model reply."""


class CopilotModelProvider:
    """Adapt MCP model requests to DevFlow's ModelProvider interface.

    The connected host controls model selection and approval. This provider
    borrows the tool request's session; closing it must not close that session.
    """

    provider_id = "copilot-mcp"

    def __init__(self, session: ServerSession, request_id: str | int) -> None:
        if not session.check_client_capability(
            ClientCapabilities(sampling=SamplingCapability())
        ):
            raise CopilotModelError(
                "This MCP client does not support model requests (sampling). "
                "Use a compatible Copilot session and approve model access for the DevFlow server."
            )
        self._session = session
        self._request_id = request_id

    async def generate(
        self, request: ModelRequest, profile: ModelProfile
    ) -> ModelResponse:
        if profile.provider_id != self.provider_id:
            raise ValueError(
                "The model profile does not match the Copilot MCP provider."
            )
        try:
            with fail_after(120):
                response = await self._session.create_message(
                    messages=[
                        SamplingMessage(
                            role="user",
                            content=TextContent(type="text", text=request.prompt),
                        )
                    ],
                    system_prompt=request.system_message,
                    include_context="none",
                    max_tokens=4_096,
                    related_request_id=self._request_id,
                )
        except McpError as exc:
            raise CopilotModelError(
                "The Copilot model request failed or was declined. "
                "Check model access for the DevFlow MCP server."
            ) from exc
        except TimeoutError as exc:
            raise CopilotModelError(
                "The Copilot model request took more than 120 seconds."
            ) from exc

        if response.role != "assistant" or not isinstance(
            response.content, TextContent
        ):
            raise CopilotModelError("Copilot did not return a text analysis.")
        if not response.content.text.strip():
            raise CopilotModelError("Copilot returned an empty analysis.")
        if response.stopReason == "maxTokens":
            raise CopilotModelError(
                "Copilot reached its response limit before completing the analysis."
            )
        return ModelResponse(
            provider_id=self.provider_id,
            content=response.content.text,
            model=response.model,
            finish_reason=response.stopReason,
        )

    async def close(self) -> None:
        """The MCP server owns the session; there are no adapter resources to close."""
