# DevFlow AI

DevFlow connects Copilot Chat to a Python Requirement Analyst and focused Git tools through MCP. The extension selects the target project and configures the server. Repository identity comes from that project's Git settings; ProjectLens is only the presentation example.

## Current scope

- Requirement Analyst runs through the existing Python registry/runtime and Copilot MCP model adapter.
- Git tools discover the repository, show branch/commit/changed filenames, list committed workflow paths, fetch updates, and push reviewed commits.
- CI workflows are written manually in the target repository. GitHub executes them when their configured events occur.
- The Python GitHub assessment agent, automatic workflow templates, and temporary draft/publication system have been removed for this smaller milestone.
- Development agents, multi-agent coordination, pull/merge, deployment, and live Actions run/log retrieval remain planned.

## Structure

```text
src/devflow/
  mcp_server.py                 MCP tools, source consent, push approval
  execution/github_actions.py   GitHub discovery and committed workflow paths
  execution/git_operations.py   Fetch and reviewed normal push
  agents/builtin/requirement_analyst.py  Requirement analysis
  agents/registry.py            Agent lookup and construction
  agents/runtime.py             Execute an agent with its model provider
  models/copilot.py             Model requests through the existing MCP session
  projects/                     Project inventory and source evidence
  cli.py                        Local evidence exporter
vscode-extension/devflow-ai/    Server configuration and Copilot instructions
```

## Setup on Windows

Install Python 3.11+, Git, Node.js, and a VS Code version compatible with the extension's package.json.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
cd vscode-extension/devflow-ai
npm ci
npm test
```

Open the DevFlow root in VS Code and press F5, selecting **Run DevFlow Extension**. In the Development Host, open the target project. Trust the workspace and start/approve **devflow-workflows** using VS Code's MCP controls. A single local workspace folder is selected automatically; for multiple roots, run **DevFlow AI: Select Project**.

For a packaged extension, set `devflow.installationPath` to the absolute DevFlow checkout. The default interpreter is that checkout's `.venv`; `devflow.pythonPath` can override it with an absolute interpreter path. The extension passes `DEVFLOW_INSTALLATION` and `DEVFLOW_MCP_WORKSPACE` separately. Diagnostics appear under **Output > DevFlow AI**.

After updating Python server code, restart the MCP server. Choose **DevFlow Requirement Analyst** for requirements or **DevFlow Git Assistant** for Git operations. The extension still uses only MCP; there is no custom TypeScript/Python model bridge or duplicate native tool route.

## Tools

| Tool | Behavior |
| --- | --- |
| `run_devflow_agent` | Accepts only `agent_id: "requirement-analyst"`. Collects consented source evidence, runs the Python agent, and returns its checked result. |
| `requirement_context` | Returns up to six selected source excerpts within 8,192 UTF-8 bytes after consent. Does not run an agent/model. |
| `github_repository` | Discovers GitHub identity, fetch/push destinations, current branch/commit, and changed filenames. |
| `workflow_files` | Lists committed workflow paths locally or on the remote default branch. Does not read YAML contents or live run status. |
| `git_fetch` | Fetches branches into remote-tracking refs. Does not pull, merge, or modify checked-out files. |
| `git_push` | Shows all pending commits and their full combined diff, requests human approval, then pushes the exact reviewed commit to the same existing remote branch. |

## Requirement Analyst connection

```text
Copilot -> run_devflow_agent("requirement-analyst")
        -> source-sharing consent -> bounded project evidence
        -> AgentRegistry -> AgentRuntime -> RequirementAnalystAgent.run()
        -> CopilotModelProvider.generate() -> MCP session.create_message()
        -> checked RequirementAnalysis -> AgentResult -> Copilot
