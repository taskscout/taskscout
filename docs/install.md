# Install TaskScout

With Git installed, run this command to install or update both TaskScout components on macOS or Linux.

```sh
curl -fsSL https://taskscout.gridscout.net/install.sh | bash
```

## Install either component independently

The **TaskScout Skill** provides agent instructions, workflows, and Taskwarrior CLI helpers. Install it without registering an MCP server:

```sh
curl -fsSL https://taskscout.gridscout.net/install.sh | bash -s -- --skill-only
```

The skill installs in `~/.agents/skills/taskscout`, a shared location that Codex, OpenCode, and other agents support. [Codex skill locations](https://developers.openai.com/api/reference/cli) · [OpenCode skill locations](https://opencode.ai/docs/skills/)

When the installer finds Claude Code on your PATH, it links the installed skill into Claude Code’s skills directory if that location is available. [Claude Code skill locations](https://code.claude.com/docs/en/skills#where-skills-live)

The **TaskScout MCP** server exposes Taskwarrior tools to MCP clients. Install it without installing the skill:

```sh
curl -fsSL https://taskscout.gridscout.net/install.sh | bash -s -- --mcp-only
```

The server installs in `${XDG_DATA_HOME:-$HOME/.local/share}/taskscout/mcp`, with its own runtime helpers and client instructions. It can use an existing Taskwarrior installation independently of the skill.

## Configure Taskwarrior

On first install, start a chat and say **“Use TaskScout to set up Taskwarrior.”**

Choose local-only use, WingTask sync, or another supported sync service during setup.

## Use TaskScout from your phone

**Codex.** Use the Remote tab in the ChatGPT mobile app to connect to a Codex session on your computer. [OpenAI guide](https://openai.com/index/work-with-codex-from-anywhere/)

<div class="setup-or">OR</div>

**OpenCode.** Run OpenCode on your computer and connect from your phone with the third-party app **Unofficial OpenCode Client**. [App Store](https://apps.apple.com/app/id6799246544) · [Google Play](https://play.google.com/store/apps/details?id=dev.opencode.mobile)

## Dedicated MCP tools

When installing the MCP component, if `uv` is on your PATH, the installer registers the TaskScout tools with Codex, Claude Code, and OpenCode when it finds them. Restart the client after installing. If the installer reports that `uv` is missing, install it and rerun the MCP installation.

For any stdio MCP client, use this command with the actual server installation path:

```sh
uv run --no-project --with mcp==1.30.0 python "$HOME/.local/share/taskscout/mcp/scripts/taskscout_mcp.py"
```

If you use `XDG_DATA_HOME`, substitute that directory for `$HOME/.local/share`.

OpenCode 2 also gets a **Tasks** primary agent for routine personal task management. Select it in the agent menu (in the terminal, `opencode run --agent Tasks "What's on my agenda today?"`). The focused agent loads compact instructions and reads detailed references on demand. Use the general Build agent for mixed requests needing research, code, or other tools.

Using OpenCode with LM Studio? See [Models and tools](models-and-tools.md#running-taskscout-locally) for setup and reply troubleshooting.

## Update TaskScout

Run the same command or select `--skill-only` or `--mcp-only` to update one component independently. Each installed component has its own revision and backup. Your Taskwarrior data, sync settings, and private metadata stay in place.

When upgrading an older combined installation, the installer preserves the previously installed MCP server on a skill-only update. Existing clients that reference the MCP entry point inside the skill continue to work through a compatibility link. New client registrations use the standalone server path.


## Check the installed revision

The installer records the full Git commit separately for each component:

```sh
cat ~/.agents/skills/taskscout/REVISION
cat "${XDG_DATA_HOME:-$HOME/.local/share}/taskscout/mcp/REVISION"
```

For an update check, compare the recorded hash with the first field in this command’s output.

```sh
git ls-remote https://github.com/jeremyreeder/taskscout.git refs/heads/main
```

The file records the downloaded commit, so local edits can still differ from that commit.
