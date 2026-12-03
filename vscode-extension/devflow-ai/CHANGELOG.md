# Changelog

## [Unreleased]

- Keep Requirement Analyst connected to the existing Python runtime and Copilot model requests through MCP.
- Simplify the Git demo to repository discovery, committed workflow listing, fetch, and approved normal push.
- Review all pending commits and their full combined diff before pushing the exact commit to an existing branch.
- Preserve working files during fetch/push and refuse changed destinations, changed heads, detached/new/diverged branches, and overlapping push reviews.
- Rename the Copilot-facing Git assistant to DevFlow Git Assistant.
- Remove the Python GitHub assessment agent, generated workflow templates, and temporary draft/publication system.
- Provide a manual ProjectLens .NET CI demo guide; actual run status is verified in GitHub.
- Keep the extension focused on project selection and MCP configuration, without the old custom bridge or duplicate native tools.
