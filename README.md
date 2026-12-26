# TaskScout™

Task management in AI chat, built on Taskwarrior. No Taskwarrior experience needed.

[Documentation](https://taskscout.org/) · [Install](docs/install.md) · [Update](docs/install.md#update-taskscout) · [Skill](taskscout/SKILL.md)

## Components

- **TaskScout Skill:** AI-agent instructions, workflows, and Taskwarrior CLI helpers.
- **TaskScout MCP:** A standalone MCP server with the shared Taskwarrior implementation.

Install both together or [install either independently](docs/install.md#install-either-component-independently). They are maintained in this repository from the same source.

## Project direction

TaskScout is moving toward an MCP-first architecture, with the goal of making its MCP server sufficiently comprehensive to support personal task management independently.

The dedicated Tasks agent in OpenCode serves as the primary conversational interface. It should be able to handle routine and advanced task management through TaskScout's tools.

### Architectural principles

- **Comprehensive tools.** Expose the Taskwarrior operations needed for effective personal task management.
- **Server-side workflows.** Handle synchronization, validation, state changes, verification, and report generation within the MCP server.
- **Concise agent instructions.** Focus the agent's instructions on interpreting user intent, selecting tools, and communicating results.
- **Context efficiency.** Replace lengthy procedural instructions with executable logic, while keeping tool schemas and descriptions concise.
- **Consistent behavior.** Provide the same dependable task management capabilities across MCP-compatible clients.

### Future of the TaskScout skill

As the MCP server matures, the standalone TaskScout skill should become progressively less necessary. Its operational workflows should migrate into the MCP implementation, with the skill remaining available as a compatibility option for clients without MCP support.

The long-term goal is for the MCP server, together with minimal agent instructions, to provide the complete TaskScout experience.

## Documentation site

The **Documentation** workflow builds pull requests and deploys `main` to GitHub Pages.

To preview, install `docs/requirements.txt` in a virtual environment, run `python docs/build.py`, and serve `.pages-site`.

## License

Copyright (c) 2026, TaskScout LLC.

TaskScout is licensed under the GNU Affero General Public License, version 3 or (at your option) any later version. See [LICENSE](LICENSE).

Third-party assets retain their respective licenses, including the attribution and license in [you-silhouette.svg](docs/assets/you-silhouette.svg).
