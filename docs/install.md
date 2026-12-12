# Install TaskScout

With Git installed, run this command to install or update TaskScout on macOS or Linux.

```sh
curl -fsSL https://taskscout.gridscout.net/install.sh | bash
```

TaskScout installs in `~/.agents/skills`, a shared location that Codex, OpenCode, and other agents support. [Codex skill locations](https://developers.openai.com/api/reference/cli) · [OpenCode skill locations](https://opencode.ai/docs/skills/)

When the installer finds Claude Code on your PATH, it links the installed copy into Claude Code’s skills directory if that location is available. [Claude Code skill locations](https://code.claude.com/docs/en/skills#where-skills-live)

On first install, start a chat and say **“Use TaskScout to set up Taskwarrior.”**

Choose local-only use, WingTask sync, or another supported sync service during setup.

## Use TaskScout from your phone

**Codex.** Use the Remote tab in the ChatGPT mobile app to connect to a Codex session on your computer. [OpenAI guide](https://openai.com/index/work-with-codex-from-anywhere/)

<div class="setup-or">OR</div>

**OpenCode.** Run OpenCode on your computer and connect from your phone with the third-party app **Unofficial OpenCode Client**. [App Store](https://apps.apple.com/app/id6799246544) · [Google Play](https://play.google.com/store/apps/details?id=dev.opencode.mobile)

## Dedicated MCP tools

When `uv` is on your PATH, the installer registers the TaskScout tools with Codex, Claude Code, and OpenCode when it finds them. Restart the client after installing. If the installer reports that `uv` is missing, install it and rerun the same command.

## Check a local model’s replies

If you use OpenCode with LM Studio, ask TaskScout to check the model during setup or when raw tags appear in a reply. It uses a fabricated agenda to test the model’s reply stream. If it detects a known empty marker, it can offer to filter that marker for the affected model. [Diagnostic and setup instructions](https://github.com/jeremyreeder/taskscout/blob/main/taskscout/references/local-model-replies.md)

## Update TaskScout

Run the same command again, then start a new chat. It backs up your previous skill copy and keeps the install path stable for linked hooks. Your Taskwarrior data, sync settings, and private metadata stay in place.


## Check the installed revision

The installer prints the full Git commit and saves it with the installed skill. Use this command to read it.

```sh
cat ~/.agents/skills/taskscout/REVISION
```

For an update check, compare the recorded hash with the first field in this command’s output.

```sh
git ls-remote https://github.com/jeremyreeder/taskscout.git refs/heads/main
```

If the file is missing, run the installer again to record the revision. The file records the downloaded commit, so local edits can still differ from that commit.
