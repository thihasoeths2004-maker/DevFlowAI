
import asyncio
import sys

from devflow.models.bootstrap import (
    DEFAULT_COPILOT_PROFILE_ID,
    create_model_registry,
)
from devflow.models.contracts import ModelRequest

async def main() -> None:
    # Initialize the model registry.
    registry = create_model_registry()

    # Obtain the provider and profile through the registry.
    profile = registry.get_profile(
        DEFAULT_COPILOT_PROFILE_ID
    )

    provider = registry.create_provider(
        DEFAULT_COPILOT_PROFILE_ID
    )

    prompts = [
        "Reply with exactly: First request completed successfully!",
        "Reply with exactly: Second request completed successfully!",
    ]

    try:
        for index, prompt in enumerate(prompts, start=1):
            print(
                f"Sending request {index}...",
                file=sys.stderr,
            )

            request = ModelRequest(
                system_message=(
                    "You are DevFlow AI, an AI-powered software "
                    "development assistant. Follow the user's "
                    "instructions precisely."
                ),
                prompt=prompt,
            )

            response = await provider.generate(
                request,
                profile,
            )

            print(
                f"Response {index} received:",
                file=sys.stderr,
            )

            print(response.content, file=sys.stderr)

        print(
            "All bridge requests completed successfully.",
            file=sys.stderr,
        )

    except Exception as exc:
        print(
            f"Bridge test failed: {exc}",
            file=sys.stderr,
        )
        raise

    finally:
        await provider.close()

if __name__ == "__main__":
    asyncio.run(main())