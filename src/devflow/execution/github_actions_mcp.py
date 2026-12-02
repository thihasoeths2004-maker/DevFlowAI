"""Serve DevFlow's workflow inspection and requirement analysis tools over MCP."""

import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Literal

from anyio import fail_after, run_process
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.shared.exceptions import McpError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from devflow.execution.github_actions import (
    GitHubActionsInspectionError,
    inspect_github_actions,
)


server = FastMCP("DevFlow GitHub Workflows")

MAX_CONTEXT_BYTES = 8_192
MAX_CONTEXT_FILES = 6


class SourceSharingConsent(BaseModel):
    share_source_excerpts: bool = Field(
        default=False,
        title="Send selected source excerpts to Copilot for this request",
    )


def project_workspace() -> Path:
    configured = os.environ.get("DEVFLOW_MCP_WORKSPACE")
    if configured is None:
        return Path.cwd().resolve()

    workspace = Path(configured)
    if not workspace.is_absolute() or not workspace.is_dir():
        raise ToolError("The DevFlow workspace must be an existing absolute folder path.")
    return workspace.resolve()


@server.tool(
    title="DevFlow GitHub Workflow Files",
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True),
)
def workflow_files(
    scope: Literal["local", "remote_default"] = "local",
    remote: str | None = None,
) -> dict[str, Any]:
    """List tracked GitHub Actions workflow paths, branch, and exact commit.

    Use local for the current workspace commit. Use remote_default for the
    configured GitHub remote's default branch over SSH. Pass remote only to
    select a named Git remote for remote_default. DevFlow uses the workspace
    selected when the server starts. Run history and logs are unavailable.
    """
    if remote is not None and scope != "remote_default":
        raise ToolError("A named Git remote requires the remote_default scope.")

    workspace = project_workspace()
    try:
        result = inspect_github_actions(
            workspace,
            remote_name=remote,
            local_only=scope == "local",
            remote_default_ssh=scope == "remote_default",
        )
    except GitHubActionsInspectionError as exc:
        raise ToolError(str(exc)) from exc

    return {"workspace": str(workspace), **result}


@server.tool(
    title="DevFlow Project Context",
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True),
    structured_output=False,
)
async def requirement_context(
    requirement: Annotated[str, Field(min_length=1)],
    ctx: Context,
) -> str:
    """Retrieve bounded, numbered source excerpts for a requirement in the open workspace."""
    question = requirement.strip()
    if not question:
        raise ToolError("Enter a requirement to analyze.")

    project = project_workspace()
    try:
        confirmation = await ctx.elicit(
            message=(f"Project: {project}\n\n"
                     "DevFlow can send up to six source excerpts to your selected Copilot model. "
                     "Confirm source sharing for this request."),
            schema=SourceSharingConsent,
        )
    except McpError as exc:
        raise ToolError("This Chat session could not ask for source-sharing consent.") from exc
    if confirmation.action != "accept" or not confirmation.data.share_source_excerpts:
        raise ToolError("Source sharing was cancelled.")

    installation = Path(__file__).resolve().parents[3]
    arguments = requirement_arguments(installation, project, question)
    with TemporaryDirectory(prefix="devflow-context-") as directory:
        context_file = Path(directory) / "project.json"
        try:
            with fail_after(90):
                process = await run_process(
                    [sys.executable, *arguments, "--context-file", str(context_file)],
                    cwd=installation,
                    check=False,
                )
        except TimeoutError as exc:
            raise ToolError("DevFlow source retrieval took more than 90 seconds.") from exc
        except OSError as exc:
            raise ToolError(f"Could not start DevFlow source retrieval: {exc}") from exc
        if process.returncode:
            stderr = process.stderr.decode("utf-8", errors="replace").strip()
            details = stderr.splitlines()
            if details:
                print(stderr, file=sys.stderr)
            raise ToolError(details[-1] if details else "DevFlow source retrieval failed.")
        try:
            report = json.loads(context_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError) as exc:
            raise ToolError("DevFlow did not produce readable source evidence.") from exc

    return bounded_evidence(project, report)


