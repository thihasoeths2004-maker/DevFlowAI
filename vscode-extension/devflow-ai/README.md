# DevFlow AI VS Code extension

This extension configures DevFlow's Python MCP server and selects the target workspace. It supplies **DevFlow Requirement Analyst** and **DevFlow Git Assistant** in Copilot Chat.

## Start

1. Install the Python dependencies in the DevFlow checkout's .venv.
2. Run `npm ci` and `npm test` in this extension folder.
3. Open the DevFlow root in VS Code. Press F5 with **Run DevFlow Extension**.
4. Open your target project in the Development Host and trust the workspace.
5. Start/approve **devflow-workflows** in VS Code's MCP controls.
6. Select the matching DevFlow assistant in Copilot Chat.

For a packaged extension, set `devflow.installationPath` to the absolute DevFlow checkout. Optionally set `devflow.pythonPath`. A single local folder is selected automatically; use **DevFlow AI: Select Project** for multiple roots. Check **Output > DevFlow AI** for configuration errors. Restart the MCP server after Python code changes.

## Requirement Analyst

The existing Python Requirement Analyst is unchanged. `run_devflow_agent` accepts `agent_id: "requirement-analyst"`, asks for source-sharing consent, collects bounded evidence, and uses the existing registry/runtime and model adapter. Approve model access when requested. This requires a compatible host supporting MCP model requests; Git tools do not require that capability. The host selects the model. No custom bridge or separate API key is used.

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
