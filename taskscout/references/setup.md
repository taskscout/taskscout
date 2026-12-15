# Taskwarrior setup reference

Use this after installing TaskScout. Check for Taskwarrior 3.6+ and Python 3 with `task --version` and `python3 --version`. Install missing prerequisites with the system package manager. On macOS, Homebrew provides both with `brew install task python`. [Install Taskwarrior](https://taskwarrior.org/download/) · [Upgrade from Taskwarrior 2](https://taskwarrior.org/docs/upgrade-3/)

Run `task diagnostics` to find the config, database, and hooks. Keep local config, data, and credentials outside Git. Preserve existing configuration and sync settings unless the user asks to change them.

## Choose sync or local-only operation

- **WingTask (recommended).** Open **Settings → Taskwarrior Sync**. In your private Taskwarrior config, set `sync.server.url`, `sync.server.client_id`, and `sync.encryption_secret` to the supplied values, then run `task sync`. Use the same settings on each replica. [WingTask sync](https://community.wingtask.com/t/connecting-wingtask-sync-server-to-local-taskwarrior-cli/19)
- **Other backends.** Configure a supported TaskChampion, cloud, Git, or local backend, then run `task sync`. When switching servers, back up the database and confirm the intended dataset before syncing. [Taskwarrior sync and recurrence guidance](https://taskwarrior.org/docs/man/task-sync.5/)
- **Local only.** Leave sync unset. Tell the agent to verify changes locally. Use `--no-sync` for compact reports or set `TASKSCOUT_SYNC=off` in the execution environment.

From the skill directory, test with `python3 scripts/task_reports.py next`. Add `--no-sync` in local-only mode.

## Default colors and search

Tell the user you’re applying TaskScout’s muted color styling and case-insensitive search. Apply the defaults without waiting for confirmation when the existing settings are compatible.

Use these settings in the active Taskwarrior configuration. Keep the theme include before the alternating-row override.

```ini
include no-color.theme
color.alternate=on gray3
search.case.sensitive=no
```

Check for explicit color settings and theme includes, as well as an explicit search setting or the private `preferences.search_case_sensitive` preference. Taskwarrior’s built-in defaults do not count as conflicts. Keep matching settings without duplicating them. If a default conflicts with a configured setting or recorded preference, preserve it and ask before replacing it. Apply any other compatible defaults and verify the effective settings with `task show`.

## Optional hooks

Taskwarrior discovers executable hook files by name in the Hooks location reported by `task diagnostics`. The `hooks` setting enables or disables hook execution. Individual hook paths are registered by placing files or symlinks in that directory. From the skill directory, link the hooks you want. Substitute the reported hooks directory if it differs, and check existing links before replacing them.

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

Create a private `labels.json` with `{"preferences": {}, "projects": {}, "tags": {}}`. Use `$XDG_CONFIG_HOME/taskscout/` or `~/.config/taskscout/`, or set `TASKSCOUT_LABELS` to the file path.

Link `hooks/on-exit-skill-labels` into the Taskwarrior hooks directory and run `python3 hooks/on-exit-skill-labels --refresh`. The hook refreshes the inventory after sync, or after writes in local-only mode. Your meanings and preferences stay in the private file.


### Project definitions

Under `projects`, key entries by the full Taskwarrior project name. `meaning` is the purpose or scope. `intention` is `finite` or `perpetual`, independent of the number of dots in the name. Finite entries also have a `finish_condition`. The inventory hook preserves these fields and records when it first discovers a new project. Definition prompts prioritize newer discoveries and use earliest task entry as a fallback for older inventory entries or when the hook is absent. The definition prompt inspects active tasks directly after sync and honors `prompt_after`, a Unix timestamp written by the snooze action. Existing meanings remain useful for labeling while their intentions are still undefined. Weekly review reads `closeout_confirmed` and `closeout_snooze` for the current closed-task cycle. Only a user decision writes these fields. The older `closeout_prompted` field does not suppress unconfirmed closeouts.

### Automatic labels

During setup, offer judgment-based labeling if the user has no recorded `auto_labeling` preference. On agreement, set `"auto_labeling": true` in the private glossary. TaskScout then chooses observed labels from their meanings when creating tasks. The existing inventory refresh keeps observed names current.

Existing phrase rules still apply when judgment-based labeling is disabled.

For phrase rules, add an `auto_labels` object to your private `labels.json` to apply your own project and tag conventions when TaskScout creates a task with a verified add tool.

```json
{
  "auto_labels": {
    "projects": {"home.maintenance": ["water heater", "furnace filter"]},
    "tags": {"errands": ["hardware store"]}
  }
}
```

The helper matches whole phrases in the task title, ignoring case and punctuation. It uses labels already present in Taskwarrior, including historical records. An explicit project takes precedence. If rules match multiple projects, the helper leaves the project unset. Multiple known tags can match one title. The helper includes saved labels in its confirmation. Existing tasks retain their labels. To skip these rules for a new task, request an unlabeled task or pass `--no-auto-labels` to the verified add helper.

### Lookup aliases

After you approve a wording match, TaskScout can remember the equivalent action in the private glossary. For example, to associate “put away” with “file”:

```sh
python3 scripts/lookup_aliases.py file "put away"
```

The helper saves the pair under `lookup_aliases` in the same private file. It preserves existing preferences and labels. Lookup tries the literal phrase first and then uses an alias for the opening action while keeping the person and subject. The agent verifies the matching record before making a change and asks if several records could match. A failed lookup never authorizes an add.


In OpenCode, require confirmation for the glossary write by adding this rule to the configuration’s `permissions` list:

```json
{"action":"taskscout_save_alias","resource":"*","effect":"ask"}
```
