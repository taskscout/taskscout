# TaskScout Cloud local sync

Help a TaskScout Cloud user connect a local Taskwarrior 3.6+ client as a synced local backup, disable local recurrence so TaskScout Cloud stays the primary Taskwarrior instance, and automate a daily sync with `cron`. Public guide: [Sync TaskScout Cloud locally](https://taskscout.org/cloud-local-sync/).

## Security and data-safety rules

- **Keep secrets out of chat and shell history.** Never ask the user to paste `sync.encryption_secret` into chat, never print secrets to output or logs, and do not pass `sync.encryption_secret` on the command line (for example via `task config`), which stores it in shell history.
- **Keep sync settings in a separate `chmod 600` included file** (`${XDG_CONFIG_HOME:-$HOME/.config}/task/taskscout-cloud.rc`), not directly in `~/.taskrc`, so secrets stay out of dotfiles repositories and `include` at the end of `taskrc` overrides earlier recurrence defaults.
- **Disable recurrence before the first `task sync`.** TaskScout Cloud is the primary replica and generates recurring task occurrences. Leaving recurrence enabled locally risks duplicate occurrences. With `recurrence=no`, the user can still view, edit, and complete recurring tasks locally and receives new occurrences on sync.
- **Guard existing local tasks.** Always check `task count` (or existing Taskwarrior data) before syncing. Running `task sync` on a non-empty local database merges those tasks into TaskScout Cloud—and if the database was synced with another TaskChampion server, syncing directly will fail on foreign `base_version` history. Ask whether the user wants an isolated profile (`TASKRC="$HOME/.taskrc-cloud"` and `TASKDATA="$HOME/.task-cloud"`) or wants to migrate their existing database into TaskScout Cloud.

## Choose the workflow for this chat

### Chat without local shell access (for example, TaskScout Cloud in ChatGPT or claude.ai)

1. Ask the user’s operating system (macOS, Ubuntu/Linux, or FreeBSD) and whether they already have local Taskwarrior tasks they want to keep separate.
2. Give copy-pasteable terminal commands tailored to their OS and profile choice:
   - Check `task --version` (3.6+ required; `brew install task` on macOS and via Homebrew on Linux on Ubuntu, where `apt` still ships 2.6.x).
   - Write `recurrence=no` and `sync.server.*` into `${XDG_CONFIG_HOME:-$HOME/.config}/task/taskscout-cloud.rc` (`umask 077`) using `stty -echo` and `IFS= read -r` so the secret is never echoed or saved in shell history, then append `include` to the end of their `taskrc` (or create `~/.taskrc-cloud` + `~/.task-cloud` if isolated).
   - Have the user verify `task _get rc.recurrence` prints `no` **before** running `task sync` and `task count`.
   - Give the exact `crontab -e` snippet with `PATH` including Homebrew and standard directories plus the daily `task rc.recurrence=no rc.confirmation=off sync` entry, and link `https://taskscout.org/cloud-local-sync/`.

### Local agent with shell access (for example, Codex, Claude Code, or OpenCode Build)

1. **Pre-flight:** Check OS, `task --version` (require 3.6+; install/upgrade only with user approval), `command -v task`, active `taskrc` via `task diagnostics`, and whether existing local tasks exist (`task count`). If local tasks exist, stop and ask whether to merge (after backing up) or isolate with `TASKRC`/`TASKDATA`.
2. **Configure privately:** Create `${XDG_CONFIG_HOME:-$HOME/.config}/task/taskscout-cloud.rc` with mode `0600`, `recurrence=no`, and `sync.server.url=https://sync.taskscout.org`. Leave placeholders for `sync.server.client_id` and `sync.encryption_secret` for the user to fill in privately (or give them the `stty -echo` terminal snippet so secrets never enter tool arguments or chat transcripts). Append `include ${XDG_CONFIG_HOME:-$HOME/.config}/task/taskscout-cloud.rc` to the end of the active `taskrc` (or set up `~/.taskrc-cloud` and `chmod 700 ~/.task-cloud` if isolated).
3. **Verify before syncing:** Confirm `task _get rc.recurrence` prints `no` (with `TASKRC`/`TASKDATA` if isolated). Once the user confirms their credentials are saved, run `task sync` and verify `task count` (if connected to TaskScout Cloud MCP, cross-check against a read-only TaskScout report).
4. **Add the daily cron job:** Inspect `crontab -l` first and preserve all existing entries. Ensure `PATH` includes the directory reported by `command -v task` (for example `/opt/homebrew/bin:/home/linuxbrew/.linuxbrew/bin:/usr/local/bin:/usr/bin:/bin`). Add one daily entry at the user’s preferred awake hour (default `15 3 * * *` if unspecified):

```cron
PATH=/opt/homebrew/bin:/home/linuxbrew/.linuxbrew/bin:/usr/local/bin:/usr/bin:/bin
15 3 * * * mkdir -p "$HOME/.local/state/taskscout" && task rc.recurrence=no rc.confirmation=off sync >> "$HOME/.local/state/taskscout/sync.log" 2>&1
```

For an isolated profile, prepend `TASKRC="$HOME/.taskrc-cloud" TASKDATA="$HOME/.task-cloud"` before `task`. Verify the installed crontab with `crontab -l`, run the exact sync command once to confirm exit status `0`, and note that `cron` only runs while the machine is awake.

## Migrating an existing local Taskwarrior database

Use this workflow when the user already has tasks locally—from Taskwarrior 2.x, Taskwarrior 3.0–3.5, a local-only database, or another sync backend (WingTask, a TaskChampion server, S3, GCP, Git, or legacy `taskd`).

### Triage first

- **Local agent with shell access:** Inspect `task --version`, `which -a task` (to catch Ubuntu `/usr/bin/task` 2.6.x shadowing Homebrew 3.6+), `task diagnostics` (data location, `*.data` v2 files vs `taskchampion.sqlite3`, hooks, and configured `sync.*`/`taskd.*` keys without printing secrets), and `task count`.
- **Remote chat without shell access:** Ask the user to run this secret-safe check (prints only key names for `sync.*`/`taskd.*`, never values) and share the output:

  ```sh
  task --version; task count; task show | awk '/^(sync|taskd)\./ {print $1, "<set>"} /^recurrence[[:space:]]/ {print}'
  ```

### Migration steps

1. **Final old sync, backup, and export (before upgrading or editing):** If migrating from another sync server, have the user run one final `task sync` on the old backend first. Back up the existing data directory and `taskrc` (`cp -a` to `*-pre-cloud-backup`), then export tasks privately with the currently installed Taskwarrior:

   ```sh
   (umask 077 && task rc.hooks=off export > "$HOME/task-migration.json")
   ```

   Never ask the user to paste `task-migration.json` into chat. For very large multi-year histories with many deleted tasks, offer `status.not:deleted` on export so the account stays well within TaskScout Cloud’s 64 MiB checkpoint and 8 MiB request limits.
2. **Upgrade Taskwarrior to 3.6+ if `< 3.6`:** Obtain user approval before installing or upgrading packages. On Ubuntu, install 3.6+ via Homebrew on Linux (`brew install task`), confirm `which -a task` puts 3.6+ first, and suggest removing `apt`’s 2.6.x package so `cron` does not invoke it.
3. **Clean old sync settings:** Comment out or remove old `sync.*` (`sync.server.*`, `sync.gcp.*`, `sync.aws.*`, `sync.local.server_dir`, `sync.server.origin`) and legacy `taskd.*` settings in `taskrc` while preserving personal settings and UDAs. Add the `chmod 600` `taskscout-cloud.rc` (`recurrence=no` and TaskScout Cloud `sync.server.*`) via `include` at the end of `taskrc`.
4. **Cut over cleanly into a fresh database:** Move the old data directory aside (`mv "$HOME/.task" "$HOME/.task-pre-cloud-old"` and `mkdir -p -m 700 "$HOME/.task"`) so TaskChampion starts with clean sync history and no leftover TW 2 `*.data` files. Verify `task _get rc.recurrence` prints `no`, then run in order:
   1. `task rc.recurrence=no sync` (pulls any tasks already in TaskScout Cloud)
   2. `task rc.hooks=off rc.recurrence=no import "$HOME/task-migration.json"`
   3. `task rc.recurrence=no sync` (pushes imported tasks to TaskScout Cloud)
5. **Verify and clean up:** Confirm local `task count` matches TaskScout Cloud (cross-check via TaskScout MCP when available), reassure the user that classic `recur:` tasks continue working with `recurrence=no` locally, delete `$HOME/task-migration.json` only after verification passes, remind them to retire or freshly re-sync any other old devices (also with `recurrence=no`), and set up the daily `cron` job.

## Recovery and diagnostics

- **Restore after reset or 30-day inactivity wipe:** TaskScout Cloud clears inactive accounts after 30 days and recreates them on reconnect with the same credentials. Running `task rc.recurrence=no sync` from the synced local replica restores the tasks to TaskScout Cloud.
- **Duplicate recurring tasks:** Check `task _get rc.recurrence` on every local machine synced with TaskScout Cloud and confirm `recurrence=no` is active at the end of `taskrc`.
- **Cron sync failures:** Confirm `command -v task` is on the crontab `PATH`, inspect `~/.local/state/taskscout/sync.log`, and on macOS keep Taskwarrior config/data outside `Desktop`, `Documents`, and `Downloads`.
