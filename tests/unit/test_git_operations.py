"""Exercise real fetch and push against local bare Git fixtures, never GitHub."""

import subprocess
from dataclasses import replace

import pytest

from devflow.execution import git_operations as operations
from devflow.execution.github_actions import GitHubActionsInspectionError


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args], text=True, stderr=subprocess.PIPE
    ).strip()


def commit(root, message):
    git(root, "add", "tracked.txt")
    git(
        root,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-m",
        message,
    )


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    remote = tmp_path / "remote.git"
    remote.mkdir()
    git(remote, "init", "--bare", "-b", "main")
    git(root, "init", "-b", "main")
    (root / "tracked.txt").write_text("initial\n")
    commit(root, "Initial")
    git(root, "remote", "add", "origin", "https://github.com/example/demo.git")
    git(root, "push", str(remote), "HEAD:refs/heads/main")
    real_git = operations._git

    def local_transport(folder, *args):
        args = tuple(
            str(remote) if arg == "https://github.com/example/demo.git" else arg
            for arg in args
        )
        return real_git(folder, *args)

    monkeypatch.setattr(operations, "_git", local_transport)
    return root, remote


def test_fetch_updates_tracking_ref_without_changing_working_tree(project):
    root, remote = project
    (root / "local-only.txt").write_text("do not change")
    before = git(root, "status", "--porcelain")
    head = git(root, "rev-parse", "HEAD")
    result = operations.fetch_repository(root)
    assert result["fetched"]
    assert git(root, "rev-parse", "refs/remotes/origin/main") == git(
        remote, "rev-parse", "main"
    )
    assert git(root, "rev-parse", "HEAD") == head
    assert git(root, "status", "--porcelain") == before


def test_push_sends_all_reviewed_commits_and_excludes_local_edits(project):
    root, remote = project
    for number in (1, 2):
        (root / "tracked.txt").write_text(f"commit {number}\n")
        commit(root, f"Change {number}")
    (root / "tracked.txt").write_text("uncommitted secret\n")
    (root / "staged.txt").write_text("staged only\n")
    git(root, "add", "staged.txt")
    before = git(root, "status", "--porcelain")
    preview = operations.preview_push(root)
    assert "Change 1" in preview.commits and "Change 2" in preview.commits
    assert "commit 2" in preview.diff
    assert (
        "uncommitted secret" not in preview.diff and "staged only" not in preview.diff
    )
    result = operations.push_repository(preview, root)
    assert result["pushed"] and result["run_status"] == "unverified"
    assert git(remote, "rev-parse", "main") == preview.commit
    assert git(remote, "show", "main:tracked.txt") == "commit 2"
    assert git(root, "status", "--porcelain") == before


def test_up_to_date_branch_has_nothing_to_push(project):
    with pytest.raises(GitHubActionsInspectionError, match="Nothing to push"):
        operations.preview_push(project[0])


def test_push_refuses_commit_change_after_review(project):
    root, remote = project
    (root / "tracked.txt").write_text("first change")
    commit(root, "First")
    preview = operations.preview_push(root)
    old_remote = git(remote, "rev-parse", "main")
    (root / "tracked.txt").write_text("second change")
    commit(root, "Second")
    with pytest.raises(GitHubActionsInspectionError, match="changed"):
        operations.push_repository(preview, root)
    assert git(remote, "rev-parse", "main") == old_remote


def test_push_refuses_destination_change(project):
    root, _remote = project
    (root / "tracked.txt").write_text("change")
    commit(root, "Change")
    preview = operations.preview_push(root)
    with pytest.raises(GitHubActionsInspectionError, match="changed"):
        operations.push_repository(
            replace(preview, url="https://github.com/other/repo.git"), root
        )


def test_push_refuses_remote_change_after_review(project):
    root, remote = project
    (root / "tracked.txt").write_text("change")
    commit(root, "Change")
    preview = operations.preview_push(root)
    git(root, "push", str(remote), "HEAD:refs/heads/main")
    with pytest.raises(GitHubActionsInspectionError, match="Remote branch changed"):
        operations.push_repository(preview, root)


def test_preview_refuses_detached_or_new_branch(project):
    root, _ = project
    git(root, "checkout", "--detach")
    with pytest.raises(GitHubActionsInspectionError, match="named branch"):
        operations.preview_push(root)
    git(root, "checkout", "-b", "new-demo")
    with pytest.raises(GitHubActionsInspectionError, match="already exist"):
        operations.preview_push(root)


def test_preview_refuses_behind_and_diverged_branches(project):
    root, remote = project
    base = git(root, "rev-parse", "HEAD")
    (root / "tracked.txt").write_text("remote change")
    commit(root, "Remote change")
    git(root, "push", str(remote), "HEAD:refs/heads/main")
    # Test fixture only: move the local branch behind the remote, then diverge.
    git(root, "reset", "--hard", base)
    with pytest.raises(GitHubActionsInspectionError, match="behind or diverged"):
        operations.preview_push(root)
    (root / "tracked.txt").write_text("different local change")
    commit(root, "Diverged change")
    with pytest.raises(GitHubActionsInspectionError, match="behind or diverged"):
        operations.preview_push(root)


def test_preview_refuses_oversized_review(project):
    root, remote = project
    previous = git(remote, "rev-parse", "main")
    (root / "tracked.txt").write_text("x" * 61_000)
    commit(root, "Large change")
    with pytest.raises(GitHubActionsInspectionError, match="60 KB"):
        operations.preview_push(root)
    assert git(remote, "rev-parse", "main") == previous


def test_remote_connection_failure_after_approval_does_not_push(project, monkeypatch):
    root, remote = project
    previous = git(remote, "rev-parse", "main")
    (root / "tracked.txt").write_text("change")
    commit(root, "Change")
    preview = operations.preview_push(root)

    def fail_connection(*args):
        raise GitHubActionsInspectionError("Git ls-remote failed: authentication")

    monkeypatch.setattr(operations, "_remote_head", fail_connection)
    with pytest.raises(
        GitHubActionsInspectionError, match="after approval; no push command was run"
    ):
        operations.push_repository(preview, root)
    assert git(remote, "rev-parse", "main") == previous
