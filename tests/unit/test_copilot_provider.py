import asyncio
from types import SimpleNamespace

import pytest
from mcp.shared.exceptions import McpError
from mcp.types import CreateMessageResult, ErrorData, TextContent

from devflow.models.contracts import ModelProfile, ModelRequest
from devflow.models.copilot import CopilotModelError, CopilotModelProvider


class Session:
    def __init__(self, reply=None, error=None, supported=True):
        self.reply = reply
        self.error = error
        self.supported = supported
        self.calls = []
        self.closed = False

    def check_client_capability(self, capability):
        assert capability.sampling is not None
        return self.supported

    async def create_message(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.reply

    async def close(self):
        self.closed = True


def profile():
    return ModelProfile(id="default", name="Copilot", provider_id="copilot-mcp")


def test_provider_uses_existing_session_and_preserves_host_model_identity():
    session = Session(
        CreateMessageResult(
            role="assistant",
            model="host-chosen-model",
            stopReason="endTurn",
            content=TextContent(type="text", text='{"summary":"Analyze login"}'),
        )
    )
    provider = CopilotModelProvider(session, "tool-request-7")
    result = asyncio.run(
        provider.generate(
            ModelRequest(prompt="Analyze login", system_message="Return JSON."),
            profile(),
        )
    )
    sent = session.calls[0]
    assert sent["messages"][0].content.text == "Analyze login"
    assert sent["system_prompt"] == "Return JSON."
    assert sent["include_context"] == "none"
    assert sent["related_request_id"] == "tool-request-7"
    assert sent["max_tokens"] == 4096
    assert result.model == "host-chosen-model"
    assert result.provider_id == "copilot-mcp"
    asyncio.run(provider.close())
    assert not session.closed


def test_provider_rejects_a_client_without_sampling():
    with pytest.raises(CopilotModelError, match="does not support"):
        CopilotModelProvider(Session(supported=False), "request")


@pytest.mark.parametrize(
    "reply, message",
    [
        (
            SimpleNamespace(
                role="assistant",
                content=TextContent(type="text", text=" "),
                stopReason="endTurn",
            ),
            "empty",
        ),
        (
            SimpleNamespace(
                role="user", content=TextContent(type="text", text="reply")
            ),
            "text analysis",
        ),
        (
            SimpleNamespace(
                role="assistant",
                content=TextContent(type="text", text="partial"),
                stopReason="maxTokens",
            ),
            "response limit",
        ),
    ],
)
def test_provider_rejects_unusable_replies(reply, message):
    provider = CopilotModelProvider(Session(reply), "request")
    with pytest.raises(CopilotModelError, match=message):
        asyncio.run(provider.generate(ModelRequest(prompt="Analyze login"), profile()))


@pytest.mark.parametrize(
    "error, message",
    [
        (
            McpError(ErrorData(code=-32603, message="Declined")),
            "failed or was declined",
        ),
        (TimeoutError(), "120 seconds"),
    ],
)
def test_provider_reports_host_failure_or_timeout(error, message):
    provider = CopilotModelProvider(Session(error=error), "request")
    with pytest.raises(CopilotModelError, match=message):
        asyncio.run(provider.generate(ModelRequest(prompt="Analyze login"), profile()))


def test_provider_preserves_cancellation():
    provider = CopilotModelProvider(Session(error=asyncio.CancelledError()), "request")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(provider.generate(ModelRequest(prompt="Analyze login"), profile()))
