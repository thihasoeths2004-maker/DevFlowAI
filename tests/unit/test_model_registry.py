
from devflow.models.contracts import (
    ModelProfile,
    ModelRequest,
    ModelResponse,
)
from devflow.models.registry import ModelRegistry

class FakeProvider:
    provider_id = "fake-provider"

    def __init__(self, profile: ModelProfile):
        self.profile = profile

    async def generate(
        self,
        request: ModelRequest,
        profile: ModelProfile,
    ) -> ModelResponse:
        return ModelResponse(
            provider_id=self.provider_id,
            content=f"Fake response to: {request.prompt}",
            model=profile.model,
        )

    async def close(self) -> None:
        pass

def create_profile(
    profile_id: str = "test-model",
    provider_id: str = "fake-provider",
    enabled: bool = True,
) -> ModelProfile:
    return ModelProfile(
        id=profile_id,
        name="Test Model",
        provider_id=provider_id,
        model="test-model",
        enabled=enabled,
    )

def test_register_and_retrieve_profile():
    registry = ModelRegistry()
    profile = create_profile()

    registry.register_profile(profile)

    assert registry.contains_profile("test-model")
    assert registry.get_profile("test-model").name == "Test Model"

def test_register_and_create_provider():
    registry = ModelRegistry()

    registry.register_provider(
        "fake-provider",
        FakeProvider,
    )
    registry.register_profile(create_profile())

    provider = registry.create_provider("test-model")

    assert isinstance(provider, FakeProvider)
    assert provider.provider_id == "fake-provider"

def test_duplicate_provider_registration_fails():
    registry = ModelRegistry()

    registry.register_provider("fake-provider", FakeProvider)

    try:
        registry.register_provider("fake-provider", FakeProvider)
        assert False, "Expected ValueError"
    except ValueError:
        pass

def test_duplicate_profile_registration_fails():
    registry = ModelRegistry()
    profile = create_profile()

    registry.register_profile(profile)

    try:
        registry.register_profile(profile)
        assert False, "Expected ValueError"
    except ValueError:
        pass

def test_disabled_profile_cannot_create_provider():
    registry = ModelRegistry()

    registry.register_provider("fake-provider", FakeProvider)
    registry.register_profile(
        create_profile(enabled=False)
    )

    try:
        registry.create_provider("test-model")
        assert False, "Expected ValueError"
    except ValueError:
        pass

def test_missing_provider_fails():
    registry = ModelRegistry()
    registry.register_profile(
        create_profile(provider_id="unknown-provider")
    )

    try:
        registry.create_provider("test-model")
        assert False, "Expected KeyError"
    except KeyError:
        pass

def test_list_profiles_excludes_disabled_by_default():
    registry = ModelRegistry()

    registry.register_profile(create_profile())
    registry.register_profile(
        create_profile(
            profile_id="disabled-model",
            enabled=False,
        )
    )

    profiles = registry.list_profiles()

    assert len(profiles) == 1
    assert profiles[0].id == "test-model"