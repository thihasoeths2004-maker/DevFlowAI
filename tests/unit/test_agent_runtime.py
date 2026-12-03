import asyncio
import json
from pathlib import Path

import pytest

from devflow.agents.builtin import register_builtin_agents
from devflow.agents.registry import AgentRegistry
from devflow.agents.runtime import AgentRuntime
from devflow.core.agent import AgentContext, AgentRequest
from devflow.core.contracts import (
    AgentDefinition,
    AgentImplementation,
    AgentResult,
)
from devflow.models.contracts import (
    ModelProfile,
    ModelRequest,
    ModelResponse,
)
from devflow.models.registry import ModelRegistry
from devflow.projects.context_service import collect_project_context


class FakeProvider:
    """Fake model provider for testing."""

    provider_id = "fake-provider"

    async def generate(
        self,
        request: ModelRequest,
        profile: ModelProfile,
    ) -> ModelResponse:
        return ModelResponse(
            provider_id=self.provider_id,
            content=f"Fake response: {request.prompt}",
            model=profile.model,
        )

    async def close(self) -> None:
        pass


class FakeAgent:
    """Fake agent used to test runtime execution."""

    def __init__(
        self,
        model_provider: FakeProvider,
        model_profile: ModelProfile,
    ):
        self.model_provider = model_provider
        self.model_profile = model_profile

    async def run(
        self,
        request: AgentRequest,
        context: AgentContext,
    ) -> AgentResult:

        response = await self.model_provider.generate(
            ModelRequest(prompt=request.prompt),
            self.model_profile,
        )

        return AgentResult(
            agent_id="test-agent",
            status="succeeded",
            summary="Fake agent execution completed.",
            output={
                "response": response.content,
                "workspace": str(context.workspace),
            },
        )


def create_runtime(
    enabled: bool = True,
    implemented: bool = True,
) -> AgentRuntime:
    """Create a runtime configured with fake dependencies."""

    agent_registry = AgentRegistry()
    model_registry = ModelRegistry()

    # Register the fake model provider.
    model_registry.register_provider(
        "fake-provider",
        lambda profile: FakeProvider(),
    )

    # Register the model profile.
    model_registry.register_profile(
        ModelProfile(
            id="test-profile",
            name="Test Profile",
            provider_id="fake-provider",
            model="test-model",
        )
    )

    # Define the test agent.
    definition = AgentDefinition(
        id="test-agent",
        name="Test Agent",
        category="testing",
        description="A test agent.",
        implementation=AgentImplementation(
            type="builtin",
            target="tests.unit.test_agent_runtime:FakeAgent",
        ),
        model_profile="test-profile",
        enabled=enabled,
    )

    agent_registry.register(definition)

    # Register the agent implementation when requested.
    if implemented:
        agent_registry.register_implementation(
            "test-agent",
            lambda model_provider, model_profile: FakeAgent(
                model_provider,
                model_profile,
            ),
        )

    return AgentRuntime(
        agent_registry=agent_registry,
        model_registry=model_registry,
    )


def test_runtime_executes_registered_agent():
    async def run_test():
        runtime = create_runtime()

        return await runtime.execute(
            agent_id="test-agent",
            request=AgentRequest(prompt="Analyze this requirement."),
            context=AgentContext(
                workspace=Path.cwd(),
                run_id="test-run-001",
            ),
        )

    result = asyncio.run(run_test())

    assert result.status == "succeeded", result.model_dump()
    assert result.agent_id == "test-agent"

    assert result.output["response"] == ("Fake response: Analyze this requirement.")

    assert result.output["workspace"] == str(Path.cwd())

    assert result.metadata["run_id"] == "test-run-001"
    assert result.metadata["model_provider"] == "fake-provider"


def test_runtime_rejects_disabled_agent():
    async def run_test():
        runtime = create_runtime(enabled=False)

        return await runtime.execute(
            agent_id="test-agent",
            request=AgentRequest(prompt="Test"),
            context=AgentContext(
                workspace=Path.cwd(),
                run_id="test-run-002",
            ),
        )

    result = asyncio.run(run_test())

    assert result.status == "failed"
    assert result.errors[0].code == "AGENT_DISABLED"


def test_runtime_handles_missing_agent_implementation():
    async def run_test():
        runtime = create_runtime(implemented=False)

        return await runtime.execute(
            agent_id="test-agent",
            request=AgentRequest(prompt="Test"),
            context=AgentContext(
                workspace=Path.cwd(),
                run_id="test-run-003",
            ),
        )

    result = asyncio.run(run_test())

    assert result.status == "failed"
    assert result.errors[0].code == "NOTIMPLEMENTEDERROR"


def test_runtime_rejects_unknown_agent():
    async def run_test():
        runtime = create_runtime()

        return await runtime.execute(
            agent_id="unknown-agent",
            request=AgentRequest(prompt="Test"),
            context=AgentContext(
                workspace=Path.cwd(),
                run_id="test-run-004",
            ),
        )

    with pytest.raises(KeyError):
        asyncio.run(run_test())


@pytest.mark.parametrize(
    ("model_reply", "expected_status"),
    [
        (
            json.dumps({"summary": "Add email verification to the login flow."}),
            "succeeded",
        ),
        ("This is not a JSON analysis.", "failed"),
    ],
)
def test_runtime_runs_builtin_requirement_analyst_with_project_evidence(
    tmp_path, model_reply, expected_status
):
    class RequirementProvider(FakeProvider):
        def __init__(self):
            self.last_request = None
            self.closed = False

        async def generate(self, request, profile):
            self.last_request = request
            return ModelResponse(provider_id=self.provider_id, content=model_reply)

        async def close(self):
            self.closed = True

    (tmp_path / "login.py").write_text(
        'def login():\n    password = "fixture-secret"\n', encoding="utf-8"
    )
    project_info = collect_project_context(tmp_path, "login email verification")
    agents = AgentRegistry()
    register_builtin_agents(agents)
    provider = RequirementProvider()
    models = ModelRegistry()
    models.register_provider(provider.provider_id, lambda profile: provider)
    models.register_profile(
        ModelProfile(id="default", name="Test model", provider_id=provider.provider_id)
    )
    runtime = AgentRuntime(agents, models)
    result = asyncio.run(
        runtime.execute(
            "requirement-analyst",
            AgentRequest(prompt="Add email verification to login."),
            AgentContext(
                workspace=tmp_path, run_id="requirement-run", project_info=project_info
            ),
        )
    )

    assert result.status == expected_status
    assert result.agent_id == "requirement-analyst"
    assert provider.closed
    assert provider.last_request is not None
    assert "Add email verification to login." in provider.last_request.prompt
    assert "login.py" in provider.last_request.prompt
    assert "fixture-secret" not in provider.last_request.prompt
    if expected_status == "succeeded":
        assert result.output["summary"] == "Add email verification to the login flow."
        assert result.metadata["output_contract"] == "requirement_analysis_v1"
    else:
        assert result.errors[0].code == "VALUEERROR"
