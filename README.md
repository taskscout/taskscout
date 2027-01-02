# TaskScout™

Task management in AI chat, built on Taskwarrior. No Taskwarrior experience needed.

Self-host for free (AGPLv3), or use [TaskScout Cloud](https://cloud.taskscout.org) — designed to be the world’s most private AI-assisted task list service, with enforced privacy against hostile tenants, attackers, and state actors.

[Documentation](https://taskscout.org/) · [Install](docs/install.md) · [Update](docs/install.md#update-taskscout)

## Component

- **TaskScout MCP:** A standalone MCP server with the Taskwarrior implementation.

## Project direction

TaskScout is moving toward an MCP-first architecture, with the goal of making its MCP server sufficiently comprehensive to support personal task management independently.

An optional dedicated `task` agent in OpenCode provides a focused conversational interface alongside TaskScout's tools in any general-purpose MCP client. It can handle routine and advanced task management through TaskScout's tools.

### Architectural principles

- **Comprehensive tools.** Expose the Taskwarrior operations needed for effective personal task management.
- **Server-side workflows.** Handle synchronization, validation, state changes, verification, and report generation within the MCP server.
- **Concise agent instructions.** Focus the agent's instructions on interpreting user intent, selecting tools, and communicating results.
- **Context efficiency.** Replace lengthy procedural instructions with executable logic, while keeping tool schemas and descriptions concise.
- **Consistent behavior.** Provide the same dependable task management capabilities across MCP-compatible clients.

The goal is for the MCP server, together with minimal agent instructions, to provide the complete TaskScout experience.

## Documentation site

The **Documentation** workflow builds pull requests and deploys `main` to GitHub Pages.

To preview, install `docs/requirements.txt` in a virtual environment, run `python docs/build.py`, and serve `.pages-site`.

## License

Copyright (c) 2026, TaskScout LLC.

TaskScout is open source and licensed under the GNU Affero General Public License, version 3 or (at your option) any later version. See [LICENSE](LICENSE).

The **TaskScout Cloud** hosting infrastructure — the confidential-computing gateway, hardware-attested execution environment, and multi-tenant isolation layer that protect every subscriber’s data — is proprietary software operated by TaskScout LLC.

Third-party assets retain their respective licenses, including the attribution and license in [you-silhouette.svg](docs/assets/you-silhouette.svg).
