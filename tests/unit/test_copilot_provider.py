import asyncio
from types import SimpleNamespace

import pytest
from mcp.shared.exceptions import McpError
from mcp.types import (
    CreateMessageResult,
    CreateMessageResultWithTools,
    ErrorData,
    ImageContent,
    TextContent,
)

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


@pytest.mark.parametrize("role", ["assistant", "user"])
def test_provider_uses_existing_session_and_preserves_host_model_identity(role):
    session = Session(
        CreateMessageResult(
            role=role,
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
    assert (
        "DEVFLOW AGENT INSTRUCTIONS:\nReturn JSON." in sent["messages"][0].content.text
    )
    assert "Analyze login" in sent["messages"][0].content.text
    assert sent["system_prompt"] == "Return JSON."
    assert sent["include_context"] == "none"
    assert sent["related_request_id"] == "tool-request-7"
    assert sent["max_tokens"] == 4096
    assert result.model == "host-chosen-model"
    assert result.provider_id == "copilot-mcp"
    assert result.metadata["mcp_role"] == role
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
                role="system",
                content=TextContent(type="text", text="reply"),
                stopReason=None,
            ),
            "expected an MCP user or assistant role",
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


def test_provider_joins_text_blocks_without_changing_json():
    session = Session(
        CreateMessageResultWithTools(
            role="assistant",
            model="host-model",
            stopReason="endTurn",
            content=[
                TextContent(type="text", text='{"summary":'),
                TextContent(type="text", text='"Analyze login"}'),
            ],
        )
    )
    result = asyncio.run(
        CopilotModelProvider(session, "request").generate(
            ModelRequest(prompt="Analyze login"),
            profile(),
        )
    )
    assert result.content == '{"summary":"Analyze login"}'
    assert result.model == "host-model"


@pytest.mark.parametrize("content", [[], [TextContent(type="text", text=" ")]])
def test_provider_rejects_empty_text_block_lists(content):
    session = Session(
        CreateMessageResultWithTools(
            role="assistant",
            model="host-model",
            stopReason="endTurn",
            content=content,
        )
    )
    with pytest.raises(CopilotModelError, match="empty"):
        asyncio.run(
            CopilotModelProvider(session, "request").generate(
                ModelRequest(prompt="Analyze login"),
                profile(),
            )
        )


def test_provider_rejects_mixed_content_without_exposing_reply():
    session = Session(
        CreateMessageResultWithTools(
            role="assistant",
            model="host-model",
            stopReason="endTurn",
            content=[
                TextContent(type="text", text="private-project-evidence"),
                ImageContent(type="image", data="AA==", mimeType="image/png"),
            ],
        )
    )
    with pytest.raises(CopilotModelError) as error:
        asyncio.run(
            CopilotModelProvider(session, "request").generate(
                ModelRequest(prompt="Analyze login"),
                profile(),
            )
        )
    assert "content types=image,text" in str(error.value)
    assert "private-project-evidence" not in str(error.value)


def test_provider_rejects_tool_request_instead_of_using_partial_analysis():
    session = Session(
        CreateMessageResultWithTools(
            role="assistant",
            model="host-model",
            stopReason="toolUse",
            content=[TextContent(type="text", text='{"summary":"partial"}')],
        )
    )
    with pytest.raises(CopilotModelError, match="tool execution"):
        asyncio.run(
            CopilotModelProvider(session, "request").generate(
                ModelRequest(prompt="Analyze login"),
                profile(),
            )
        )


def test_provider_sends_instructions_and_schema_in_the_message_body():
    schema = {"type": "object", "required": ["summary"]}
    session = Session(
        CreateMessageResult(
            role="user",
            model="host-model",
            stopReason="endTurn",
            content=TextContent(type="text", text='{"summary":"Analysis"}'),
        )
    )
    result = asyncio.run(
        CopilotModelProvider(session, "request").generate(
            ModelRequest(
                prompt="Analyze email verification",
                system_message="Return JSON only.",
                response_schema=schema,
            ),
            profile(),
        )
    )
    body = session.calls[0]["messages"][0].content.text
    assert "Return JSON only." in body
    assert "Analyze email verification" in body
    assert '"required": ["summary"]' in body
    assert "without Markdown or commentary" in body
    assert result.content == '{"summary":"Analysis"}'


@pytest.mark.parametrize("reason", ["cancelled", "canceled"])
@pytest.mark.parametrize(
    "text",
    [
        "The user cancelled the request.",
        '{"summary":"Do not accept a cancelled result"}',
    ],
)
def test_provider_stops_on_host_cancellation_before_parsing(reason, text):
    session = Session(
        CreateMessageResult(
            role="user",
            model="",
            stopReason=reason,
            content=TextContent(type="text", text=text),
        )
    )
    with pytest.raises(CopilotModelError, match="host reported.*cancelled"):
        asyncio.run(
            CopilotModelProvider(session, "request").generate(
                ModelRequest(prompt="Analyze email verification"),
                profile(),
            )
        )
    assert len(session.calls) == 1
