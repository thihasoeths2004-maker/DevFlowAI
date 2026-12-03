
import asyncio
from pathlib import Path

import pytest

from devflow.agents.builtin.requirement_analyst import (
    RequirementAnalystAgent,
)
from devflow.core.agent import AgentContext, AgentRequest
from devflow.models.contracts import (
    ModelProfile,
    ModelRequest,
    ModelResponse,
)

VALID_ANALYSIS = """
{
    "summary": "Add user authentication to the application.",
    "objectives": [
        "Allow users to sign in securely."
    ],
    "functional_requirements": [
        "Users can sign in with valid credentials.",
        "Users can sign out."
    ],
    "non_functional_requirements": [
        "Passwords must be stored securely."
    ],
    "affected_components": [
        "Authentication module",
        "User interface"
    ],
    "implementation_steps": [
        "Design the authentication flow.",
        "Implement authentication services.",
        "Add authentication screens."
    ],
    "risks": [
        "Improper credential handling could expose user accounts."
    ],
    "assumptions": [
        "The application already has a user database."
    ],
    "open_questions": [
        "Will the application support external identity providers?"
    ]
}
"""

class FakeProvider:
    """Fake provider that returns a predefined analysis."""

    provider_id = "fake-provider"

    def __init__(self, response_content: str):
        self.response_content = response_content
        self.last_request: ModelRequest | None = None

    async def generate(
        self,
        request: ModelRequest,
        profile: ModelProfile,
    ) -> ModelResponse:
        self.last_request = request

        return ModelResponse(
            provider_id=self.provider_id,
            content=self.response_content,
            model="fake-model",
        )

    async def close(self) -> None:
        pass

def create_agent(response_content: str):
    provider = FakeProvider(response_content)

    profile = ModelProfile(
        id="test-profile",
        name="Test Profile",
        provider_id="fake-provider",
    )

    agent = RequirementAnalystAgent(
        model_provider=provider,
        model_profile=profile,
    )

    return agent, provider

def create_context() -> AgentContext:
    return AgentContext(
        workspace=Path.cwd(),
        run_id="requirement-test-001",
        project_info={
            "language": "Python",
            "framework": "FastAPI",
        },
    )

def test_requirement_analyst_returns_structured_analysis():
    async def run_test():
        agent, _ = create_agent(VALID_ANALYSIS)

        return await agent.run(
            AgentRequest(
                prompt="Add user authentication to the application."
            ),
            create_context(),
        )

    result = asyncio.run(run_test())

    assert result.agent_id == "requirement-analyst"
    assert result.status == "succeeded"

    assert result.output["summary"] == (
        "Add user authentication to the application."
    )

    assert len(result.output["objectives"]) == 1
    assert len(result.output["functional_requirements"]) == 2

    assert result.output["affected_components"] == [
        "Authentication module",
        "User interface",
    ]

    assert result.metadata["model_provider"] == "fake-provider"
    assert result.metadata["output_contract"] == (
        "requirement_analysis_v1"
    )

def test_requirement_analyst_includes_project_context():
    async def run_test():
        agent, provider = create_agent(VALID_ANALYSIS)

        await agent.run(
            AgentRequest(
                prompt="Analyze the authentication requirement."
            ),
            create_context(),
        )

        return provider.last_request

    model_request = asyncio.run(run_test())

    assert model_request is not None

    assert "Python" in model_request.prompt
    assert "FastAPI" in model_request.prompt
    assert "authentication requirement" in model_request.prompt
    assert model_request.response_schema["type"] == "object"
    assert "summary" in model_request.response_schema["required"]

def test_requirement_analyst_rejects_invalid_json():
    async def run_test():
        agent, _ = create_agent(
            "This is not a valid JSON response."
        )

        return await agent.run(
            AgentRequest(prompt="Analyze this requirement."),
            create_context(),
        )

    with pytest.raises(ValueError):
        asyncio.run(run_test())

def test_requirement_analyst_rejects_missing_required_summary():
    async def run_test():
        agent, _ = create_agent(
            """
            {
                "objectives": [],
                "functional_requirements": []
            }
            """
        )

        return await agent.run(
            AgentRequest(prompt="Analyze this requirement."),
            create_context(),
        )

    with pytest.raises(ValueError):
        asyncio.run(run_test())


def test_requirement_analyst_receives_inspected_source_files():
    async def run_test():
        agent, provider = create_agent(VALID_ANALYSIS)

        context = AgentContext(
            workspace=Path.cwd(),
            run_id="source-inspection-test",
            project_info={
                "languages": ["Python"],
                "source_inspection": {
                    "files_inspected": 1,
                    "inspected_files": [
                        {
                            "path": "src/auth.py",
                            "content": (
                                "class AuthService:\n"
                                "    def login(self, username, password):\n"
                                "        pass\n"
                            ),
                        }
                    ],
                },
            },
        )

        await agent.run(
            AgentRequest(
                prompt="Analyze the authentication implementation."
            ),
            context,
        )

        return provider.last_request

    model_request = asyncio.run(run_test())

    assert model_request is not None
    assert "src/auth.py" in model_request.prompt
    assert "class AuthService" in model_request.prompt
    assert "login" in model_request.prompt


def test_invalid_response_reports_bounded_diagnostics_without_becoming_success():
    import json

    reply = "Email verification needs an expiring token. password=private-value " + "x" * 300
    agent, _ = create_agent(reply)
    with pytest.raises(ValueError, match="no valid JSON object") as error:
        asyncio.run(agent.run(AgentRequest(prompt="Analyze verification"), create_context()))
    diagnostics = json.loads(str(error.value).split("Response diagnostics: ", 1)[1])
    assert diagnostics["model"] == "fake-model"
    assert diagnostics["response_characters"] == len(reply)
    assert diagnostics["response_preview"].startswith("Email verification")
    assert len(diagnostics["response_preview"]) <= 200
    assert "private-value" not in str(error.value)


def test_response_preview_filters_secrets_before_truncating():
    text = 'api_key="hidden-key" Bearer hidden-bearer https://user:password@example.com/'
    text += " -----BEGIN PRIVATE KEY-----\nhidden-private-key\n-----END PRIVATE KEY-----"
    preview = RequirementAnalystAgent._response_preview(text)
    assert "hidden-key" not in preview
    assert "hidden-bearer" not in preview
    assert "hidden-private-key" not in preview
    assert "example.com" not in preview
    assert len(preview) <= 200
