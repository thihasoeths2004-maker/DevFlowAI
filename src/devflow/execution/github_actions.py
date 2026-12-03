"""Inspect committed workflow paths without changing the target repository."""

import os
import re
import subprocess
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any


class GitHubActionsInspectionError(Exception):
    """Raised when a repository or its workflow paths cannot be inspected."""


def _network_failure_detail(diagnostic: str) -> str:
    """Extract known network signatures, never arbitrary stderr or credential values."""
    signatures = {
        "could not resolve proxy": "proxy DNS lookup failed",
        "could not resolve host": "server DNS lookup failed",
        "unsupported proxy syntax": "invalid proxy address syntax",
        "unsupported proxy": "unsupported proxy configuration",
        "connection refused": "connection was refused",
        "connection timed out": "connection timed out",
        "connection reset": "connection was reset",
        "connection was reset": "connection was reset",
        "network is unreachable": "network is unreachable",
        "permission denied": "operating system denied the connection",
        "could not connect to server": "TCP connection could not be established",
        "proxy connect aborted": "proxy connection aborted",
        "407": "proxy authentication required (HTTP 407)",
        "502": "gateway failure (HTTP 502)",
    }
    details = list(
        dict.fromkeys(
            message for text, message in signatures.items() if text in diagnostic
        )
    )
    connection = re.search(
        r"failed to connect to ([a-z0-9.:-]+) port (\d{1,5})", diagnostic
    )
    if connection:
        host = connection[1]
        destination = (
            host
            if host in {"github.com", "localhost", "127.0.0.1", "::1"}
            else "configured server"
        )
        details.insert(0, f"could not connect to {destination} port {connection[2]}")
    return "; ".join(details) or "network/proxy failure without a recognized signature"


def _git(workspace: Path, *arguments: str) -> str:
    operation = next(
        (
            argument
            for argument in arguments
            if argument
            in {
                "ls-remote",
                "fetch",
                "push",
                "rev-parse",
                "remote",
                "status",
                "ls-tree",
                "log",
                "diff",
                "merge-base",
                "check-ref-format",
                "init",
            }
        ),
        "command",
    )
    try:
        result = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                "-C",
                str(workspace),
                *arguments,
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=30,
            check=False,
            env={
                **os.environ,
                "GIT_TERMINAL_PROMPT": "0",
                "GCM_INTERACTIVE": "Never",
                "GIT_SSH_COMMAND": "ssh -oBatchMode=yes -oConnectTimeout=10",
            },
        )
    except subprocess.TimeoutExpired as exc:
        raise GitHubActionsInspectionError(
            f"Git {operation} timed out after 30 seconds. Check the connection from the VS Code terminal."
        ) from exc
    except OSError as exc:
        raise GitHubActionsInspectionError(
            f"Git {operation} could not start. Check Git installation and VS Code's PATH."
        ) from exc
    if result.returncode:
        # Classify stderr using fixed messages; never expose raw credentials or URLs.
        diagnostic = result.stderr.lower()
        if any(
            term in diagnostic
            for term in (
                "authentication failed",
                "could not read username",
                "could not read password",
                "terminal prompts disabled",
                "permission denied (publickey)",
                "logon failed",
                "cannot prompt",
                "interactive prompts disabled",
            )
        ):
            reason = (
                "Git authentication failed or needs interactive sign-in. DevFlow runs Git without "
                "interactive prompts. Authenticate Git in the same VS Code window's terminal, then retry."
            )
        elif (
            "repository not found" in diagnostic
            or "403" in diagnostic
            or "access denied" in diagnostic
        ):
            reason = "GitHub denied repository access. Check the remote and the account's repository permissions."
        elif any(
            term in diagnostic
            for term in (
                "could not resolve",
                "failed to connect",
                "unable to connect",
                "connection timed out",
                "connection was reset",
                "connection reset",
                "network is unreachable",
                "proxy",
            )
        ):
            reason = (
                "Network failure detail: "
                + _network_failure_detail(diagnostic)
                + ". Check connectivity from the MCP server process."
            )
        elif "certificate" in diagnostic or "ssl" in diagnostic or "tls" in diagnostic:
            reason = "TLS/certificate connection failed. Check Git's certificate and network configuration; do not disable verification."
        elif any(
            term in diagnostic
            for term in ("non-fast-forward", "fetch first", "stale info")
        ):
            reason = "The remote branch cannot accept a normal forward push. Fetch and review the branch history."
        elif any(
            term in diagnostic
            for term in (
                "protected branch",
                "repository rule",
                "gh013",
                "gh006",
                "hook declined",
            )
        ):
            reason = "GitHub branch protection or repository rules rejected the push. Follow the repository's required review process."
        elif any(
            term in diagnostic
            for term in (
                "needed a single revision",
                "unknown revision",
                "bad revision",
                "not a valid object name",
                "invalid object name",
            )
        ):
            reason = "The requested commit is unavailable locally. Check that the repository has a commit and fetch missing objects if needed."
        else:
            reason = "Git failed without a recognized diagnostic. Run the equivalent Git command in the VS Code terminal to see its full error."
        raise GitHubActionsInspectionError(
            f"Git {operation} failed (exit {result.returncode}). {reason}"
        )
    return result.stdout


