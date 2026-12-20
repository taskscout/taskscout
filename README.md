# TaskScout™

Task management in AI chat, built on Taskwarrior. No Taskwarrior experience needed.

[Documentation](https://taskscout.gridscout.net/) · [Install](docs/install.md) · [Update](docs/install.md#update-taskscout) · [Skill](taskscout/SKILL.md)

## Components

- **TaskScout Skill:** AI-agent instructions, workflows, and Taskwarrior CLI helpers.
- **TaskScout MCP:** A standalone MCP server with the shared Taskwarrior implementation.

Install both together or [install either independently](docs/install.md#install-either-component-independently). They are maintained in this repository from the same source.

## Documentation site

The **Documentation** workflow builds pull requests and deploys `main` to GitHub Pages.

To preview, install `docs/requirements.txt` in a virtual environment, run `python docs/build.py`, and serve `.pages-site`.
