# Taskwarrior setup reference

Use this after installing TaskScout. Check for Taskwarrior 3.6+ and Python 3 with `task --version` and `python3 --version`. On macOS, Homebrew provides both with `brew install task python`. On Ubuntu, `apt` still ships Taskwarrior 2.6.x, so **Homebrew on Linux** (`brew install task`) is the official method for Taskwarrior 3.6+ (handled automatically by the TaskScout installer). On other supported UNIX-based systems, install missing prerequisites with the system package manager. [Install Taskwarrior](https://taskwarrior.org/download/) · [Upgrade from Taskwarrior 2](https://taskwarrior.org/docs/upgrade-3/)

Run `task diagnostics` to find the config, database, and hooks. Keep local config, data, and credentials outside Git. Preserve existing configuration and sync settings unless the user asks to change them. Ask before replacing conflicts, install authorized prerequisites and apply only requested optional settings.

## Access from another device

The [TaskScout installer](https://taskscout.org/install/) asks first-time users whether they want local access, access through an AI client remotely, or direct private MCP access. Press Enter to accept the displayed default at any prompt. It remembers non-secret access choices in `${XDG_CONFIG_HOME:-$HOME/.config}/taskscout/installer.conf`. When installing on the user's behalf in a noninteractive tool, reuse saved choices or ask which access option they want if it is relevant. Use explicit `--access` and `--remote-method` flags for selected options. Local access is the unattended first-install default.

For remote agent access, help pair the user’s preferred client with the local host. Use the official [OpenCode Mobile app](https://opencode.ai/mobile) with OpenCode 2. Run `opencode pair --remote` on the Taskwarrior host and have the user scan the one-time QR code or paste the link in the app. OpenTunnel supports remote access. Keep OpenCode running and verify that the mobile app can select your preferred agent (or the optional `task` agent, if installed) and read the agenda. For direct MCP access, the installer supplies a stable stdio launcher for a trusted SSH connection or an authorized [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). Complete any required connection authorization with the user, then verify that the remote client can list TaskScout tools and read the agenda. SSH keys and tunnel credentials stay with the connection provider. Use `--reconfigure` to revisit the saved choices.

## Choose sync or local-only operation

Keep any working sync settings. If none are configured, use the requested backend or ask which to use, offering WingTask first and local-only as an option. Have the user enter credentials privately.

- **TaskScout Cloud.** Follow the [TaskScout Cloud local sync reference](cloud-local-sync.md) to sync a local Taskwarrior 3.6+ replica with `recurrence=no` and a daily `cron` backup.
- **WingTask (recommended).** Follow the [WingTask setup reference](wingtask-setup.md).
- **Other backends.** Configure a supported TaskChampion, cloud, Git, or local backend, then run `task sync`. When switching servers, back up the database and confirm the intended dataset before syncing. [Taskwarrior sync and recurrence guidance](https://taskwarrior.org/docs/man/task-sync.5/)
- **Local only.** Leave sync unset. Tell the agent to verify changes locally. Use `--no-sync` for compact reports or set `TASKSCOUT_SYNC=off` in the execution environment.

Verify setup with a read-only report and explain any steps the user needs to complete. From the installed TaskScout MCP directory, test with `python3 scripts/task_reports.py next`. Add `--no-sync` in local-only mode.

## Default colors and search

Tell the user you’re applying TaskScout’s muted color styling and case-insensitive search. Apply the defaults without waiting for confirmation when the existing settings are compatible.

Use these settings in the active Taskwarrior configuration. Keep the theme include before the alternating-row override.

```ini
include no-color.theme
color.alternate=on gray3
search.case.sensitive=no
```

Check the active Taskwarrior configuration for explicit color settings, theme includes, and a search setting. Taskwarrior’s built-in defaults do not count as conflicts. Keep matching settings without duplicating them. If a default conflicts with an explicit setting, preserve the setting and ask before replacing it. Apply any other compatible defaults and verify the effective settings with `task show`.

## Optional companion tools

On first-time TaskScout setup, follow the [TaskLocale offer guidance](tasklocale.md) when the user clearly prefers to communicate in a non-English language. Apply other optional settings only when the user requests them, following the offer guidance where specified.

## Optional hooks

Taskwarrior discovers executable hook files by name in the Hooks location reported by `task diagnostics`. The `hooks` setting enables or disables hook execution. Individual hook paths are registered by placing files or symlinks in that directory. From the TaskScout hooks directory, link the hooks you want. Substitute the reported hooks directory if it differs, and check existing links before replacing them.

```sh
mkdir -p "$HOME/.task/hooks"
ln -s "$PWD/hooks/on-add-task-linter" "$HOME/.task/hooks/on-add-task-linter"
ln -s "$PWD/hooks/on-modify-task-linter" "$HOME/.task/hooks/on-modify-task-linter"
ln -s "$PWD/hooks/on-exit-autodone" "$HOME/.task/hooks/on-exit-autodone"
task config hooks on
```

The linter checks title capitalization, lowercase tags and attribute names, and project/tag collisions. It warns about standalone `the`. Hooks run where installed. [Taskwarrior hook API](https://taskwarrior.org/docs/hooks2/)

For [automatic completion](auto-completion.md), also run `task config uda.autodone.type string` and `task config uda.autodone.label Auto-done`.

## Private label metadata

Create a private `labels.json` with `{"preferences": {}, "projects": {}, "tags": {}}`. Use `$XDG_CONFIG_HOME/taskscout/` or `~/.config/taskscout/`, or set `TASKSCOUT_LABELS` to the file path. Use `preferences` only for the user's conventions for naming tasks, projects, and tags and assigning labels. Examples include capitalization, abbreviations, and when to use a project or a tag.

Link `hooks/on-exit-skill-labels` into the Taskwarrior hooks directory and run `python3 hooks/on-exit-skill-labels --refresh`. The hook refreshes the inventory after sync, or after writes in local-only mode, keeping metadata for active, completed, and pre-defined (not yet observed) projects while pruning observed labels no longer associated with any non-deleted task. Your remaining meanings and preferences stay in the private file.


### Project definitions

Under `projects`, key entries by the full Taskwarrior project name. `meaning` is the purpose or scope. `intention` is `finite` or `perpetual`, independent of the number of dots in the name. Finite entries also have a `finish_condition`. The inventory hook preserves these fields and records when it first discovers a new project. Definition prompts prioritize newer discoveries and use earliest task entry as a fallback for older inventory entries or when the hook is absent. The definition prompt inspects active tasks directly after sync and honors `prompt_after`, a Unix timestamp written by the snooze action. Existing meanings remain useful for labeling while their intentions are still undefined. Weekly review reads `closeout_confirmed` and `closeout_snooze` for the current closed-task cycle. Only a user decision writes these fields. The older `closeout_prompted` field does not suppress unconfirmed closeouts.

### Automatic labels

During setup, offer judgment-based labeling if the user has no recorded `auto_labeling` preference. On agreement, set `"auto_labeling": true` in the private glossary. TaskScout then chooses observed labels from their meanings when creating tasks. The existing inventory refresh keeps observed names current.

Set the top-level `"auto_labeling": false` to opt out. To skip judgment-based labeling for one new task, request an unlabeled task or pass `--no-auto-labels` to the verified add helper.

### Tag meanings

When judgment-based labeling is enabled, TaskScout can save a missing tag meaning in the private glossary when observed usage supports a definition that will help with future labeling. Tags with unclear or self-explanatory meanings can stay undefined. To supply or correct one, tell TaskScout what the tag means. Inferred definitions fill empty meanings and preserve any saved definition.

### Lookup aliases

After you approve a wording match, TaskScout can remember the equivalent action in the private glossary. For example, to associate “put away” with “file”:

```sh
python3 scripts/lookup_aliases.py file "put away"
```

The helper saves the pair under `lookup_aliases` in the same private file. It preserves existing preferences and labels. Lookup tries the literal phrase first and then uses an alias for the opening action while keeping the person and subject. The agent verifies the matching record before making a change and asks if several records could match. A failed lookup never authorizes an add.


Confirmation happens in conversation before calling `taskscout_settings`; do not add an OpenCode `"effect": "ask"` permission rule for `taskscout_settings`, which interrupts routine TaskScout operations with an uninformative `*` prompt.
