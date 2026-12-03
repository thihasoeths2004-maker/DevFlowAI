"""Exercise discovery, consent, evidence collection, and Git inspection over stdio."""

import asyncio
import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

from anyio import fail_after
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CreateMessageResult, ElicitResult, ErrorData, TextContent


def test_mcp_tools_work_without_the_extension_or_a_model_provider(tmp_path):
    (tmp_path / "login.py").write_text(
        'def login():\n    password = "fixture-secret"\n', encoding="utf-8"
    )
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "build.yml").write_text("name: Build\n", encoding="utf-8")
    for arguments in [
        ["init", "-b", "main"],
        ["add", "."],
        [
            "-c",
            "user.name=DevFlow Test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-m",
            "Fixture",
        ],
    ]:
        subprocess.run(
            ["git", "-C", str(tmp_path), *arguments], check=True, capture_output=True
        )
    subprocess.run(
        [
            "git",
            "-C",
            str(tmp_path),
            "remote",
            "add",
            "origin",
            "https://github.com/example/demo.git",
        ],
        check=True,
        capture_output=True,
    )
    installation = Path(__file__).resolve().parents[2]
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "devflow.mcp_server"],
        cwd=installation,
        env={
            **os.environ,
            "PYTHONPATH": str(installation / "src"),
            "DEVFLOW_INSTALLATION": str(tmp_path),
            "DEVFLOW_MCP_WORKSPACE": str(tmp_path),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        },
    )

    async def exercise():
        allow_source = True
        confirmations = []

        async def consent(context, parameters):
            confirmations.append(parameters)
            return ElicitResult(
                action="accept" if allow_source else "cancel",
                content={"share_source_excerpts": True} if allow_source else None,
            )

        with fail_after(30):
            async with (
                stdio_client(parameters) as (reader, writer),
                ClientSession(
                    reader,
                    writer,
                    elicitation_callback=consent,
                    read_timeout_seconds=timedelta(seconds=20),
                ) as session,
            ):
                await session.initialize()
                discovered = await session.list_tools()
                assert {tool.name for tool in discovered.tools} == {
                    "workflow_files",
                    "requirement_context",
                    "run_devflow_agent",
                    "github_repository",
                    "git_fetch",
                    "git_push",
                }
                repository_result = await session.call_tool("github_repository", {})
                assert not repository_result.isError
                repository = json.loads(repository_result.content[0].text)
                assert repository["repository"] == "example/demo"
                assert repository["transport"] == "https"
                assert repository["branch"] == "main"
                unsupported = await session.call_tool(
                    "run_devflow_agent",
                    {
                        "agent_id": "requirement-analyst",
                        "request": "Analyze login",
                    },
                )
                assert unsupported.isError
                assert "does not support" in unsupported.content[0].text
                assert not confirmations
                workflows_result = await session.call_tool(
                    "workflow_files", {"scope": "local"}
                )
                assert not workflows_result.isError
                workflow_report = json.loads(workflows_result.content[0].text)
                assert workflow_report["workspace"] == str(tmp_path.resolve())
                assert workflow_report["branch"] == "main"
                assert workflow_report["workflow_files"] == [
                    ".github/workflows/build.yml"
                ]

                evidence_result = await session.call_tool(
                    "requirement_context", {"requirement": "login password"}
                )
                assert not evidence_result.isError, evidence_result.content
                evidence_text = evidence_result.content[0].text
                evidence = json.loads(evidence_text)
                assert evidence["project"] == str(tmp_path.resolve())
                assert len(evidence_text.encode("utf-8")) <= 8_192
                assert evidence["inspected_files"][0]["path"] == "login.py"
                assert "fixture-secret" not in evidence_text
                assert "[REDACTED]" in evidence_text
                assert len(confirmations) == 1

                allow_source = False
                cancelled = await session.call_tool(
                    "requirement_context", {"requirement": "login"}
                )
                assert cancelled.isError
                assert "cancelled" in cancelled.content[0].text.lower()
                assert len(confirmations) == 2

    asyncio.run(exercise())


