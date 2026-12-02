
from devflow.agents.builtin.definitions import (
    get_builtin_agent_definitions,
)
from devflow.agents.builtin.requirement_analyst import (
    RequirementAnalystAgent,
)
from devflow.agents.registry import AgentRegistry

def register_builtin_agents(registry: AgentRegistry) -> None:
    """Register built-in agent definitions and available implementations."""

    for definition in get_builtin_agent_definitions():
        registry.register(definition)

    # Register the first implemented built-in agent.
    registry.register_implementation(
        "requirement-analyst",
        lambda model_provider, model_profile: RequirementAnalystAgent(
            model_provider=model_provider,
            model_profile=model_profile,
        ),
    )