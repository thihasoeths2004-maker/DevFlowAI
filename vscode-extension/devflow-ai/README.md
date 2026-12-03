# DevFlow AI VS Code extension

This extension configures DevFlow's Python MCP server and selects the target workspace. It supplies **DevFlow Requirement Analyst** and **DevFlow Git Assistant** in Copilot Chat.

## Start

1. Install the Python dependencies in the DevFlow checkout's .venv.
2. Run `npm ci` and `npm test` in this extension folder.
3. Open the DevFlow root in VS Code. Press F5 with **Run DevFlow Extension**.
4. Open your target project in the Development Host and trust the workspace.
5. Start/approve **devflow-workflows** in VS Code's MCP controls.
6. Select the matching DevFlow assistant in Copilot Chat and send your request. Python agents resolve a Copilot model automatically when needed; approve model access if VS Code asks.
7. Optionally use **DevFlow AI: Connect Copilot Model** to choose and test a specific model. Successful choices are remembered across window restarts.

For a packaged extension, set `devflow.installationPath` to the absolute DevFlow checkout. Optionally set `devflow.pythonPath`. A single local folder is selected automatically; use **DevFlow AI: Select Project** for multiple roots. Check **Output > DevFlow AI** for configuration errors. Restart the MCP server after Python code changes.

## Requirement Analyst

`run_devflow_agent` accepts `agent_id: "requirement-analyst"`, asks for source-sharing consent, collects bounded evidence, and uses the existing Python registry/runtime and Requirement Analyst. The agent prepares its model request and validates the returned JSON before reporting success.

**DevFlow AI: Connect Copilot Model** lists models exposed by VS Code's extension API and tests the selected model. It enables a small authenticated connection on `127.0.0.1` for model requests only. The extension calls `LanguageModelChat.sendRequest`; Python receives the text and actual model ID. All agent execution and Git tools remain behind MCP. There is no duplicate native tool implementation or separate API key.

```text
Copilot -> MCP run_devflow_agent -> Python Requirement Analyst
        -> VSCodeCopilotProvider -> local model connector
        -> selected Copilot model -> Python JSON validation -> AgentResult
```

The local connector starts automatically with MCP configuration and makes no model calls at startup. During the first explicit agent request, it uses the remembered model ID, or the first Copilot model exposed by the API if no choice has been saved. A successfully used model is remembered in VS Code extension storage. Reloading the window creates a fresh local connection automatically; no selection command is required. If a remembered model disappears, choose a replacement with **DevFlow AI: Connect Copilot Model**. A failure does not silently switch model routes. If no models are exposed, or the model test is denied/blocked, this account's model access must be resolved before the Python agent can run through this route. A selectable chat model does not establish extension API access. Check **Output > DevFlow AI** for the setup outcome.

Without a connected extension endpoint, standalone MCP clients retain the sampling provider. That route requires compatible host model support and sampling approval. In the observed Copilot Fusion session it failed with `400 The requested model is not supported`; the connector avoids that host sampling path. Git tools need neither model route.

Select **DevFlow Requirement Analyst** and send:

```text
Use run_devflow_agent with agent_id "requirement-analyst"
to analyze adding email verification to the selected project.
Do not modify files. Show the agent's result or its exact error.
```

A successful result has `status: "succeeded"`, `metadata.model_provider: "copilot-vscode"`, an actual `metadata.model` ID, and `metadata.output_contract: "requirement_analysis_v1"`. Automated tests use simulated model responses; your account's live model access still requires this manual check.

The separate `requirement_context` tool only retrieves bounded evidence; it does not execute the Python agent.

## Git Assistant

Its tools are:

- `github_repository`: discover GitHub from the selected folder's Git settings; show branch, commit, and changed filenames.
- `workflow_files`: list committed workflow paths, locally or on the remote default branch.
- `git_fetch`: update remote-tracking branches without merging or changing working files.
- `git_push`: review all pending commits and their full combined diff, ask human approval, then normal-push the exact reviewed commit to the same existing remote branch.

Try these requests separately:

```text
Identify this repository and show its branch and changed filenames.
List committed workflow files on this branch.
Fetch updates without pulling or merging.
Push my committed changes. Show the destination and all pending commits for approval.
```

The CI workflow is manually authored in the target project. The Python GitHub assessment agent and automatic workflow draft/publication system have been removed. Git operations do not call Requirement Analyst.

Push never stages or commits files. Uncommitted and staged-only changes are excluded; earlier unpushed commits are included. Detached, new, behind/diverged, changed-during-review, and oversized pushes are refused. There is no force-push, pull, merge, branch-creation, deployment, or live Actions log/status tool. Standard GitHub HTTPS/SSH remotes and existing Git credentials are required. Check CI in GitHub using the returned link; a successful push is not a successful build.

See [the repository demo guide](../../docs/GITHUB_ACTIONS_DEMO.md).

## Tests

```powershell
npm test
```

Tests compile TypeScript, run ESLint, and check extension setup with a mocked VS Code API. Live Copilot discovery and a real GitHub Actions run require manual rehearsal.