def _workflow_paths(repository: Path, commit: str) -> list[str]:
    paths = _git(
        repository,
        "ls-tree",
        "-r",
        "-z",
        "--name-only",
        commit,
        "--",
        ".github/workflows",
    )
    return sorted(
        value
        for value in paths.split("\0")
        if value
        and PurePosixPath(value).parent == PurePosixPath(".github/workflows")
        and PurePosixPath(value).suffix in {".yml", ".yaml"}
    )


def parse_github_remote(value: str) -> dict[str, str]:
    """Read a GitHub identity from an HTTPS or SSH remote without exposing credentials."""
    match = re.fullmatch(
        r"(https://github\.com/|git@github\.com:|ssh://git@github\.com/)([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
        value,
    )
    if match is None:
        raise GitHubActionsInspectionError(
            "Use a GitHub HTTPS or SSH remote without embedded credentials, query parameters, or a custom host."
        )
    owner, name = match[2], match[3].removesuffix(".git")
    if owner in {".", ".."} or not name or name in {".", ".."}:
        raise GitHubActionsInspectionError(
            "The GitHub remote has an invalid repository name."
        )
    return {
        "repository": f"{owner}/{name}",
        "web_url": f"https://github.com/{owner}/{name}",
        "url": value,
        "transport": "https" if match[1].startswith("https") else "ssh",
    }


def repository_info(
    workspace: str | Path, remote_name: str | None = None
) -> dict[str, Any]:
    """Discover the selected repository, remote, commit, and working-tree status."""
    root = Path(workspace).expanduser().resolve()
    if not root.is_dir():
        raise GitHubActionsInspectionError(
            "The project workspace must be an existing directory."
        )
    repository = Path(_git(root, "rev-parse", "--show-toplevel").strip()).resolve()
    remotes = _git(repository, "remote").splitlines()
    selected = remote_name or (
        "origin" if "origin" in remotes else remotes[0] if len(remotes) == 1 else None
    )
    if selected is None or selected not in remotes or selected.startswith("-"):
        raise GitHubActionsInspectionError(
            "Choose an existing Git remote; no unambiguous default remote was found."
        )
    details = parse_github_remote(
        _git(repository, "remote", "get-url", selected).strip()
    )
    push = parse_github_remote(
        _git(repository, "remote", "get-url", "--push", selected).strip()
    )
    branch = _git(repository, "rev-parse", "--abbrev-ref", "HEAD").strip()
    status = _git(repository, "status", "--short")
    return {
        "workspace": str(repository),
        "remote": selected,
        **details,
        "push_repository": push["repository"],
        "push_url": push["url"],
        "branch": None if branch == "HEAD" else branch,
        "commit": _git(repository, "rev-parse", "--verify", "HEAD^{commit}").strip(),
        "working_tree_dirty": bool(status),
        "changes": status.splitlines()[:40],
    }


def inspect_github_actions(
    workspace: str | Path,
    *,
    remote_name: str | None = None,
    local_only: bool = True,
    remote_default: bool = False,
) -> dict[str, Any]:
    """Inspect HEAD locally, or fetch the GitHub default branch into a temporary bare repo.

    Local results describe committed paths, including on detached HEAD. Remote
    inspection never fetches into, checks out, or updates the user's repository.
    Neither mode retrieves workflow run history or logs.
    """
    if local_only == remote_default:
        raise GitHubActionsInspectionError("Select exactly one inspection scope.")
    if remote_name is not None and local_only:
        raise GitHubActionsInspectionError(
            "A named remote requires remote_default scope."
        )
    root = Path(workspace).expanduser().resolve()
    if not root.is_dir():
        raise GitHubActionsInspectionError(
            "The project workspace must be an existing directory."
        )
    repository = Path(_git(root, "rev-parse", "--show-toplevel").strip())

    if local_only:
        commit = _git(repository, "rev-parse", "--verify", "HEAD^{commit}").strip()
        branch = _git(repository, "rev-parse", "--abbrev-ref", "HEAD").strip()
        return {
            "source": "local",
            "branch": None if branch == "HEAD" else branch,
            "commit": commit,
            "workflow_files": _workflow_paths(repository, commit),
            "run_status": "unavailable",
        }

    details = repository_info(repository, remote_name)
    selected, url = details["remote"], details["url"]
    with TemporaryDirectory(prefix="devflow-workflows-") as directory:
        temporary = Path(directory)
        _git(temporary, "init", "--bare", ".")
        head = _git(temporary, "ls-remote", "--symref", url, "HEAD")
        match = re.search(r"^ref: refs/heads/(.+)\tHEAD$", head, re.MULTILINE)
        if match is None:
            raise GitHubActionsInspectionError(
                "The GitHub remote did not advertise a default branch."
            )
        branch = match[1]
        _git(
            temporary,
            "fetch",
            "--depth=1",
            "--no-tags",
            "--",
            url,
            f"refs/heads/{branch}",
        )
        commit = _git(temporary, "rev-parse", "--verify", "FETCH_HEAD^{commit}").strip()
        return {
            "source": "remote_default",
            "remote": selected,
            "branch": branch,
            "commit": commit,
            "workflow_files": _workflow_paths(temporary, commit),
            "run_status": "unavailable",
        }
