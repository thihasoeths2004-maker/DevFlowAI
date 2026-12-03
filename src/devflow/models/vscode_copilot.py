"""Send model requests to the explicitly connected VS Code extension."""

import json
import re

import httpx

from devflow.models.contracts import ModelProfile, ModelRequest, ModelResponse
from devflow.models.copilot import CopilotModelError


class VSCodeCopilotProvider:
    """Keep Python agents independent of the editor's model API."""

    provider_id = "copilot-vscode"

    def __init__(self, endpoint: str, token: str) -> None:
        # Never send project source or the token to a non-local endpoint.
        if not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}/generate", endpoint):
            raise CopilotModelError("Invalid local VS Code model connector address.")
        if not re.fullmatch(r"[a-f0-9]{64}", token):
            raise CopilotModelError("Invalid VS Code model connector token.")
        self._endpoint = endpoint
        self._token = token

    async def generate(
        self, request: ModelRequest, profile: ModelProfile
    ) -> ModelResponse:
        if profile.provider_id != self.provider_id:
            raise ValueError("The model profile does not match the VS Code provider.")
        try:
            # Ignore shell proxy settings and never follow a redirect carrying source.
            async with (
                httpx.AsyncClient(
                    trust_env=False, timeout=125, follow_redirects=False
                ) as client,
                client.stream(
                    "POST",
                    self._endpoint,
                    headers={"Authorization": f"Bearer {self._token}"},
                    json={"prompt": request.render_prompt()},
                ) as response,
            ):
                if response.status_code != 200:
                    raise CopilotModelError(
                        "The VS Code model connector rejected the request "
                        f"(HTTP {response.status_code}). Run DevFlow AI: Connect "
                        "Copilot Model in the Development Host to test model access."
                    )
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content.extend(chunk)
                    if len(content) > 1_048_576:
                        raise CopilotModelError(
                            "VS Code model reply exceeded its size limit."
                        )
            result = json.loads(content)
        except httpx.HTTPError as exc:
            raise CopilotModelError(
                "Could not reach the VS Code model connector. Run DevFlow AI: "
                "Connect Copilot Model, then restart devflow-workflows."
            ) from exc
        except (ValueError, UnicodeError) as exc:
            raise CopilotModelError(
                "VS Code returned an unreadable model reply."
            ) from exc
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("content"), str)
            or not result["content"].strip()
            or not isinstance(result.get("model"), str)
            or not result["model"]
        ):
            raise CopilotModelError("VS Code returned an incomplete model reply.")
        return ModelResponse(
            provider_id=self.provider_id,
            content=result["content"],
            model=result["model"],
            finish_reason="endTurn",
        )

    async def close(self) -> None:
        """Each generation closes its HTTP client; the extension owns the model."""
