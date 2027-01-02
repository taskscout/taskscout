# Install TaskScout

Run this command to install or update TaskScout on supported UNIX-based operating systems: macOS, Linux, or FreeBSD.

```sh
curl -fsSL https://taskscout.org/install.sh | bash
```

The interactive installer asks whether to self-host on this computer or use TaskScout Cloud on first installation (no default). If you choose self-hosting, a follow-up prompt selects local `stdio` (default), remote access via a paired AI client, or a local HTTP listener. An unattended first installation uses local access.

The **TaskScout MCP** server installs in `${XDG_DATA_HOME:-$HOME/.local/share}/taskscout/mcp`, with its runtime helpers and client instructions. It can use an existing Taskwarrior 3.6+ installation. On **Ubuntu**, where `apt` still ships Taskwarrior 2.6.x, the installer uses **Homebrew on Linux** automatically to install Taskwarrior 3.6+ if it is missing.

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

Scan the one-time QR code in the app or paste the pairing link. OpenTunnel provides remote access from outside your home network. Keep OpenCode running on the computer, and choose your preferred agent (or the optional **task** agent, if installed) in the mobile app. For local-network-only pairing, see the [official mobile setup guide](https://opencode.ai/mobile).

## Access TaskScout remotely

Choose the access option that fits your setup:

| Option | Transport | Scope & Privacy | Best for |
| :--- | :--- | :--- | :--- |
| **Local (default)** | `stdio` | Single user, stays on your machine | Codex, Claude Code, OpenCode, Claude Desktop |
| **Local HTTP** | Streamable HTTP on `127.0.0.1` | Single user, self-hosted behind your own HTTPS bridge & auth | Self-hosters using a custom HTTPS bridge |
| **TaskScout Cloud** | Hosted Streamable HTTP + OAuth | Multi-user, with secure per-user isolation for privacy | Standard ChatGPT & claude.ai web/mobile chats |

- **On this computer (self-hosted):** Choose how to connect on that machine:
  - **Local AI client (`--access local`, submenu default).** MCP clients start the local TaskScout server over `stdio`. This works with local MCP clients on the same machine (Codex, Claude Code, OpenCode, and Claude Desktop), not directly with standard web/mobile ChatGPT or claude.ai sessions.
  - **Remote AI client paired with this computer (`--access agent`).** Connect your phone or another computer to the agent already running on the Taskwarrior host. The installer identifies available AI clients and describes their remote connection options.
  - **Local HTTP listener (`--access local-http`).** Runs a private single-user Streamable HTTP server bound strictly to `127.0.0.1` (default port `8765`, endpoint `http://127.0.0.1:8765/mcp`). Never exposed publicly by TaskScout.
- **TaskScout Cloud (multi-user, hosted, `--access cloud`).** Hosted multi-subscriber MCP service in Stockholm, isolated inside confidential, hardware-attested infrastructure so that tasks, metadata, and sync credentials remain strictly private — even from TaskScout LLC and other subscribers. While TaskScout itself is open source (AGPLv3), the TaskScout Cloud multi-tenant hosting infrastructure is proprietary; see [Open source and TaskScout Cloud](index.md#open-source-and-taskscout-cloud).

### Local HTTP listener (self-hosted, single user)

The self-hosted HTTP option is designed for a **single user** on a personal machine. It binds strictly to loopback (`127.0.0.1`, `::1`, or `localhost`) and rejects non-loopback hosts.

```sh
curl -fsSL https://taskscout.org/install.sh | bash -s -- \
  --access local-http --http-port 8765 --install-service
```

Use `--no-service` instead of `--install-service` to run the launcher manually without creating a background service. On macOS, `--install-service` configures a `launchd` agent (`~/Library/LaunchAgents/org.taskscout.mcp-http.plist`); on Linux, it configures a `systemd --user` unit (`~/.config/systemd/user/taskscout-mcp-http.service`).

Standard web/mobile ChatGPT and claude.ai sessions cannot reach `http://127.0.0.1:<port>/mcp` directly. This limitation comes from the AI services' own architecture: those sessions run the MCP client in the provider's cloud, so the services cannot reach `127.0.0.1` on a personal computer without a public HTTPS bridge—or a local client (such as Codex, Claude Code, Claude Desktop, or OpenCode) running on that machine. To connect from standard web/mobile chats:

- Place an **HTTPS bridge** reachable by the AI service in front of `http://127.0.0.1:<port>/mcp` (for example, Cloudflare Tunnel, Tailscale Funnel, or a reverse proxy).
- Never expose an unauthenticated listener publicly. Enforce authentication at the bridge or proxy layer (ChatGPT and claude.ai custom connectors generally expect **OAuth 2.1**).

### TaskScout Cloud (hosted)

**TaskScout Cloud** supports **multiple users**, with each account securely isolated so every user's tasks, metadata, and sync credentials remain strictly private.

Advantages over self-hosting:

- Works directly in standard **ChatGPT and claude.ai web/mobile chats** with no tunnel, bridge, or reverse proxy to configure.
- **Always available:** your local computer does not need to stay powered on or online.
- **Managed HTTPS, OAuth 2.1, and updates** with no local background service to maintain.
- Syncs with your existing Taskwarrior data via your configured sync backend (such as WingTask).

```sh
curl -fsSL https://taskscout.org/install.sh | bash -s -- --access cloud
```

The installer prints the TaskScout Cloud setup steps while keeping local `stdio` MCP client registration available on this computer.

To use Taskwarrior from your terminal alongside TaskScout Cloud and keep an automated daily local backup, [set up local Taskwarrior sync with recurrence disabled](cloud-local-sync.md).

To connect remotely via an existing AI client, choose `--access agent`; for local access choose `--access local`. These flags work for unattended installations too.

## Dedicated MCP tools

When `uv` is on your PATH, the installer registers the TaskScout tools with Codex, Claude Code, and OpenCode when it finds them. Restart the client after installing. If the installer reports that `uv` is missing, install it and rerun the installer.

For any stdio MCP client, use this command with the actual server installation path:

```sh
uv run --no-project --with mcp==1.30.0 python "$HOME/.local/share/taskscout/mcp/scripts/taskscout_mcp.py"
```

If you use `XDG_DATA_HOME`, substitute that directory for `$HOME/.local/share`.

In OpenCode 2, TaskScout tools work in existing agents such as Build. If you prefer a focused primary agent, pass `--install-agent` (or answer yes when prompted interactively) to optionally register the **task** agent (in the terminal, `opencode run --agent task "What's on my agenda today?"`). If `task` is already taken by another agent, the installer automatically falls back to `task-2`, `task-3`, and so on. Similarly, if the MCP server key `taskscout` is already taken, it falls back to `taskscout-2`, `taskscout-3`, and so on. The optional focused agent loads compact instructions and a focused tool set. Use `--no-agent` to keep it skipped in unattended runs.

Using OpenCode with LM Studio? See [Models and tools](models-and-tools.md#running-taskscout-locally) for setup and reply troubleshooting.

## Update TaskScout

Run the same command to update TaskScout. The installer keeps a backup of the previous copy, and your Taskwarrior data, sync settings, and private metadata stay in place.

The installer stores non-secret access choices in `${XDG_CONFIG_HOME:-$HOME/.config}/taskscout/installer.conf`. Subsequent installations reuse those access choices. Use `--reconfigure` in a terminal to revisit access settings, or provide explicit access options as shown above. Use `--non-interactive` for an unattended upgrade that uses the saved choices.

SSH keys, passwords, and tunnel credentials are maintained by the connection provider. To discontinue an independently configured remote connection, revoke or stop it through that provider.

## Check the installed revision

The installer records the full Git commit for the installed server:

```sh
cat "${XDG_DATA_HOME:-$HOME/.local/share}/taskscout/mcp/REVISION"
```

For an update check, compare the recorded hash with the first field in this command’s output.

```sh
git ls-remote https://github.com/taskscout/taskscout.git refs/heads/main
```

The file records the downloaded commit, so local edits can still differ from that commit.
