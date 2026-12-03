# Git and CI presentation walkthrough

## What this demo demonstrates

DevFlow discovers the selected repository and performs focused Git operations through Copilot and MCP. GitHub Actions runs a manually authored CI workflow. Requirement Analyst remains a separate Python agent with its existing model connection.

Do not claim automatic workflow generation, CI analysis by a Python GitHub agent, live run monitoring, or multi-agent coordination. Those are outside this milestone.

## Manual ProjectLens workflow

File in the example target: `D:\Repo\ProjectLens\.github\workflows\projectlens-ci.yml`.

```yaml
name: ProjectLens CI

on: [push, pull_request, workflow_dispatch]

permissions:
  contents: read

jobs:
  build:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - name: Get repository code
        uses: actions/checkout@v7
      - name: Install .NET 10 SDK
        uses: actions/setup-dotnet@v6
        with:
          dotnet-version: '10.0.x'
      - name: Restore dependencies
        run: dotnet restore ProjectLens.sln
      - name: Build solution
        run: dotnet build ProjectLens.sln --configuration Release --no-restore
```

The workflow gets committed code on a GitHub runner, installs .NET 10, restores dependencies, and builds the solution. It does not run unit tests, connect to the application database, start the website, or deploy. The .NET version and solution name come from ProjectLens; DevFlow itself contains no hardcoded ProjectLens remote.

Sources: [official setup-dotnet examples](https://github.com/actions/setup-dotnet), [GitHub .NET workflow guide](https://docs.github.com/en/actions/tutorials/build-and-test-code/net).

## Prepare before presenting

1. Run `npm test` in `D:\Repo\DevFlowAI\vscode-extension\devflow-ai`.
2. Start **Run DevFlow Extension** with F5 from the DevFlow root. Open ProjectLens in the Development Host.
3. Trust the workspace. Restart/approve **devflow-workflows** so it loads the updated Python server.
4. Choose **DevFlow Git Assistant** in Copilot. Confirm its tools include `git_fetch` and `git_push`; the old prepare/publish tools should be absent.
5. Review the target repository status. Existing unrelated modifications must not be accidentally staged.
6. Review all existing unpushed commits too: a normal push uploads all pending commits, not only the new workflow.
7. Stage and commit only the workflow manually after reviewing the staged diff. DevFlow has no staging or commit tool in this milestone.

Example commands, run in the ProjectLens repository after reviewing its state:

```powershell
git status --short
git diff --cached
git add -- .github/workflows/projectlens-ci.yml
git diff --cached
git commit --only -m "Add manual ProjectLens CI build" -- .github/workflows/projectlens-ci.yml
```

`--only` limits this commit to the named workflow; still inspect status and the result. Do not use `git add .`. Do not commit appsettings.json or unrelated edits for the demo. If unrelated commits are already pending, review them before any push.

Rehearse a real push and inspect the hosted run before presenting. The initial workflow file creation and local tests do not prove hosted CI passes. Keep a screenshot of the verified run as a backup. A workflow dispatch button is normally available only after the workflow exists on the repository's default branch; this demo can use a normal push trigger on the existing feature branch instead.

## Live demo: four requests

### 1. Discover

> Identify the selected repository. Show its branch, commit, and changed filenames.

Tool: `github_repository`.

Explain: "The repository URL comes from this project's Git settings. ProjectLens is just our example."

### 2. Fetch

> Fetch remote updates without pulling or merging.

Tool: `git_fetch`.

Explain: "Fetch updates our knowledge of remote branches. It does not combine remote code with our current files."

If Git authentication fails, sign in manually and retry. No interactive credential window is opened by the tools.

### 3. Inspect the workflow

> List the committed workflow files on this branch.

Tool: `workflow_files` with `scope: "local"`.

Explain: "This lists committed paths. An uncommitted workflow is intentionally absent. We will open the YAML ourselves to explain its steps."

### 4. Push and observe CI

> Push my committed changes to this branch. Ask me to approve the destination and all pending commits.

Tool: `git_push`.

Read the actual approval form: repository, existing branch, remote base, exact local commit, ALL pending commits, and full combined diff. You can cancel once to demonstrate that nothing is uploaded, then retry and approve. Only approve if every pending commit is intended for publication.

The tool pushes the reviewed commit without force. Uncommitted and staged-only files are excluded. It rechecks the destination and local/remote commits after approval. It refuses detached HEAD, a new remote branch, a behind/diverged branch, and a review over 60 KB. Resolve those manually rather than attempting to bypass the tool.

Open the returned Actions link. Show the actual **ProjectLens CI** run and its restore/build logs. State whether the observed run passed, failed, or is still running. A successful push alone is not proof of a passing CI job.

## Files to explain in the presentation

| File in DevFlow | Responsibility |
| --- | --- |
| `vscode-extension/devflow-ai/src/extension.ts` | Selects project and configures the MCP server. |
| `vscode-extension/devflow-ai/agents/github-actions-inspector.agent.md` | Git Assistant instructions choosing the appropriate tools. |
| `src/devflow/mcp_server.py` | Exposes tools and requests push approval. |
| `src/devflow/execution/github_actions.py` | Reads repository identity and committed workflow paths. |
| `src/devflow/execution/git_operations.py` | Fetches, prepares push review, and normal-pushes the exact approved commit. |
| `src/devflow/agents/builtin/requirement_analyst.py` | Existing separate requirements analysis; unchanged by this simplification. |

```text
User -> Copilot Git Assistant -> MCP tool -> Git
                                           |
                                           +-> push event -> GitHub CI runner
```

The Python multi-agent framework is still part of the project, but this Git demo does not require running an analysis agent before a Git operation.

## Rehearsal evidence — 3 December 2026

The workflow YAML structure and official action tags were checked. Its exact restore and Release build commands passed locally in a temporary copy of ProjectLens commit `f97e0531908033af6d3d74003a9d779223664dcc`, with 18 warnings and zero errors. The existing ProjectLens working edits were excluded. No real GitHub push or hosted workflow run was performed. Verify the hosted Linux run before presenting.