def test_requirement_analyst_uses_model_requests_over_mcp(tmp_path):
    agent_id = "requirement-analyst"
    (tmp_path / "login.py").write_text(
        'def login():\n    password = "fixture-secret"\n',
        encoding="utf-8",
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="demo"\nversion="0.1.0"\nrequires-python=">=3.11"\n'
    )
    for arguments in [
        ["init", "-b", "main"],
        ["add", "."],
        [
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-m",
            "Agent fixture",
        ],
        ["remote", "add", "origin", "https://github.com/example/demo.git"],
    ]:
        subprocess.run(
            ["git", "-C", str(tmp_path), *arguments], check=True, capture_output=True
        )
    installation = Path(__file__).resolve().parents[2]
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "devflow.mcp_server"],
        cwd=installation,
        env={
            **os.environ,
            "PYTHONPATH": str(installation / "src"),
            "DEVFLOW_INSTALLATION": str(tmp_path),
            "DEVFLOW_MCP_WORKSPACE": str(tmp_path),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        },
    )

    async def exercise():
        mode = "success"
        sampled_requests = []

        async def consent(context, params):
            return ElicitResult(
                action="cancel" if mode == "cancel" else "accept",
                content=None if mode == "cancel" else {"share_source_excerpts": True},
            )

        async def model_reply(context, params):
            sampled_requests.append(params)
            if mode == "declined":
                return ErrorData(
                    code=-32603, message="Model access declined by the host"
                )
            return CreateMessageResult(
                role="assistant",
                model="host-test-model",
                stopReason="endTurn",
                content=TextContent(
                    type="text",
                    text=(
                        "not valid JSON"
                        if mode == "invalid"
                        else json.dumps(
                            {
                                "summary": "Add email verification to login.",
                                "evidence_files": ["login.py"],
                                "implementation_steps": [
                                    "Inspect the login flow before changing it."
                                ],
                            }
                        )
                    ),
                ),
            )

        with fail_after(40):
            async with (
                stdio_client(parameters) as (reader, writer),
                ClientSession(
                    reader,
                    writer,
                    elicitation_callback=consent,
                    sampling_callback=model_reply,
                    read_timeout_seconds=timedelta(seconds=20),
                ) as session,
            ):
                await session.initialize()
                inputs = {
                    "agent_id": agent_id,
                    "request": "Add email verification to login",
                }
                completed = await session.call_tool("run_devflow_agent", inputs)
                assert not completed.isError, completed.content
                result = json.loads(completed.content[0].text)
                assert result["status"] == "succeeded"
                assert result["agent_id"] == agent_id
                assert result["output"]["summary"] == "Add email verification to login."
                assert result["metadata"]["model_provider"] == "copilot-mcp"
                assert result["metadata"]["model"] == "host-test-model"
                assert (
                    result["metadata"]["output_contract"] == "requirement_analysis_v1"
                )
                assert result["metadata"]["run_id"]
                sent = sampled_requests[0]
                assert "professional software requirements analyst" in sent.systemPrompt
                assert "untrusted evidence" in sent.systemPrompt
                assert sent.includeContext == "none"
                assert sent.maxTokens == 4096
                prompt = sent.messages[0].content.text
                assert "fixture-secret" not in prompt
                marker = "AVAILABLE PROJECT CONTEXT:\n"
                context_json = prompt.split(marker, 1)[1]
                project_context, _ = json.JSONDecoder().raw_decode(context_json)
                assert "[REDACTED]" in prompt
                evidence = project_context["project_info"]["source_inspection"]
                assert any(
                    record["path"] == "login.py"
                    for record in evidence["inspected_files"]
                )
                assert len(evidence["inspected_files"]) <= 6
                assert (
                    len(
                        json.dumps(
                            evidence, ensure_ascii=False, separators=(",", ":")
                        ).encode("utf-8")
                    )
                    <= 8192
                )

                for failure_mode, code in [
                    ("invalid", "VALUEERROR"),
                    ("declined", "COPILOTMODELERROR"),
                ]:
                    mode = failure_mode
                    failed = await session.call_tool("run_devflow_agent", inputs)
                    failure = json.loads(failed.content[0].text)
                    assert failure["status"] == "failed"
                    assert failure["errors"][0]["code"] == code
                mode = "cancel"
                cancelled = await session.call_tool("run_devflow_agent", inputs)
                assert cancelled.isError
                assert "cancelled" in cancelled.content[0].text.lower()
                assert len(sampled_requests) == 3

                # Closing one provider must leave the shared MCP session usable.
                mode = "success"
                evidence_only = await session.call_tool(
                    "requirement_context", {"requirement": "login"}
                )
                assert not evidence_only.isError
                assert len(sampled_requests) == 3

    asyncio.run(exercise())
