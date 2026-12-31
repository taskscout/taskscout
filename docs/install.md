# Install TaskScout

With Git installed, run this command to install or update TaskScout on supported UNIX-based operating systems: macOS, major Linux distributions, and FreeBSD. Native Windows is not supported (on Windows, use WSL2 with a supported Linux distribution). On FreeBSD, install Bash before running the command.

```sh
curl -fsSL https://taskscout.org/install.sh | bash
```

The interactive installer asks which components to install or update, defaulting to both on first installation and to the previous selection on upgrades. If you install the MCP server for the first time, it also asks how you intend to access TaskScout. Press Enter at any prompt to accept its displayed default. An unattended first installation uses local access, with both components installed.

## Install either component independently

The **TaskScout Skill** provides agent instructions, workflows, and Taskwarrior CLI helpers. Install it without registering an MCP server:

```sh
curl -fsSL https://taskscout.org/install.sh | bash -s -- --skill-only
```

The skill installs in `~/.agents/skills/taskscout`, a shared location that Codex, OpenCode, and other agents support. [Codex skill locations](https://developers.openai.com/api/reference/cli) · [OpenCode skill locations](https://opencode.ai/docs/skills/)

When the installer finds Claude Code on your PATH, it links the installed skill into Claude Code’s skills directory if that location is available. [Claude Code skill locations](https://code.claude.com/docs/en/skills#where-skills-live)

The **TaskScout MCP** server exposes Taskwarrior tools to MCP clients. Install it without installing the skill:

```sh
curl -fsSL https://taskscout.org/install.sh | bash -s -- --mcp-only
```

The server installs in `${XDG_DATA_HOME:-$HOME/.local/share}/taskscout/mcp`, with its own runtime helpers and client instructions. It can use an existing Taskwarrior 3.6+ installation independently of the skill. On **Ubuntu**, where `apt` still ships Taskwarrior 2.6.x, the installer uses **Homebrew on Linux** automatically to install Taskwarrior 3.6+ if it is missing.

## Configure Taskwarrior

On first install, start a chat and say **“Use TaskScout to set up Taskwarrior.”**

Choose local-only use, WingTask sync, or another supported sync service during setup.

Once TaskScout is working, you can [set up a daily agenda with notifications](scheduled-agenda.md).

## Use TaskScout from your phone

**Codex.** Use the Remote tab in the ChatGPT mobile app to connect to a Codex session on your computer. [OpenAI guide](https://openai.com/index/work-with-codex-from-anywhere/)

<div class="setup-or">OR</div>

**OpenCode.** Install the official [OpenCode Mobile app](https://opencode.ai/mobile) on iPhone or Android. On the computer running OpenCode 2 and TaskScout, run:

```sh
opencode pair --remote
```

Scan the one-time QR code in the app or paste the pairing link. OpenTunnel provides remote access from outside your home network. Keep OpenCode running on the computer, and choose the **Tasks** agent in the mobile app. For local-network-only pairing, see the [official mobile setup guide](https://opencode.ai/mobile).

## Access TaskScout remotely

Choose the access option that fits your setup:

- **On this computer (default).** MCP clients start the local TaskScout server over stdio.
- **Through an AI client remotely.** Connect your phone or another computer to the agent already running on the Taskwarrior host. The installer identifies available AI clients and describes their remote connection options.
- **Directly from another MCP client.** The installer provides a stable stdio launcher and lets you choose authenticated SSH or an OpenAI Secure MCP Tunnel. These use private connections to the computer that holds your Taskwarrior data.

For direct access with SSH, first establish a trusted SSH connection to the Taskwarrior host from the other computer. When you choose SSH, the installer displays a command suitable for a stdio MCP client, using your chosen destination and the installed launcher.

```sh
curl -fsSL https://taskscout.org/install.sh | bash -s -- \
  --access direct --remote-method ssh --ssh-destination user@workstation
```

Use a reachable SSH host or alias, verify its host key, and arrange noninteractive authentication in your SSH client. The installer uses your existing SSH access.

For supported OpenAI clients, choose a private Secure MCP Tunnel:

```sh
curl -fsSL https://taskscout.org/install.sh | bash -s -- \
  --access direct --remote-method openai-tunnel
```

The installer displays the installed command to use in your tunnel's stdio configuration. Complete the tunnel's account authorization, associate it with your client, and verify that its tools are reachable. See [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). Keep your SSH or tunnel connection within your own authorized account and restart any separately managed tunnel client after an update.

To connect remotely via an existing AI client, choose `--access agent`; for local access choose `--access local`. These flags work for unattended installations too.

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

The installer stores the component selection and non-secret access choices in `${XDG_CONFIG_HOME:-$HOME/.config}/taskscout/installer.conf`. Use `--all`, `--skill-only`, or `--mcp-only` to select components without a prompt. Each successful installation remembers that selection for the next upgrade. Components outside the selection remain installed. Subsequent MCP installations reuse the access choices. Use `--reconfigure` in a terminal to revisit access settings, or provide explicit access options as shown above. Use `--non-interactive` for an unattended upgrade that uses the saved choices.

SSH keys, passwords, and tunnel credentials are maintained by the connection provider. To discontinue an independently configured remote connection, revoke or stop it through that provider.

## Check the installed revision

The installer records the full Git commit separately for each component:

```sh
cat ~/.agents/skills/taskscout/REVISION
cat "${XDG_DATA_HOME:-$HOME/.local/share}/taskscout/mcp/REVISION"
```

For an update check, compare the recorded hash with the first field in this command’s output.

```sh
git ls-remote https://github.com/taskscout/taskscout.git refs/heads/main
```

The file records the downloaded commit, so local edits can still differ from that commit.
