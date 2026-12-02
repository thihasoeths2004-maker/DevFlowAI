
import asyncio
import io

import pytest

from devflow.models.bridge_client import (
    BridgeClient,
    BridgeProtocolError,
    BridgeRequestError,
)
from devflow.models.bridge_protocol import (
    BridgeRequest,
    BridgeResponse,
    ModelGeneratePayload,
)
from devflow.models.contracts import (
    ModelProfile,
    ModelRequest,
    ModelResponse,
)

def create_request() -> BridgeRequest:
    return BridgeRequest(
        id="request-001",
        type="model.generate",
        payload=ModelGeneratePayload(
            request=ModelRequest(
                prompt="Explain Python."
            ),
            profile=ModelProfile(
                id="default-copilot",
                name="Default Copilot",
                provider_id="vscode-copilot",
            ),
        ),
    )

def test_bridge_client_returns_model_response():
    expected = ModelResponse(
        provider_id="vscode-copilot",
        content="Python is a programming language.",
        model="Auto",
    )

    response = BridgeResponse(
        id="request-001",
        success=True,
        data=expected,
    )

    input_stream = io.StringIO(
        response.model_dump_json() + "\n"
    )
    output_stream = io.StringIO()

    client = BridgeClient(
        input_stream=input_stream,
        output_stream=output_stream,
    )

    result = asyncio.run(client.send(create_request()))

    assert result.content == expected.content
    assert result.provider_id == "vscode-copilot"

    written = output_stream.getvalue()

    assert '"type":"model.generate"' in written
    assert written.endswith("\n")

def test_bridge_client_rejects_mismatched_response_id():
    response = BridgeResponse(
        id="wrong-request",
        success=True,
        data=ModelResponse(
            provider_id="vscode-copilot",
            content="Hello",
        ),
    )

    client = BridgeClient(
        input_stream=io.StringIO(
            response.model_dump_json() + "\n"
        ),
        output_stream=io.StringIO(),
    )

    with pytest.raises(BridgeProtocolError):
        asyncio.run(client.send(create_request()))

def test_bridge_client_handles_extension_error():
    response = BridgeResponse(
        id="request-001",
        success=False,
        error={
            "code": "MODEL_REQUEST_FAILED",
            "message": "Copilot request failed.",
        },
    )

    client = BridgeClient(
        input_stream=io.StringIO(
            response.model_dump_json() + "\n"
        ),
        output_stream=io.StringIO(),
    )

    with pytest.raises(BridgeRequestError):
        asyncio.run(client.send(create_request()))

def test_bridge_client_handles_closed_connection():
    client = BridgeClient(
        input_stream=io.StringIO(""),
        output_stream=io.StringIO(),
    )

    with pytest.raises(BridgeProtocolError):
        asyncio.run(client.send(create_request()))


def test_bridge_client_supports_multiple_sequential_requests():
    responses = [
        BridgeResponse(
            id="request-001",
            success=True,
            data=ModelResponse(
                provider_id="vscode-copilot",
                content="First response",
            ),
        ),
        BridgeResponse(
            id="request-002",
            success=True,
            data=ModelResponse(
                provider_id="vscode-copilot",
                content="Second response",
            ),
        ),
    ]

    input_stream = io.StringIO(
        "\n".join(
            response.model_dump_json()
            for response in responses
        ) + "\n"
    )

    output_stream = io.StringIO()

    client = BridgeClient(
        input_stream=input_stream,
        output_stream=output_stream,
    )

    first_request = create_request()

    second_request = BridgeRequest(
        id="request-002",
        type="model.generate",
        payload=first_request.payload,
    )

    async def run_requests():
        first = await client.send(first_request)
        second = await client.send(second_request)
        return first, second

    first, second = asyncio.run(run_requests())

    assert first.content == "First response"
    assert second.content == "Second response"

    written_lines = output_stream.getvalue().splitlines()

    assert len(written_lines) == 2