def requirement_arguments(installation: Path, project: Path, question: str) -> list[str]:
    profile_path = installation / "devflow-projects.json"
    try:
        profiles = json.loads(profile_path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        profiles = {}
    except (OSError, UnicodeError, ValueError) as exc:
        raise ToolError(f"Could not read {profile_path}: {exc}") from exc
    if not isinstance(profiles, dict):
        raise ToolError(f"{profile_path} must map absolute project paths to profiles.")

    profile = next(
        (value for folder, value in profiles.items()
         if Path(folder).is_absolute() and Path(os.path.abspath(folder)) == project),
        {},
    )
    if not isinstance(profile, dict) or any(
        key in profile and (not isinstance(profile[key], str) or not profile[key].strip())
        for key in ("workspace", "codeIndex")
    ):
        raise ToolError(f"Invalid analysis profile for {project}.")

    workspace = (project / profile.get("workspace", ".")).resolve()
    if not workspace.is_relative_to(project) or not workspace.is_dir():
        raise ToolError(f"The analysis workspace must be inside {project}.")

    arguments = ["-m", "devflow.run_agent", "--agent-id", "requirement-analyst",
                 f"--prompt={question}", "--workspace", str(workspace)]
    if workspace != project:
        arguments.extend(["--source-root", str(project)])
    if "codeIndex" in profile:
        index_path = (installation / profile["codeIndex"]).resolve()
        if not index_path.is_file():
            raise ToolError(f"Code index file not found: {index_path}")
        arguments.extend(["--code-index", str(index_path)])
    return arguments


def bounded_evidence(project: Path, report: dict[str, Any]) -> str:
    inspection = report.get("source_inspection", {})
    records = [record for record in inspection.get("inspected_files", [])
               if record.get("path") and record.get("content", "").strip()]
    if not records:
        raise ToolError("DevFlow found no source excerpts for this question.")

    semantic = report.get("semantic_code_context", {})
    selected = []
    for record in records[:MAX_CONTEXT_FILES]:
        path = record["path"]
        text = record["content"].removeprefix(f"File: {path}\n")
        focus = method_start(path, text, semantic.get("matched_symbols", []))
        selected.append((path, text, focus, record.get("truncated", False)))

    excerpt_limit = 7_000 // len(selected)
    while selected:
        excerpts = []
        for path, text, focus, already_truncated in selected:
            shortened = len(text) > excerpt_limit
            if shortened:
                window = text[focus:focus + excerpt_limit]
                complete_lines, separator, _ = window.rpartition("\n")
                text = complete_lines if separator and focus + excerpt_limit < len(text) else window
            excerpts.append({"path": path, "content": text, "truncated": shortened or already_truncated})

        result = json.dumps({
            "project": str(project),
            "roslyn_index_used": "semantic_code_context" in report,
            "files_omitted": len(records) - len(excerpts),
            "inspected_files": excerpts,
        }, ensure_ascii=False, separators=(",", ":"))
        if len(result.encode("utf-8")) <= MAX_CONTEXT_BYTES:
            return result
        if excerpt_limit > 256:
            excerpt_limit = max(256, int(excerpt_limit * 0.7))
        else:
            selected.pop()

    raise ToolError("The source excerpts could not fit within the Chat response limit.")


def method_start(path: str, text: str, symbols: list[dict[str, Any]]) -> int:
    path = path.replace("\\", "/").casefold()
    for symbol in symbols:
        start_line = symbol.get("start_line")
        if (str(symbol.get("kind", "")).casefold() != "method"
                or type(start_line) is not int or start_line < 1):
            continue
        symbol_path = str(symbol.get("file_path", "")).replace("\\", "/").casefold()
        if path != symbol_path and not path.endswith(f"/{symbol_path}") and not symbol_path.endswith(f"/{path}"):
            continue
        match = re.search(rf"^L{start_line}:", text, re.MULTILINE)
        if match:
            return match.start()
    return 0


if __name__ == "__main__":
    server.run(transport="stdio")
