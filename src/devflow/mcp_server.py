"""Expose requirement analysis and focused Git tools through MCP."""

import json
import os
import re
import subprocess
import sys
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Literal
from uuid import uuid4

from anyio import fail_after, run_process, to_thread
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.shared.exceptions import McpError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from devflow.agents.builtin import register_builtin_agents
from devflow.agents.registry import AgentRegistry
from devflow.agents.runtime import AgentRuntime
from devflow.core.agent import AgentContext, AgentRequest
from devflow.execution.git_operations import (
    fetch_repository,
    preview_push,
    push_repository,
)
from devflow.execution.github_actions import (
    GitHubActionsInspectionError,
    inspect_github_actions,
    repository_info,
)
from devflow.models.contracts import ModelProfile
from devflow.models.copilot import CopilotModelError, CopilotModelProvider
from devflow.models.registry import ModelRegistry
from devflow.models.vscode_copilot import VSCodeCopilotProvider

server = FastMCP("DevFlow GitHub Workflows")

MAX_CONTEXT_BYTES = 8_192
MAX_CONTEXT_FILES = 6
_push_busy = False


class SourceSharingConsent(BaseModel):
    share_source_excerpts: bool = Field(
        default=False,
        title="Send selected source excerpts to Copilot for this request",
    )


class PublishConsent(BaseModel):
    approve_push: bool = Field(
        default=False,
        title="Push these reviewed commits to the displayed remote branch",
    )


def project_workspace() -> Path:
    configured = os.environ.get("DEVFLOW_MCP_WORKSPACE")
    if configured is None:
        return Path.cwd().resolve()

    workspace = Path(configured)
    if not workspace.is_absolute() or not workspace.is_dir():
        raise ToolError(
            "The DevFlow workspace must be an existing absolute folder path."
        )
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
    configured GitHub remote's default branch over HTTPS or SSH. Pass remote only to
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
            remote_default=scope == "remote_default",
        )
    except GitHubActionsInspectionError as exc:
        raise ToolError(str(exc)) from exc

    return {"workspace": str(workspace), **result}


@server.tool(
    title="DevFlow Repository",
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
)
def github_repository(remote: str | None = None) -> dict[str, Any]:
    """Discover the selected local project's GitHub repository, branch, commit, and changed filenames.

    Reads Git settings; no repository URL is entered or hardcoded. Prefer origin,
    otherwise the sole remote. No source files are changed or uploaded.
    """
    try:
        return repository_info(project_workspace(), remote)
    except GitHubActionsInspectionError as exc:
        raise ToolError(str(exc)) from exc


@server.tool(
    title="DevFlow Fetch",
    annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, openWorldHint=True
    ),
)
async def git_fetch(remote: str | None = None) -> dict[str, Any]:
    """Fetch remote branches into tracking refs. Does not pull, merge, or change working files."""
    try:
        return await to_thread.run_sync(
            partial(fetch_repository, project_workspace(), remote)
        )
    except GitHubActionsInspectionError as exc:
        raise ToolError(str(exc)) from exc


@server.tool(
    title="DevFlow Push Reviewed Commits",
    annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, openWorldHint=True
    ),
)
async def git_push(ctx: Context, remote: str | None = None) -> dict[str, Any]:
    """Review and approve all pending commits, then normal-push the current existing branch.

    No add, commit, pull, merge, branch creation, or force-push. Uncommitted work is
    excluded. The tool asks the human to approve the exact destination, commit list,
    and full diff. A successful push does not prove CI passed.
    """
    global _push_busy
    if _push_busy:
        raise ToolError("A push review is already in progress. Finish it first.")
    _push_busy = True
    phase = "Push review failed before DevFlow approval; no push command was run"
    try:
        project = project_workspace()
        preview = await to_thread.run_sync(partial(preview_push, project, remote))
        try:
            consent = await ctx.elicit(
                message=(
                    f"Push to {preview.web_url}\nBranch: {preview.branch}\n"
                    f"Remote base: {preview.remote_commit}\nExact commit: {preview.commit}\n\n"
                    f"ALL pending commits:\n{preview.commits}\nFull committed diff:\n{preview.diff}\n"
                    "All listed commits will be uploaded. Uncommitted and staged-only edits are excluded. "
                    "This may trigger GitHub Actions. Approve this exact push?"
                ),
                schema=PublishConsent,
            )
        except McpError as exc:
            raise ToolError(
                "The client could not ask for approval. Nothing was pushed."
            ) from exc
        if (
            consent.action != "accept"
            or consent.data is None
            or not consent.data.approve_push
        ):
            return {
                "pushed": False,
                "status": "cancelled",
                "message": "Nothing was pushed.",
            }
        phase = "Post-approval validation or push failed; do not assume the remote was updated"
        return await to_thread.run_sync(partial(push_repository, preview, project))
    except GitHubActionsInspectionError as exc:
        raise ToolError(f"{phase}: {exc}") from exc
    finally:
        _push_busy = False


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
    project, report = await collect_request_evidence(requirement, ctx)
    return bounded_evidence(project, report)


