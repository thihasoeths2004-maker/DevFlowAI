
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from devflow.core.agent import Agent
from devflow.core.contracts import AgentDefinition

AgentFactory = Callable[..., Agent]

@dataclass
class AgentRegistration:
    """Stores an agent definition and its optional implementation."""

    definition: AgentDefinition
    factory: AgentFactory | None = None

class AgentRegistry:
    """Central catalog for discovering and creating agents."""

    def __init__(self) -> None:
        self._agents: dict[str, AgentRegistration] = {}

    def register(
        self,
        definition: AgentDefinition,
        factory: AgentFactory | None = None,
    ) -> None:
        """Register an agent definition and optionally its implementation."""

        agent_id = definition.id

        if agent_id in self._agents:
            raise ValueError(
                f"Agent '{agent_id}' is already registered."
            )

        if factory is not None and not callable(factory):
            raise TypeError("Agent factory must be callable.")

        self._agents[agent_id] = AgentRegistration(
            definition=definition,
            factory=factory,
        )

    def register_implementation(
        self,
        agent_id: str,
        factory: AgentFactory,
    ) -> None:
        """Attach an implementation to an existing agent definition."""

        registration = self._agents.get(agent_id)

        if registration is None:
            raise KeyError(
                f"Agent '{agent_id}' is not registered."
            )

        if registration.factory is not None:
            raise ValueError(
                f"Agent '{agent_id}' already has an implementation."
            )

        if not callable(factory):
            raise TypeError("Agent factory must be callable.")

        registration.factory = factory

    def get_definition(self, agent_id: str) -> AgentDefinition:
        """Retrieve an agent's public definition."""

        registration = self._agents.get(agent_id)

        if registration is None:
            raise KeyError(
                f"Agent '{agent_id}' is not registered."
            )

        return registration.definition

    def list_agents(
        self,
        category: str | None = None,
        enabled_only: bool = True,
        implemented_only: bool = False,
    ) -> list[AgentDefinition]:
        """Discover agents using optional filters."""

        registrations = list(self._agents.values())

        if enabled_only:
            registrations = [
                item for item in registrations
                if item.definition.enabled
            ]

        if category is not None:
            registrations = [
                item for item in registrations
                if item.definition.category == category
            ]

        if implemented_only:
            registrations = [
                item for item in registrations
                if item.factory is not None
            ]

        definitions = [
            item.definition for item in registrations
        ]

        return sorted(
            definitions,
            key=lambda item: item.name.casefold(),
        )

    def create(
        self,
        agent_id: str,
        **dependencies: Any,
    ) -> Agent:
        """Create an agent with its required dependencies."""

        registration = self._agents.get(agent_id)

        if registration is None:
            raise KeyError(
                f"Agent '{agent_id}' is not registered."
            )

        if not registration.definition.enabled:
            raise ValueError(
                f"Agent '{agent_id}' is disabled."
            )

        if registration.factory is None:
            raise NotImplementedError(
                f"Agent '{agent_id}' is registered, "
                "but its implementation has not been added yet."
            )

        agent = registration.factory(**dependencies)

        if not callable(getattr(agent, "run", None)):
            raise TypeError(
                f"Agent '{agent_id}' does not implement run()."
            )

        return agent

    def contains(self, agent_id: str) -> bool:
        return agent_id in self._agents

    def is_implemented(self, agent_id: str) -> bool:
        registration = self._agents.get(agent_id)

        return (
            registration is not None
            and registration.factory is not None
        )