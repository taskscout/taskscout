# Sync TaskScout Cloud locally

Connect a local Taskwarrior 3 client to [TaskScout Cloud](https://cloud.taskscout.org) for command-line access and a synced local backup. **TaskScout Cloud stays your primary Taskwarrior instance** and handles recurring tasks. Your local client disables recurrence so it never creates duplicate occurrences, and a daily `cron` job keeps your local copy up to date.

TaskScout Cloud clears inactive accounts after 30 days and recreates them automatically when you reconnect with the same credentials. Keeping a synced local replica lets you restore your tasks with `task sync` if an account is ever reset or cleared.

You can follow these steps yourself or ask in an AI chat:

> Help me set up a local Taskwarrior sync with TaskScout Cloud, disable local recurrence, and add a daily cron job.

## Prerequisites

- **Taskwarrior 3.6 or later.** Check with `task --version`.
  - **macOS:** `brew install task`
  - **Ubuntu:** `apt` still ships Taskwarrior 2.6.x, which cannot sync with TaskScout Cloud. Install Taskwarrior 3.6+ with **Homebrew on Linux** (`brew install task`).
  - **Other UNIX-based systems:** Install Taskwarrior 3.6+ from your package manager or see [Install Taskwarrior](https://taskwarrior.org/download/).
- **Your TaskScout Cloud sync credentials** from [cloud.taskscout.org](https://cloud.taskscout.org): `sync.server.url`, `sync.server.client_id`, and `sync.encryption_secret`. Keep `sync.encryption_secret` private—never paste it into an AI chat, commit it to Git, or pass it on the command line where shell history records it.

## Check for existing local tasks

Before configuring sync, check whether Taskwarrior already has local tasks:

```sh
task count
```

Running `task sync` on a non-empty local database merges those local tasks into TaskScout Cloud.

- If the count is `0`, use your default Taskwarrior profile below.
- If you already have local tasks and want to keep TaskScout Cloud separate, use an isolated profile (`TASKRC="$HOME/.taskrc-cloud"` and `TASKDATA="$HOME/.task-cloud"`) in the steps below.
- If you want to **move your existing local tasks into TaskScout Cloud**—whether from an older Taskwarrior version, a local-only database, or another sync backend such as WingTask or `taskd`—follow [Migrate an existing local Taskwarrior database](#migrate-an-existing-local-taskwarrior-database) first.

## Configure sync and disable recurrence

Store your TaskScout Cloud sync settings and `recurrence=no` in a separate private config file (`chmod 600`), then include it from the **end** of your Taskwarrior config. Keeping it separate prevents `sync.encryption_secret` from leaking into dotfiles repositories and ensures `recurrence=no` takes effect **before** your first sync.

Run this command in your terminal so your secret is read privately without entering shell history:

```sh
mkdir -p "${XDG_CONFIG_HOME:-$HOME/.config}/task"
printf 'TaskScout Client ID: ' && IFS= read -r TS_CLIENT_ID
printf 'TaskScout Encryption Secret: ' && stty -echo && IFS= read -r TS_SECRET; stty echo; printf '\n'
(
  umask 077
  cat > "${XDG_CONFIG_HOME:-$HOME/.config}/task/taskscout-cloud.rc" <<EOF
# TaskScout Cloud secondary local replica
recurrence=no
sync.server.url=https://sync.taskscout.org
sync.server.client_id=${TS_CLIENT_ID}
sync.encryption_secret=${TS_SECRET}
EOF
)
unset TS_CLIENT_ID TS_SECRET
```

Then include the file at the end of your Taskwarrior configuration:

- **Default profile** (append to `~/.taskrc`, or `${XDG_CONFIG_HOME:-$HOME/.config}/task/taskrc` if you use XDG):

  ```sh
  printf '\ninclude %s\n' "${XDG_CONFIG_HOME:-$HOME/.config}/task/taskscout-cloud.rc" >> "$HOME/.taskrc"
  ```

- **Isolated profile** (keeps an existing local Taskwarrior database untouched):

  ```sh
  mkdir -p -m 700 "$HOME/.task-cloud"
  (
    umask 077
    cat > "$HOME/.taskrc-cloud" <<EOF
  data.location=$HOME/.task-cloud
  include ${XDG_CONFIG_HOME:-$HOME/.config}/task/taskscout-cloud.rc
  EOF
  )
  ```

  With an isolated profile, prefix local commands with `TASKRC="$HOME/.taskrc-cloud" TASKDATA="$HOME/.task-cloud"` (or add a shell alias such as `alias task-cloud='TASKRC="$HOME/.taskrc-cloud" TASKDATA="$HOME/.task-cloud" task'`).

### Why disable recurrence locally

TaskScout Cloud runs as your primary Taskwarrior instance and generates recurring task occurrences. If a synced local client also leaves recurrence enabled, both replicas can generate duplicate occurrences. With `recurrence=no`, you can still view, edit, and complete recurring tasks locally, and new occurrences arrive when you sync.

## Verify before the first sync

Confirm that recurrence is disabled **before** running `task sync`:

```sh
task _get rc.recurrence
```

It should print `no`. (For an isolated profile, prepend `TASKRC="$HOME/.taskrc-cloud" TASKDATA="$HOME/.task-cloud"`.)

Now run your initial sync and confirm your tasks arrived:

```sh
task sync
task count
```

## Migrate an existing local Taskwarrior database

Use this path when you already have tasks in a local Taskwarrior database—including **Taskwarrior 2.x**, **Taskwarrior 3.0–3.5**, a local-only database, or a database synced with another backend (such as WingTask, a self-hosted TaskChampion server, S3, GCP, Git, or legacy `taskd`).

Why a clean export/import cutover is needed:

- **Taskwarrior 2.x** stores tasks in `*.data` files and uses legacy `taskd` sync, which is incompatible with TaskScout Cloud.
- **Taskwarrior 3.0–3.5** uses TaskChampion, but lacks Taskwarrior 3.6’s native iterative recurrence (`iter` / `iter_type`) used by TaskScout Cloud.
- **Switching Taskwarrior 3 sync servers** directly on an existing `taskchampion.sqlite3` fails when the local database holds sync history (`base_version`) from a previous server. Exporting to JSON and importing into a fresh Taskwarrior 3.6+ database preserves your tasks, UUIDs, dependencies, annotations, and timestamps while starting clean sync history.

1. **Finish any old sync, back up, and export with your current Taskwarrior:**

   If your local database currently syncs with another server (for example WingTask), run one final `task sync` there first so your local copy has the latest changes. Then back up your existing data and config and export all tasks to a private temporary file:

   ```sh
   cp -a "$HOME/.task" "$HOME/.task-pre-cloud-backup"
   cp -a "$HOME/.taskrc" "$HOME/.taskrc-pre-cloud-backup"
   (umask 077 && task rc.hooks=off export > "$HOME/task-migration.json")
   ```

   *(If you use XDG paths, substitute `${XDG_DATA_HOME:-$HOME/.local/share}/task` and `${XDG_CONFIG_HOME:-$HOME/.config}/task/taskrc`. If you have a very large multi-year history of deleted tasks, you can export only non-deleted tasks with `task rc.hooks=off status.not:deleted export > "$HOME/task-migration.json"` to stay well below TaskScout Cloud’s 64 MiB account checkpoint limit.)*

2. **Upgrade Taskwarrior to 3.6 or later (if `< 3.6`):**

   - **macOS:** `brew upgrade task` (or `brew install task`).
   - **Ubuntu:** Install Taskwarrior 3.6+ via **Homebrew on Linux** (`brew install task`), then check `which -a task` and `task --version` to verify 3.6+ comes first on `PATH`. Consider removing the older `apt` Taskwarrior 2.6.x package (`sudo apt remove taskwarrior`) so `cron` never runs it by mistake.
   - **Other UNIX-based systems:** Upgrade Taskwarrior to 3.6+ via your package manager.

3. **Remove old sync settings and connect TaskScout Cloud:**

   Comment out or remove any old `sync.*` settings (`sync.server.*`, `sync.gcp.*`, `sync.aws.*`, `sync.local.server_dir`, `sync.server.origin`) and legacy `taskd.*` settings in your `taskrc`, keeping your personal preferences and any custom UDA definitions. Then complete [Configure sync and disable recurrence](#configure-sync-and-disable-recurrence) for the default profile.

4. **Import into a fresh local database and sync:**

   Move the old data directory aside so Taskwarrior creates a clean TaskChampion database without foreign sync history or leftover v2 `*.data` files, verify `recurrence=no`, pull any tasks already on TaskScout Cloud, import your JSON export, and push:

   ```sh
   mv "$HOME/.task" "$HOME/.task-pre-cloud-old"
   mkdir -p -m 700 "$HOME/.task"
   task _get rc.recurrence
   task rc.recurrence=no sync
   task rc.hooks=off rc.recurrence=no import "$HOME/task-migration.json"
   task rc.recurrence=no sync
   ```

   Confirm `task _get rc.recurrence` prints `no` before running the sync and import commands. Classic `recur:` tasks from Taskwarrior 2 or earlier 3.x releases import and continue working in Taskwarrior 3.6 and TaskScout Cloud, and `recurrence=no` prevents your local client from creating duplicates.

5. **Verify, clean up, and automate daily sync:**

   - Check `task count` locally and verify your tasks appear in TaskScout Cloud chat.
   - Remove the plaintext export file once verified: `rm "$HOME/task-migration.json"`. Keep your pre-migration backup directory until you are confident everything transferred cleanly.
   - Retire old WingTask/`taskd` replicas, or reconnect any other devices using fresh empty Taskwarrior 3.6+ databases with `recurrence=no`.
   - Follow [Automate a daily sync with cron](#automate-a-daily-sync-with-cron) below.

## Automate a daily sync with cron

Use `cron` to keep your local Taskwarrior replica synced once a day. Choose an hour when your computer is normally awake.

1. Open your user crontab:

   ```sh
   crontab -e
   ```

2. Set `PATH` so `cron` can find `task` (including Homebrew paths on macOS and Ubuntu), then add a daily sync line passing `rc.recurrence=no` as defense in depth.

   **Default profile:**

   ```cron
   PATH=/opt/homebrew/bin:/home/linuxbrew/.linuxbrew/bin:/usr/local/bin:/usr/bin:/bin
   15 3 * * * mkdir -p "$HOME/.local/state/taskscout" && task rc.recurrence=no rc.confirmation=off sync >> "$HOME/.local/state/taskscout/sync.log" 2>&1
   ```

   **Isolated profile:**

   ```cron
   PATH=/opt/homebrew/bin:/home/linuxbrew/.linuxbrew/bin:/usr/local/bin:/usr/bin:/bin
   15 3 * * * mkdir -p "$HOME/.local/state/taskscout" && TASKRC="$HOME/.taskrc-cloud" TASKDATA="$HOME/.task-cloud" task rc.recurrence=no rc.confirmation=off sync >> "$HOME/.local/state/taskscout/sync.log" 2>&1
   ```

3. Verify the saved schedule and test the exact command once in your terminal:

   ```sh
   crontab -l
   mkdir -p "$HOME/.local/state/taskscout" && task rc.recurrence=no rc.confirmation=off sync >> "$HOME/.local/state/taskscout/sync.log" 2>&1
   tail -n 20 "$HOME/.local/state/taskscout/sync.log"
   ```

`cron` only runs while the machine is awake. After long periods asleep or offline, run `task sync` manually when you return.

## Recovery and troubleshooting

- **Restore tasks to TaskScout Cloud:** If your cloud account is ever reset or cleared after 30 days of inactivity, reconnect with your saved credentials and run `task rc.recurrence=no sync` from your synced local machine to upload your local replica back to the cloud.
- **Duplicate recurring tasks:** Run `task _get rc.recurrence` on every local machine synced with TaskScout Cloud. If it does not print `no`, move the `include` line for `taskscout-cloud.rc` to the end of your `taskrc`.
- **Cron cannot find `task` or fails silently:** Run `command -v task` and make sure its directory appears in your crontab’s `PATH`, then inspect `~/.local/state/taskscout/sync.log`. On macOS, keep `~/.config/task` and `~/.task` in standard home locations (not inside `Desktop`, `Documents`, or `Downloads`).
