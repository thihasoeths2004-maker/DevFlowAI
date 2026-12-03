import asyncio
import json
from types import SimpleNamespace

import pytest
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import CreateMessageResult, TextContent

from devflow import mcp_server


class ModelContext:
    request_id = "agent-tool-request"

    def __init__(
        self, supported=True, consent="accept", reply='{"summary":"Analyze login"}'
    ):
        self.session = self
        self.supported = supported
        self.consent = consent
        self.reply = reply
        self.model_calls = []

    def check_client_capability(self, capability):
        return self.supported

    async def elicit(self, **kwargs):
        return SimpleNamespace(
            action=self.consent,
            data=SimpleNamespace(share_source_excerpts=True),
        )

    async def create_message(self, **kwargs):
        self.model_calls.append(kwargs)
        return CreateMessageResult(
            role="assistant",
            model="host-test-model",
            stopReason="endTurn",
            content=TextContent(type="text", text=self.reply),
        )


def test_context_cancellation_does_not_start_source_collection(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVFLOW_MCP_WORKSPACE", str(tmp_path))

    async def forbid_collection(*args, **kwargs):
        pytest.fail("Source collection must not start without consent")

    class CancelledContext:
        async def elicit(self, **kwargs):
            return SimpleNamespace(action="cancel", data=None)

    monkeypatch.setattr(mcp_server, "run_process", forbid_collection)
    with pytest.raises(ToolError, match="cancelled"):
        asyncio.run(mcp_server.requirement_context("login", CancelledContext()))


def test_profile_rejects_workspace_outside_selected_project(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (tmp_path / "devflow-projects.json").write_text(
        json.dumps({str(project): {"workspace": ".."}}),
        encoding="utf-8",
    )
    with pytest.raises(ToolError, match="inside"):
        mcp_server.requirement_arguments(tmp_path, project, "login")


def test_configured_workspace_must_be_absolute_and_existing(monkeypatch):
    monkeypatch.setenv("DEVFLOW_MCP_WORKSPACE", "relative/project")
    with pytest.raises(ToolError, match="absolute"):
        mcp_server.project_workspace()


def test_evidence_remains_bounded_for_unicode_sources(tmp_path):
    report = {
        "source_inspection": {
            "inspected_files": [
                {"path": f"source-{i}.py", "content": "L1: " + "漢字🙂" * 5_000}
                for i in range(9)
            ]
        }
    }
    serialized = mcp_server.bounded_evidence(tmp_path, report)
    result = json.loads(serialized)
    assert len(serialized.encode("utf-8")) <= mcp_server.MAX_CONTEXT_BYTES
    assert len(result["inspected_files"]) <= mcp_server.MAX_CONTEXT_FILES
    assert result["files_omitted"] == 9 - len(result["inspected_files"])


def test_agent_rejects_unsupported_model_access_before_collection(
    tmp_path, monkeypatch
):
    async def forbid_collection(*args, **kwargs):
        pytest.fail("Do not collect evidence when the host cannot provide a model")

    monkeypatch.setattr(mcp_server, "collect_request_evidence", forbid_collection)
    with pytest.raises(ToolError, match="does not support"):
        asyncio.run(
            mcp_server.run_devflow_agent(
                "requirement-analyst", "Analyze login", ModelContext(supported=False)
            )
        )


def test_agent_source_cancellation_does_not_call_the_model(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVFLOW_MCP_WORKSPACE", str(tmp_path))
    ctx = ModelContext(consent="cancel")
    with pytest.raises(ToolError, match="cancelled"):
        asyncio.run(
            mcp_server.run_devflow_agent("requirement-analyst", "Analyze login", ctx)
        )
    assert not ctx.model_calls


@pytest.mark.parametrize(
    "reply, status",
    [('{"summary":"Analyze login"}', "succeeded"), ("invalid JSON", "failed")],
)
def test_agent_returns_real_python_runtime_result(tmp_path, monkeypatch, reply, status):
    report = {
        "source_inspection": {
            "inspected_files": [
                {"path": "login.py", "content": "L1: def login(): pass"},
            ]
        }
    }

    async def evidence(question, ctx):
        return tmp_path, report

    monkeypatch.setattr(mcp_server, "collect_request_evidence", evidence)
    ctx = ModelContext(reply=reply)
    result = asyncio.run(
        mcp_server.run_devflow_agent("requirement-analyst", "Analyze login", ctx)
    )
    assert result["agent_id"] == "requirement-analyst"
    assert result["status"] == status
    assert len(ctx.model_calls) == 1
    assert "login.py" in ctx.model_calls[0]["messages"][0].content.text
    if status == "succeeded":
        assert result["output"]["summary"] == "Analyze login"
        assert result["metadata"]["model_provider"] == "copilot-mcp"
        assert result["metadata"]["model"] == "host-test-model"
        assert result["metadata"]["run_id"]
    else:
        assert result["errors"][0]["code"] == "VALUEERROR"


@pytest.mark.parametrize("approve", [False, True])
def test_push_requires_human_approval(tmp_path, monkeypatch, approve):
    monkeypatch.setenv("DEVFLOW_MCP_WORKSPACE", str(tmp_path))
    preview = SimpleNamespace(
        web_url="https://github.com/example/demo",
        branch="main",
        remote_commit="base",
        commit="reviewed-head",
        commits="reviewed-head Add CI",
        diff="+name: CI",
    )
    monkeypatch.setattr(mcp_server, "preview_push", lambda *args: preview)
    pushed = []

    class ApprovalContext:
        async def elicit(self, message, schema):
            assert preview.commit in message
            assert preview.commits in message
            assert preview.diff in message
            assert preview.web_url in message
            return SimpleNamespace(
                action="accept", data=SimpleNamespace(approve_push=approve)
            )

    def push(actual, project):
        assert approve and actual is preview
        pushed.append(True)
        return {"pushed": True}

    monkeypatch.setattr(mcp_server, "push_repository", push)
    result = asyncio.run(mcp_server.git_push(ApprovalContext()))
    assert result["pushed"] is approve
    assert bool(pushed) is approve
    assert not mcp_server._push_busy


def test_push_cancellation_never_pushes(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVFLOW_MCP_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(
        mcp_server,
        "preview_push",
        lambda *args: SimpleNamespace(
            web_url="https://github.com/example/demo",
            branch="main",
            remote_commit="base",
            commit="head",
            commits="head Add CI",
            diff="+name: CI",
        ),
    )
    monkeypatch.setattr(
        mcp_server,
        "push_repository",
        lambda *args: pytest.fail("Cancelled push executed"),
    )

    class CancelContext:
        async def elicit(self, **kwargs):
            return SimpleNamespace(action="cancel", data=None)

    assert not asyncio.run(mcp_server.git_push(CancelContext()))["pushed"]
    assert not mcp_server._push_busy


def test_push_rejects_overlap(monkeypatch):
    monkeypatch.setattr(mcp_server, "_push_busy", True)
    with pytest.raises(ToolError, match="already in progress"):
        asyncio.run(mcp_server.git_push(object()))


def test_fetch_tool_uses_selected_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVFLOW_MCP_WORKSPACE", str(tmp_path))

    def fetch(project, remote):
        assert project == tmp_path.resolve()
        assert remote == "origin"
        return {"fetched": True}

    monkeypatch.setattr(mcp_server, "fetch_repository", fetch)
    assert asyncio.run(mcp_server.git_fetch("origin"))["fetched"]


@pytest.mark.parametrize("after_approval", [False, True])
def test_push_failure_identifies_stage(tmp_path, monkeypatch, after_approval):
    from devflow.execution.github_actions import GitHubActionsInspectionError

    monkeypatch.setenv("DEVFLOW_MCP_WORKSPACE", str(tmp_path))
    preview = SimpleNamespace(
        web_url="https://github.com/example/demo",
        branch="main",
        remote_commit="base",
        commit="head",
        commits="head Change",
        diff="+change",
    )
    confirmations = []

    def fail(*args):
        raise GitHubActionsInspectionError("Git ls-remote failed: Network")

    monkeypatch.setattr(
        mcp_server, "preview_push", (lambda *args: preview) if after_approval else fail
    )
    monkeypatch.setattr(mcp_server, "push_repository", fail)

    class ApprovalContext:
        async def elicit(self, **kwargs):
            confirmations.append(True)
            return SimpleNamespace(
                action="accept", data=SimpleNamespace(approve_push=True)
            )

    expected = "Post-approval" if after_approval else "before DevFlow approval"
    with pytest.raises(ToolError, match=expected):
        asyncio.run(mcp_server.git_push(ApprovalContext()))
    assert bool(confirmations) is after_approval
    assert not mcp_server._push_busy
