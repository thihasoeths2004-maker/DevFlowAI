import subprocess

import pytest

from devflow.execution import github_actions
from devflow.execution.github_actions import (
    GitHubActionsInspectionError,
    inspect_github_actions,
)


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args],
        text=True,
        encoding="utf-8",
        stderr=subprocess.PIPE,
    ).strip()


@pytest.fixture
def repository(tmp_path):
    git(tmp_path, "init", "-b", "main")
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "build.yml").write_text("name: Build\n", encoding="utf-8")
    (workflows / "notes.txt").write_text("not a workflow", encoding="utf-8")
    (workflows / "nested").mkdir()
    (workflows / "nested" / "ignored.yml").write_text("name: Nested", encoding="utf-8")
    git(tmp_path, "add", ".")
    git(
        tmp_path,
        "-c",
        "user.name=DevFlow Test",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-m",
        "Test workflows",
    )
    return tmp_path


def test_inspects_committed_workflows_without_modifying_checkout(repository):
    workflows = repository / ".github" / "workflows"
    (workflows / "untracked.yaml").write_text("name: Untracked", encoding="utf-8")
    (workflows / "build.yml").unlink()
    before = git(repository, "status", "--porcelain")
    result = inspect_github_actions(workflows)
    assert result["branch"] == "main"
    assert result["commit"] == git(repository, "rev-parse", "HEAD")
    assert result["workflow_files"] == [".github/workflows/build.yml"]
    assert result["source"] == "local"
    assert git(repository, "status", "--porcelain") == before


def test_detached_head_and_empty_workflow_list(repository):
    git(repository, "checkout", "--detach")
    git(repository, "rm", "-r", ".github")
    git(
        repository,
        "-c",
        "user.name=DevFlow Test",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-m",
        "Remove workflows",
    )
    result = inspect_github_actions(repository)
    assert result["branch"] is None
    assert result["workflow_files"] == []


def test_remote_inspection_fetches_into_temporary_repository(repository, monkeypatch):
    git(repository, "remote", "add", "origin", "git@github.com:example/project.git")
    before = git(repository, "show-ref")
    real_git = github_actions._git
    network_calls = []

    def local_remote(root, *args):
        if args[0] == "ls-remote":
            network_calls.append(root)
            return f"ref: refs/heads/main\tHEAD\n{git(repository, 'rev-parse', 'HEAD')}\tHEAD\n"
        if args[0] == "fetch":
            network_calls.append(root)
            # Exercise the real fetch/tree parsing using a local fixture as the remote.
            return real_git(
                root,
                "fetch",
                "--depth=1",
                "--no-tags",
                "--",
                str(repository),
                "refs/heads/main",
            )
        return real_git(root, *args)

    monkeypatch.setattr(github_actions, "_git", local_remote)
    result = inspect_github_actions(repository, local_only=False, remote_default=True)
    assert result["source"] == "remote_default"
    assert result["branch"] == "main"
    assert result["workflow_files"] == [".github/workflows/build.yml"]
    assert result["commit"] == git(repository, "rev-parse", "HEAD")
    assert all(root != repository and not root.exists() for root in network_calls)
    assert git(repository, "show-ref") == before


def test_remote_rejects_non_github_urls_before_network(repository, monkeypatch):
    git(
        repository, "remote", "add", "origin", "https://example.com/example/project.git"
    )
    with pytest.raises(GitHubActionsInspectionError, match="GitHub HTTPS or SSH"):
        inspect_github_actions(repository, local_only=False, remote_default=True)


def test_remote_requires_unambiguous_selection(repository):
    for name in ("one", "two"):
        git(repository, "remote", "add", name, "git@github.com:example/project.git")
    with pytest.raises(GitHubActionsInspectionError, match="Choose an existing"):
        inspect_github_actions(repository, local_only=False, remote_default=True)


def test_unborn_repository_reports_inspection_error(tmp_path):
    git(tmp_path, "init")
    with pytest.raises(GitHubActionsInspectionError, match="commit"):
        inspect_github_actions(tmp_path)


@pytest.mark.parametrize(
    "stderr, expected",
    [
        ("fatal: could not read Username: terminal prompts disabled", "authentication"),
        ("fatal: Could not resolve host: github.com", "Network"),
        ("fatal: repository not found", "permissions"),
        ("fatal: SSL certificate problem", "certificate"),
        ("rejected: non-fast-forward", "forward push"),
        ("remote: GH013: Repository rule violations", "repository rules"),
        ("unrecognized failure", "recognized diagnostic"),
    ],
)
def test_git_errors_are_classified_without_exposing_raw_diagnostics(
    tmp_path, monkeypatch, stderr, expected
):
    def fail(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=[],
            returncode=128,
            stdout="",
            stderr=stderr + " https://user:private-token@github.com/example/repo",
        )

    monkeypatch.setattr(github_actions.subprocess, "run", fail)
    with pytest.raises(GitHubActionsInspectionError) as error:
        github_actions._git(tmp_path, "ls-remote", "origin")
    message = str(error.value)
    assert expected in message
    assert "Git ls-remote failed (exit 128)" in message
    assert "private-token" not in message
    assert "https://user" not in message


@pytest.mark.parametrize(
    "diagnostic, expected",
    [
        ("could not resolve host: github.com", "server DNS lookup failed"),
        ("could not resolve proxy: private-proxy", "proxy DNS lookup failed"),
        (
            "failed to connect to github.com port 443 after 0 ms: permission denied",
            "operating system denied",
        ),
        (
            "failed to connect to 127.0.0.1 port 9999: connection refused",
            "127.0.0.1 port 9999",
        ),
        (
            "failed to connect to secret-token.example port 8080",
            "configured server port 8080",
        ),
    ],
)
def test_network_detail_is_specific_without_echoing_unknown_values(
    diagnostic, expected
):
    detail = github_actions._network_failure_detail(diagnostic)
    assert expected in detail
    assert "private-proxy" not in detail
    assert "secret-token" not in detail
