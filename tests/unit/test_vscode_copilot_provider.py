import asyncio
import json

import httpx
import pytest

from devflow.models.contracts import ModelProfile, ModelRequest
from devflow.models.copilot import CopilotModelError
from devflow.models.vscode_copilot import VSCodeCopilotProvider

ENDPOINT = "http://127.0.0.1:12345/generate"
TOKEN = "a" * 64


def install_transport(monkeypatch, handler):
    real_client = httpx.AsyncClient

    def client(**kwargs):
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return real_client(**kwargs, transport=httpx.MockTransport(handler))

    monkeypatch.setattr("devflow.models.vscode_copilot.httpx.AsyncClient", client)


def generate():
    return asyncio.run(
        VSCodeCopilotProvider(ENDPOINT, TOKEN).generate(
            ModelRequest(
                prompt="Analyze login",
                system_message="Analyst rules",
                response_schema={"type": "object"},
            ),
            ModelProfile(id="default", name="VS Code", provider_id="copilot-vscode"),
        )
    )


def test_sends_complete_agent_request_and_preserves_actual_model(monkeypatch):
    def handle(request):
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        body = json.loads(request.content)
        assert "Analyst rules" in body["prompt"]
        assert "Analyze login" in body["prompt"]
        assert "REQUIRED RESPONSE JSON SCHEMA" in body["prompt"]
        return httpx.Response(
            200, json={"content": '{"summary":"Analyze login"}', "model": "real-api-id"}
        )

    install_transport(monkeypatch, handle)
    response = generate()
    assert response.model == "real-api-id"
    assert response.provider_id == "copilot-vscode"
    assert json.loads(response.content)["summary"] == "Analyze login"


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://example.invalid/generate",
        "http://localhost:12345/generate",
        "http://127.0.0.1:12345/generate?redirect=yes",
        "http://user:password@127.0.0.1:12345/generate",
    ],
)
def test_rejects_nonlocal_or_modified_endpoints(endpoint):
    with pytest.raises(CopilotModelError, match="address"):
        VSCodeCopilotProvider(endpoint, TOKEN)


def test_rejects_missing_token():
    with pytest.raises(CopilotModelError, match="token"):
        VSCodeCopilotProvider(ENDPOINT, "")


@pytest.mark.parametrize(
    "response, message",
    [
        (
            httpx.Response(302, headers={"location": "https://example.invalid"}),
            "HTTP 302",
        ),
        (httpx.Response(403, text="secret host error"), "HTTP 403"),
        (httpx.Response(200, text="not JSON"), "unreadable"),
        (httpx.Response(200, json={"content": "", "model": "id"}), "incomplete"),
        (httpx.Response(200, json={"content": "analysis"}), "incomplete"),
    ],
)
def test_rejects_failed_or_incomplete_replies(monkeypatch, response, message):
    install_transport(monkeypatch, lambda request: response)
    with pytest.raises(CopilotModelError, match=message) as error:
        generate()
    assert "secret host error" not in str(error.value)


def test_reports_stopped_extension_without_exposing_connection_details(monkeypatch):
    def handle(request):
        raise httpx.ConnectError("sensitive proxy detail", request=request)

    install_transport(monkeypatch, handle)
    with pytest.raises(CopilotModelError, match="restart devflow-workflows") as error:
        generate()
    assert "sensitive proxy detail" not in str(error.value)
