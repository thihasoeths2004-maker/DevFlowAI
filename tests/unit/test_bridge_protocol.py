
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

def test_bridge_request_serialization():
    message = BridgeRequest(
        id="request-001",
        type="model.generate",
        payload=ModelGeneratePayload(
            request=ModelRequest(
                prompt="Analyze this requirement."
            ),
            profile=ModelProfile(
                id="default-copilot",
                name="Default Copilot",
                provider_id="vscode-copilot",
            ),
        ),
    )

    restored = BridgeRequest.model_validate_json(
        message.model_dump_json()
    )

    assert restored.id == "request-001"
    assert restored.payload.request.prompt == (
        "Analyze this requirement."
    )
    assert restored.payload.profile.provider_id == (
        "vscode-copilot"
    )

def test_bridge_success_response():
    response = BridgeResponse(
        id="request-001",
        success=True,
        data=ModelResponse(
            provider_id="vscode-copilot",
            content="Requirement analysis completed.",
            model="Auto",
        ),
    )

    restored = BridgeResponse.model_validate_json(
        response.model_dump_json()
    )

    assert restored.success is True
    assert restored.data is not None
    assert restored.data.content == (
        "Requirement analysis completed."
    )

def test_bridge_error_response():
    response = BridgeResponse(
        id="request-002",
        success=False,
        error={
            "code": "MODEL_REQUEST_FAILED",
            "message": "Copilot request failed.",
        },
    )

    restored = BridgeResponse.model_validate_json(
        response.model_dump_json()
    )

    assert restored.success is False
    assert restored.error is not None
    assert restored.error.code == "MODEL_REQUEST_FAILED"