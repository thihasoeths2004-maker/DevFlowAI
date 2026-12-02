
from typing import Protocol

from devflow.models.contracts import (
    ModelProfile,
    ModelRequest,
    ModelResponse,
)

class ModelProvider(Protocol):
    """Common interface for all AI model providers."""

    provider_id: str

    async def generate(
        self,
        request: ModelRequest,
        profile: ModelProfile,
    ) -> ModelResponse:
        """Send a request and return a normalized response."""
        ...

    async def close(self) -> None:
        """Release provider resources."""
        ...