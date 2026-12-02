
from collections.abc import Callable

from devflow.models.base import ModelProvider
from devflow.models.contracts import ModelProfile

ProviderFactory = Callable[[ModelProfile], ModelProvider]

class ModelRegistry:
    """Registers model providers and their configuration profiles."""

    def __init__(self) -> None:
        self._providers: dict[str, ProviderFactory] = {}
        self._profiles: dict[str, ModelProfile] = {}

    def register_provider(
        self,
        provider_id: str,
        factory: ProviderFactory,
    ) -> None:
        """Register a provider implementation."""

        if provider_id in self._providers:
            raise ValueError(
                f"Provider '{provider_id}' is already registered."
            )

        if not callable(factory):
            raise TypeError("Provider factory must be callable.")

        self._providers[provider_id] = factory

    def register_profile(self, profile: ModelProfile) -> None:
        """Register a model configuration profile."""

        if profile.id in self._profiles:
            raise ValueError(
                f"Model profile '{profile.id}' is already registered."
            )

        self._profiles[profile.id] = profile

    def get_profile(self, profile_id: str) -> ModelProfile:
        """Retrieve a model profile."""

        profile = self._profiles.get(profile_id)

        if profile is None:
            raise KeyError(
                f"Model profile '{profile_id}' is not registered."
            )

        return profile

    def list_profiles(
        self,
        enabled_only: bool = True,
    ) -> list[ModelProfile]:
        """List available model profiles."""

        profiles = list(self._profiles.values())

        if enabled_only:
            profiles = [
                profile
                for profile in profiles
                if profile.enabled
            ]

        return sorted(
            profiles,
            key=lambda profile: profile.name.casefold(),
        )

    def create_provider(self, profile_id: str) -> ModelProvider:
        """Create a provider instance using a registered profile."""

        profile = self.get_profile(profile_id)

        if not profile.enabled:
            raise ValueError(
                f"Model profile '{profile_id}' is disabled."
            )

        factory = self._providers.get(profile.provider_id)

        if factory is None:
            raise KeyError(
                f"Provider '{profile.provider_id}' is not registered."
            )

        provider = factory(profile)

        if provider.provider_id != profile.provider_id:
            raise ValueError(
                "Provider factory returned an unexpected provider."
            )

        return provider

    def contains_profile(self, profile_id: str) -> bool:
        return profile_id in self._profiles

    def contains_provider(self, provider_id: str) -> bool:
        return provider_id in self._providers