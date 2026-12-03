"""Small Git operations for the selected repository; no workflow generation."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from devflow.execution.github_actions import (
    GitHubActionsInspectionError,
    _git,
    repository_info,
)


@dataclass(frozen=True)
class PushPreview:
    workspace: str
    remote: str
    url: str
    web_url: str
    branch: str
    commit: str
    remote_commit: str
    commits: str
    diff: str


def fetch_repository(
    workspace: str | Path, remote: str | None = None
) -> dict[str, Any]:
    """Download branches into remote-tracking refs without changing checked-out files."""
    info = repository_info(workspace, remote)
    root = Path(info["workspace"])
    _git(root, "check-ref-format", f"refs/remotes/{info['remote']}/main")
    _git(
        root,
        "fetch",
        "--no-tags",
        "--no-recurse-submodules",
        "--",
        info["url"],
        f"refs/heads/*:refs/remotes/{info['remote']}/*",
    )
    return {
        "fetched": True,
        "repository": info["repository"],
        "remote": info["remote"],
        "branch": info["branch"],
        "message": "Remote-tracking branches updated. Working files and local branch were not merged or changed.",
    }


def _remote_head(root: Path, url: str, branch: str) -> str:
    result = _git(root, "ls-remote", "--heads", "--", url, f"refs/heads/{branch}")
    lines = result.splitlines()
    if len(lines) != 1 or lines[0].split()[1] != f"refs/heads/{branch}":
        raise GitHubActionsInspectionError(
            "The current branch must already exist on the push remote for this demo."
        )
    return lines[0].split()[0]


def preview_push(workspace: str | Path, remote: str | None = None) -> PushPreview:
    """Describe all committed changes that a normal current-branch push would send."""
    info = repository_info(workspace, remote)
    if not info["branch"]:
        raise GitHubActionsInspectionError("Switch to a named branch before pushing.")
    root = Path(info["workspace"])
    branch = info["branch"]
    _git(root, "check-ref-format", f"refs/heads/{branch}")
    base = _remote_head(root, info["push_url"], branch)
    if base == info["commit"]:
        raise GitHubActionsInspectionError(
            "Nothing to push: this branch is already up to date."
        )
    try:
        _git(root, "merge-base", "--is-ancestor", base, info["commit"])
    except GitHubActionsInspectionError as exc:
        raise GitHubActionsInspectionError(
            "Fetch first. If the branch is behind or diverged, resolve it manually; this tool does not pull, merge, or force-push."
        ) from exc
    revision = f"{base}..{info['commit']}"
    commits = _git(root, "log", "--format=%h %s", revision)
    diff = _git(
        root,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--binary",
        base,
        info["commit"],
        "--",
    )
    if len((commits + diff).encode("utf-8")) > 60_000:
        raise GitHubActionsInspectionError(
            "Push review exceeds 60 KB. Review and push manually instead."
        )
    return PushPreview(
        str(root),
        info["remote"],
        info["push_url"],
        f"https://github.com/{info['push_repository']}",
        branch,
        info["commit"],
        base,
        commits,
        diff,
    )


def push_repository(preview: PushPreview, workspace: str | Path) -> dict[str, Any]:
    """Push the exact reviewed commit after the caller obtains human approval."""
    info = repository_info(workspace, preview.remote)
    if (
        info["workspace"] != preview.workspace
        or info["push_url"] != preview.url
        or info["branch"] != preview.branch
        or info["commit"] != preview.commit
    ):
        raise GitHubActionsInspectionError(
            "Repository, destination, branch, or commit changed. Request a new push review."
        )
    root = Path(preview.workspace)
    try:
        remote_commit = _remote_head(root, preview.url, preview.branch)
    except GitHubActionsInspectionError as exc:
        raise GitHubActionsInspectionError(
            f"Remote recheck failed after approval; no push command was run. {exc}"
        ) from exc
    if remote_commit != preview.remote_commit:
        raise GitHubActionsInspectionError(
            "Remote branch changed. Fetch and request a new push review."
        )
    _git(
        root,
        "-c",
        "push.followTags=false",
        "push",
        "--porcelain",
        "--no-follow-tags",
        "--recurse-submodules=no",
        "--",
        preview.url,
        f"{preview.commit}:refs/heads/{preview.branch}",
    )
    return {
        "pushed": True,
        "branch": preview.branch,
        "commit": preview.commit,
        "repository_url": preview.web_url,
        "actions_url": f"{preview.web_url}/actions?query=branch%3A{quote(preview.branch, safe='')}",
        "run_status": "unverified",
        "message": "Reviewed commit pushed. Check GitHub Actions for the actual CI result.",
    }
