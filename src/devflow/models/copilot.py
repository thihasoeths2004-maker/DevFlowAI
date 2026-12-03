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
        # MCP clients may modify or omit systemPrompt. Keep the agent's request
        # self-contained in the message body as well.
        message = request.render_prompt()
        try:
            with fail_after(120):
                response = await self._session.create_message(
                    messages=[
                        SamplingMessage(
                            role="user",
                            content=TextContent(type="text", text=message),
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

        if response.stopReason in {"cancelled", "canceled"}:
            raise CopilotModelError(
                "The Copilot host reported that the model request was cancelled; "
                "no analysis was returned. This does not establish who cancelled it. "
                "Check the Copilot host logs for model-availability errors and review sampling approval. "
                "Explicitly retry only when intended."
            )

        blocks = (
            response.content
            if isinstance(response.content, list)
            else [response.content]
        )
        # Report shape only. Never include the model's reply or project evidence.
        role = response.role if response.role in {"assistant", "user"} else "unknown"
        block_types = sorted(
            {
                block.type
                if getattr(block, "type", None)
                in {"text", "image", "audio", "tool_use", "tool_result"}
                else "unknown"
                for block in blocks
            }
        )
        shape = f"role={role}, content types={','.join(block_types) or 'none'}"
        # MCP's result Role permits both values. The host owns the returned
        # message; the selected agent validates its analysis content afterward.
        if response.role not in {"assistant", "user"}:
            raise CopilotModelError(
                f"Copilot returned {shape}; expected an MCP user or assistant role."
            )
        if response.stopReason == "maxTokens":
            raise CopilotModelError(
                "Copilot reached its response limit before completing the analysis."
            )
        if response.stopReason == "toolUse":
            raise CopilotModelError(
                "Copilot requested tool execution instead of a completed analysis. "
                "DevFlow does not execute model-requested tools through this connection."
            )
        if not blocks:
            raise CopilotModelError("Copilot returned an empty analysis.")
        if any(not isinstance(block, TextContent) for block in blocks):
            raise CopilotModelError(
                f"Copilot did not return a text analysis ({shape}); expected text-only content."
            )
        content = "".join(block.text for block in blocks)
        if not content.strip():
            raise CopilotModelError("Copilot returned an empty analysis.")
        return ModelResponse(
            provider_id=self.provider_id,
            content=content,
            model=response.model,
            finish_reason=response.stopReason,
            metadata={"mcp_role": response.role},
        )

    async def close(self) -> None:
        """The MCP server owns the session; there are no adapter resources to close."""