@server.tool(
    title="Run DevFlow Agent",
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True),
)
async def run_devflow_agent(
    agent_id: Literal["requirement-analyst"],
    request: Annotated[str, Field(min_length=1)],
    ctx: Context,
) -> dict[str, Any]:
    """Run the Python Requirement Analyst with evidence and a connected Copilot model.

    Requires a connected VS Code model or MCP sampling, and source-sharing consent. Returns a checked
    AgentResult. This tool never edits project files or performs Git operations.
    """
    question = request.strip()
    if not question:
        raise ToolError("Enter a requirement to analyze.")
    try:
        endpoint = os.environ.get("DEVFLOW_MODEL_ENDPOINT")
        token = os.environ.get("DEVFLOW_MODEL_TOKEN")
        if endpoint is not None or token is not None:
            provider = VSCodeCopilotProvider(endpoint or "", token or "")
        else:
            provider = CopilotModelProvider(ctx.session, ctx.request_id)
    except CopilotModelError as exc:
        raise ToolError(str(exc)) from exc

    if agent_id != "requirement-analyst":
        raise ToolError("Only requirement-analyst is implemented in this demo.")
    project, report = await collect_request_evidence(question, ctx)
    evidence = json.loads(bounded_evidence(project, report))
    project_info = {"source_inspection": evidence}
    agents = AgentRegistry()
    register_builtin_agents(agents)
    models = ModelRegistry()
    models.register_provider(provider.provider_id, lambda profile: provider)
    models.register_profile(
        ModelProfile(
            id="default",
            name="Connected Copilot model",
            provider_id=provider.provider_id,
        )
    )
    runtime = AgentRuntime(agents, models)
    result = await runtime.execute(
        agent_id=agent_id,
        request=AgentRequest(prompt=question),
        context=AgentContext(
            workspace=project,
            run_id=str(uuid4()),
            project_info=project_info,
        ),
    )
    return result.model_dump(mode="json")


async def collect_request_evidence(
    question: str, ctx: Context
) -> tuple[Path, dict[str, Any]]:
    """Obtain consent and collect local evidence for either MCP analysis tool."""
    question = question.strip()
    if not question:
        raise ToolError("Enter a requirement to analyze.")

    project = project_workspace()
    try:
        confirmation = await ctx.elicit(
            message=(
                f"Project: {project}\n\n"
                "DevFlow can send up to six source excerpts (8,192 UTF-8 bytes of evidence) "
                "and project/repository metadata to the model provided by this Copilot session. "
                "Confirm source sharing for this request."
            ),
            schema=SourceSharingConsent,
        )
    except McpError as exc:
        raise ToolError(
            "This Chat session could not ask for source-sharing consent."
        ) from exc
    if (
        confirmation.action != "accept"
        or confirmation.data is None
        or not confirmation.data.share_source_excerpts
    ):
        raise ToolError("Source sharing was cancelled.")

    installation = Path(os.environ.get("DEVFLOW_INSTALLATION", str(project))).resolve()
    arguments = requirement_arguments(installation, project, question)
    with TemporaryDirectory(prefix="devflow-context-") as directory:
        context_file = Path(directory) / "project.json"
        try:
            with fail_after(90):
                process = await run_process(
                    [sys.executable, *arguments, "--context-file", str(context_file)],
                    cwd=installation,
                    stdin=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    check=False,
                )
        except TimeoutError as exc:
            raise ToolError(
                "DevFlow source retrieval took more than 90 seconds."
            ) from exc
        except OSError as exc:
            raise ToolError(f"Could not start DevFlow source retrieval: {exc}") from exc
        if process.returncode:
            stderr = process.stderr.decode("utf-8", errors="replace").strip()
            details = stderr.splitlines()
            if details:
                print(stderr, file=sys.stderr)
            raise ToolError(
                details[-1] if details else "DevFlow source retrieval failed."
            )
        try:
            report = json.loads(context_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError) as exc:
            raise ToolError(
                "DevFlow did not produce readable source evidence."
            ) from exc

    return project, report


def requirement_arguments(
    installation: Path, project: Path, question: str
) -> list[str]:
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
        (
            value
            for folder, value in profiles.items()
            if Path(folder).is_absolute() and Path(os.path.abspath(folder)) == project
        ),
        {},
    )
    if not isinstance(profile, dict) or any(
        key in profile
        and (not isinstance(profile[key], str) or not profile[key].strip())
        for key in ("workspace", "codeIndex")
    ):
        raise ToolError(f"Invalid analysis profile for {project}.")

    workspace = (project / profile.get("workspace", ".")).resolve()
    if not workspace.is_relative_to(project) or not workspace.is_dir():
        raise ToolError(f"The analysis workspace must be inside {project}.")

    arguments = [
        "-m",
        "devflow.cli",
        f"--prompt={question}",
        "--workspace",
        str(workspace),
    ]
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
    records = [
        record
        for record in inspection.get("inspected_files", [])
        if record.get("path") and record.get("content", "").strip()
    ]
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
                window = text[focus : focus + excerpt_limit]
                complete_lines, separator, _ = window.rpartition("\n")
                text = (
                    complete_lines
                    if separator and focus + excerpt_limit < len(text)
                    else window
                )
            excerpts.append(
                {
                    "path": path,
                    "content": text,
                    "truncated": shortened or already_truncated,
                }
            )

        result = json.dumps(
            {
                "project": str(project),
                "roslyn_index_used": "semantic_code_context" in report,
                "files_omitted": len(records) - len(excerpts),
                "inspected_files": excerpts,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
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
        if (
            str(symbol.get("kind", "")).casefold() != "method"
            or type(start_line) is not int
            or start_line < 1
        ):
            continue
        symbol_path = str(symbol.get("file_path", "")).replace("\\", "/").casefold()
        if (
            path != symbol_path
            and not path.endswith(f"/{symbol_path}")
            and not symbol_path.endswith(f"/{path}")
        ):
            continue
        match = re.search(rf"^L{start_line}:", text, re.MULTILINE)
        if match:
            return match.start()
    return 0


if __name__ == "__main__":
    server.run(transport="stdio")
