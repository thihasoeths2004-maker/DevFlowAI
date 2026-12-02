
from devflow.agents.registry import AgentRegistry
from devflow.core.agent import AgentContext, AgentRequest
from devflow.core.contracts import AgentError, AgentResult
from devflow.models.contracts import ModelProfile
from devflow.models.registry import ModelRegistry

class AgentRuntime:
    """Coordinates agent creation, model injection, and execution."""

    def __init__(
        self,
        agent_registry: AgentRegistry,
        model_registry: ModelRegistry,
    ) -> None:
        self._agent_registry = agent_registry
        self._model_registry = model_registry

    async def execute(
        self,
        agent_id: str,
        request: AgentRequest,
        context: AgentContext,
    ) -> AgentResult:
        """Execute a registered agent using its configured model."""

        # Find the requested agent.
        definition = self._agent_registry.get_definition(agent_id)

        if not definition.enabled:
            return self._failed_result(
                agent_id,
                "Agent is disabled.",
                "AGENT_DISABLED",
            )

        provider = None

        try:
            # Retrieve the model configuration.
            profile: ModelProfile = self._model_registry.get_profile(
                definition.model_profile
            )

            # Create the configured provider.
            provider = self._model_registry.create_provider(
                definition.model_profile
            )

            # Create the agent and inject both dependencies.
            agent = self._agent_registry.create(
                agent_id,
                model_provider=provider,
                model_profile=profile,
            )

            # Execute the agent.
            result = await agent.run(request, context)

            # Verify the returned agent identity.
            if result.agent_id != agent_id:
                raise ValueError(
                    f"Agent returned ID '{result.agent_id}', "
                    f"but '{agent_id}' was expected."
                )

            # Attach execution metadata.
            result.metadata.setdefault(
                "run_id",
                context.run_id,
            )

            result.metadata.setdefault(
                "model_provider",
                provider.provider_id,
            )

            return result

        except Exception as exc:
            return self._failed_result(
                agent_id,
                str(exc),
                type(exc).__name__.upper(),
            )

        finally:
            if provider is not None:
                await provider.close()

    @staticmethod
    def _failed_result(
        agent_id: str,
        message: str,
        error_code: str,
    ) -> AgentResult:
        """Create a standardized failed execution result."""

        return AgentResult(
            agent_id=agent_id,
            status="failed",
            summary="Agent execution failed.",
            errors=[
                AgentError(
                    code=error_code,
                    message=message,
                    recoverable=False,
                )
            ],
        )