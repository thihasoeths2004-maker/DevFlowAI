
from devflow.models.bootstrap import (
    DEFAULT_COPILOT_PROFILE_ID,
    create_model_registry,
)
from devflow.models.providers.vscode_copilot import (
    VSCodeCopilotProvider,
)

def test_default_model_registry_contains_copilot():
    registry = create_model_registry()

    assert registry.contains_provider("vscode-copilot")
    assert registry.contains_profile(
        DEFAULT_COPILOT_PROFILE_ID
    )

def test_default_copilot_profile():
    registry = create_model_registry()

    profile = registry.get_profile(
        DEFAULT_COPILOT_PROFILE_ID
    )

    assert profile.provider_id == "vscode-copilot"
    assert profile.enabled is True
    assert profile.model is None

def test_registry_creates_copilot_provider():
    registry = create_model_registry()

    provider = registry.create_provider(
        DEFAULT_COPILOT_PROFILE_ID
    )

    assert isinstance(provider, VSCodeCopilotProvider)
    assert provider.provider_id == "vscode-copilot"