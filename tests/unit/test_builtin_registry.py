
import pytest

from devflow.agents.builtin import register_builtin_agents
from devflow.agents.registry import AgentRegistry

def test_register_all_builtin_agents():
    registry = AgentRegistry()

    register_builtin_agents(registry)

    agents = registry.list_agents()

    assert len(agents) == 6

def test_coding_agents_can_be_filtered():
    registry = AgentRegistry()
    register_builtin_agents(registry)

    agents = registry.list_agents(category="coding")

    assert len(agents) == 2
    assert {
        agent.id for agent in agents
    } == {
        "feature-developer",
        "bug-fix-specialist",
    }

def test_deployment_agent_is_registered():
    registry = AgentRegistry()
    register_builtin_agents(registry)

    agent = registry.get_definition("deployment-agent")

    assert agent.category == "deployment"
    assert agent.name == "Deployment Agent"

def test_registered_agents_are_not_yet_implemented():
    registry = AgentRegistry()
    register_builtin_agents(registry)

    assert not registry.is_implemented("feature-developer")

    with pytest.raises(NotImplementedError):
        registry.create("feature-developer")

def test_implemented_only_filter():
    registry = AgentRegistry()
    register_builtin_agents(registry)

    agents = registry.list_agents(implemented_only=True)

    assert len(agents) == 1
    assert agents[0].id == "requirement-analyst"

def test_requirement_analyst_has_implementation():
    registry = AgentRegistry()
    register_builtin_agents(registry)

    assert registry.is_implemented("requirement-analyst")