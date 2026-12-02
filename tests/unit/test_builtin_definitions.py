
from devflow.agents.builtin.definitions import (
    get_builtin_agent_definitions,
)

def test_all_builtin_agents_are_defined():
    agents = get_builtin_agent_definitions()

    assert len(agents) == 6

def test_agent_ids_are_unique():
    agents = get_builtin_agent_definitions()

    agent_ids = [agent.id for agent in agents]

    assert len(agent_ids) == len(set(agent_ids))

def test_coding_category_contains_two_agents():
    agents = get_builtin_agent_definitions()

    coding_agents = [
        agent for agent in agents
        if agent.category == "coding"
    ]

    assert len(coding_agents) == 2

def test_all_agents_use_builtin_implementation():
    agents = get_builtin_agent_definitions()

    assert all(
        agent.implementation.type == "builtin"
        for agent in agents
    )

def test_all_agents_have_descriptions_and_contracts():
    agents = get_builtin_agent_definitions()

    for agent in agents:
        assert agent.description
        assert agent.input_contract
        assert agent.output_contract
        assert agent.capabilities