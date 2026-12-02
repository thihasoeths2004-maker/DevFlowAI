
from devflow.models.contracts import ModelProfile
from devflow.models.providers.vscode_copilot import VSCodeCopilotProvider
from devflow.models.registry import ModelRegistry

DEFAULT_COPILOT_PROFILE_ID = "default-copilot"

def create_model_registry() -> ModelRegistry:
    """Create and configure the default DevFlow model registry."""

    registry = ModelRegistry()

    # Register the VS Code Copilot provider.
    registry.register_provider(
        provider_id="vscode-copilot",
        factory=lambda _profile: VSCodeCopilotProvider(),
    )

    # Register the default Copilot configuration.
    registry.register_profile(
        ModelProfile(
            id=DEFAULT_COPILOT_PROFILE_ID,
            name="GitHub Copilot",
            provider_id="vscode-copilot",
            model=None,
            enabled=True,
            settings={
                "model_selection": "vscode_user_selection"
            },
        )
    )

    return registry