
import asyncio
import json
import sys

from typing import Any, TextIO

from pydantic import ValidationError

from devflow.models.bridge_protocol import BridgeRequest, BridgeResponse
from devflow.models.contracts import ModelResponse

class BridgeProtocolError(Exception):
    """Raised when bridge communication is invalid."""

class BridgeRequestError(Exception):
    """Raised when the VS Code extension reports a failed request."""

class BridgeClient:
    """Communicates with the VS Code extension using JSON lines."""

    def __init__(
        self,
        input_stream: TextIO | None = None,
        output_stream: TextIO | None = None,
    ) -> None:
        self._input = input_stream if input_stream is not None else sys.stdin
        self._output = output_stream if output_stream is not None else sys.stdout

        self._lock = asyncio.Lock()

    async def send(self, request: BridgeRequest) -> ModelResponse:
        """Send a request and wait for its matching response."""

        # Only one outstanding request at a time.
        async with self._lock:
            await asyncio.to_thread(self._write_request, request)

            response_line = await asyncio.to_thread(
                self._input.readline
            )

            if not response_line:
                raise BridgeProtocolError(
                    "The VS Code bridge closed without returning a response."
                )

            response = self._parse_response(response_line)

            if response.id != request.id:
                raise BridgeProtocolError(
                    f"Response ID mismatch. Expected '{request.id}', "
                    f"received '{response.id}'."
                )

            if not response.success:
                error_message = (
                    response.error.message
                    if response.error
                    else "Unknown bridge error."
                )

                error_code = (
                    response.error.code
                    if response.error
                    else "UNKNOWN_ERROR"
                )

                raise BridgeRequestError(
                    f"{error_code}: {error_message}"
                )

            if response.data is None:
                raise BridgeProtocolError(
                    "Successful bridge response contains no model data."
                )

            return response.data

    @staticmethod
    def _parse_response(response_line: str) -> BridgeResponse:
        """Decode and validate a response from the VS Code extension."""

        # First decode the JSON line.
        try:
            payload: Any = json.loads(response_line)

        except json.JSONDecodeError as exc:
            raise BridgeProtocolError(
                f"The VS Code bridge returned invalid JSON: {exc}"
            ) from exc

        # Handle a response that was accidentally JSON-encoded twice.
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)

            except json.JSONDecodeError as exc:
                raise BridgeProtocolError(
                    "The VS Code bridge returned a JSON string "
                    "instead of a valid response object."
                ) from exc

        # The response must be a JSON object.
        if not isinstance(payload, dict):
            raise BridgeProtocolError(
                "The VS Code bridge response must be a JSON object. "
                f"Received: {type(payload).__name__}"
            )

        # Validate the decoded object against the Pydantic schema.
        try:
            return BridgeResponse.model_validate(payload)

        except ValidationError as exc:
            raise BridgeProtocolError(
                f"Invalid bridge response structure: {exc}"
            ) from exc

    def _write_request(self, request: BridgeRequest) -> None:
        """Write one JSON message to stdout."""

        self._output.write(request.model_dump_json() + "\n")
        self._output.flush()