```

The Requirement Analyst implementation and model adapter are unchanged by the Git simplification. Only this Python agent is implemented; five other original agent definitions remain planned. Source evidence is filtered/redacted, but review your source-sharing requirements before granting consent.

A compatible host must support MCP model requests (sampling) and approve model access. No separate API key is required. The host selects the model. Unsupported clients, cancelled consent, declined model requests, and invalid responses produce explicit failures. The model request has a 120-second timeout; requirement evidence collection has a separate 90-second limit. Sampling support is host-dependent; see [VS Code documentation](https://code.visualstudio.com/api/extension-guides/ai/mcp#sampling).

## Fetch and push behavior

These tools work on any selected repository using standard GitHub HTTPS or SSH remotes and existing local Git credentials. Prefer origin, otherwise the sole remote; supply a named remote if ambiguous. Embedded credentials and custom SSH host aliases are unsupported. No interactive terminal sign-in is opened.

Fetch updates tracking branches but does not integrate remote code into the current branch. It does not prune or force-update rewritten tracking branches.

Push supports a named local branch that already exists on the selected push remote. It refuses detached HEAD, an up-to-date branch, a behind/diverged branch, or a review larger than 60 KB. Fetch first if the remote base object is missing. There is no force-push, new-branch creation, staging, committing, pull, or merge tool.

The approval form displays the repository, branch, exact commit, ALL pending commits, and their full combined diff. All pending commits are uploaded, including earlier commits; uncommitted and staged-only edits are excluded. The tool rechecks the checkout, destination, local head, and remote base after approval. Cancellation stops the push, and overlapping reviews are refused. A normal push can still be rejected by GitHub permissions, branch protection, authentication, or a concurrent remote update.

A successful push returns an Actions link with `run_status: "unverified"`. Verify the real run on GitHub. Fetch and push are Git operations; GitHub Actions is the service that runs the manually authored workflow.

See [the presentation walkthrough](docs/GITHUB_ACTIONS_DEMO.md).

## Optional Roslyn profiles

Place a local `devflow-projects.json` in the DevFlow checkout. Keys are absolute target project roots. `workspace` selects the indexed solution directory inside that root. `codeIndex` is absolute or relative to the DevFlow checkout.

```json
{
  "D:\\Repo\\ProjectLens": {
    "workspace": "ProjectLens",
    "codeIndex": "projectlens-code-index.json"
  }
}
```

Without a profile, the selected project itself is scanned without a semantic index. The trusted source root remains the selected project, including eligible sibling projects. The complete index stays local.

To generate an index, restore/build `tools/DevFlow.CodeAnalysis` with the .NET SDK required by its project, then run its built executable against the solution workspace. Save stdout as UTF-8 JSON; diagnostics go to stderr.

## Standalone MCP and CLI

The server can also run without the extension:

```powershell
$env:DEVFLOW_MCP_WORKSPACE = 'D:\Repo\YourProject'
$env:DEVFLOW_INSTALLATION = 'D:\Repo\DevFlowAI'
.\.venv\Scripts\python.exe -m devflow.mcp_server
```

Configure these values in your MCP client's stdio server definition. `DEVFLOW_MCP_WORKSPACE` defaults to the working directory. `DEVFLOW_INSTALLATION` locates optional profiles and defaults to the selected project. The interpreter must have DevFlow installed. Stdout is reserved for MCP messages.

The CLI exports project evidence as JSON:

```powershell
.\.venv\Scripts\python.exe -m devflow.cli --workspace D:\Repo\YourProject --prompt "Explain authentication" --context-file evidence.json
```

Omit `--context-file` to write JSON to stdout. Existing output files are never overwritten. Optional flags are `--source-root`, `--code-index`, and `--context-budget`. The removed `--agent-id` and `--result-file` options no longer execute Python agents.

The CLI remains an evidence exporter; it does not run agents or access a Copilot session. Agent execution uses the MCP tool above. Other applications can reuse `AgentRuntime` by explicitly registering a provider and matching model profile (built-in definitions use profile ID `default`).

## Validation

```powershell
.\.venv\Scripts\python.exe -m pytest -q
cd vscode-extension/devflow-ai
npm test
```

Tests cover actual MCP discovery and Requirement Analyst model requests with fixed model callbacks. Git fixtures exercise real fetch/push against local bare repositories, working-file preservation, push review, cancellation, and changed destination/commit protection. Tests never push to GitHub. Live Copilot behavior and a real hosted CI run require manual rehearsal.
