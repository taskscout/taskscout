# Set up Taskwarrior

Use Taskwarrior 3.6 or later for all recipes, including chained recurrence, and Python 3 for compact reports and the optional hooks. Install both with your package manager. On macOS with Homebrew, run `brew install task python`. On other platforms, check that the installed version is current with `task --version`. Run `task diagnostics` to locate the configuration, database, and hooks directory. Keep all three outside the skill repository. [Official Taskwarrior installation](https://taskwarrior.org/download/) · [Upgrade from Taskwarrior 2](https://taskwarrior.org/docs/upgrade-3/)

Install this entire `taskwarrior` directory in your agent's skill location, then enable it in the agent. Keep the subdirectories alongside `SKILL.md`. The agent needs a way to execute an executable with an argument array. Use `task` and `python3` from the same environment that holds the task database.

## Choose sync or local-only operation

- **WingTask (recommended).** In WingTask, open **Settings → Taskwarrior Sync**. Copy the sync URL, client ID, and encryption secret into your private Taskwarrior configuration as `sync.server.url`, `sync.server.client_id`, and `sync.encryption_secret`. Use the same values on each device that shares the list. Then run `task sync` and check that the lists agree. If you're switching servers with existing data, back it up and confirm the intended dataset before the first sync. [Official WingTask connection guide](https://community.wingtask.com/t/connecting-wingtask-sync-server-to-local-taskwarrior-cli/19)
- **Another backend.** Use any backend supported by your Taskwarrior version, including another TaskChampion server, local sync, cloud storage, or Git. Configure it through Taskwarrior, then run `task sync`. The skill and compact report script use your configured backend. On a multi-client setup, follow the Taskwarrior recurrence guidance to avoid duplicate instances. [Official Taskwarrior synchronization guide](https://taskwarrior.org/docs/man/task-sync.5/)
- **Local only.** Leave sync settings unset and tell the agent this database is local-only. Use `--no-sync` with the compact report script or set `TASKWARRIOR_SKILL_SYNC=off` in its execution environment. Omit sync calls in direct recipes and verify changes against the local export. The database stays usable offline.

Enter credentials privately in your configuration. Keep the client ID, encryption secret, API tokens, populated configuration, and databases out of Git, terminal transcripts shared with others, and agent prompts.

## Optional hooks

The skill bundles two add/modify linter entry points and one auto-completion hook. Install the hooks on each Taskwarrior client that should enforce them. Run `task diagnostics` and use the reported hooks directory. For a default installation, from the skill directory:

```sh
mkdir -p "$HOME/.task/hooks"
ln -s "$PWD/hooks/on-add-task-linter" "$HOME/.task/hooks/on-add-task-linter"
ln -s "$PWD/hooks/on-modify-task-linter" "$HOME/.task/hooks/on-modify-task-linter"
ln -s "$PWD/hooks/on-exit-autodone" "$HOME/.task/hooks/on-exit-autodone"
```

For a different hooks directory, substitute that directory for `$HOME/.task/hooks`. Existing hooks can be kept. If a destination name already exists, inspect it before replacing it. Keep the skill checkout at a stable location so the links resolve.

Enable hooks and define the user-defined attribute if you install auto-completion:

```sh
task config hooks on
task config uda.autodone.type string
task config uda.autodone.label Auto-done
task diagnostics
```

The linter rejects descriptions that begin without a capital, uppercase stored tags and attribute names, and new tag/project name collisions. It warns on standalone `the`. Existing tasks can still be completed. Auto-completion is opt-in per parent via `autodone:yes`. See [auto-completion](auto-completion.md) for its trigger behavior. Hook enforcement happens on the Taskwarrior clients where the hooks run. [Official hook documentation](https://taskwarrior.org/docs/hooks2/)

For a local sanity check, run the compact report with `python3 scripts/task-reports.py next` from the skill directory. Add `--no-sync` if you chose a local-only setup.

## Private label metadata

Keep label meanings and naming preferences outside the repository. The optional inventory hook uses `$XDG_CONFIG_HOME/taskwarrior-skill/labels.json` or `~/.config/taskwarrior-skill/labels.json` when XDG is unset. To choose a different private file, set `TASKWARRIOR_SKILL_LABELS` in the execution environment. For example:

```json
{
  "preferences": {},
  "projects": {"example": {"meaning": "Example work"}},
  "tags": {}
}
```

Create the file with permissions limited to your account. From the skill directory, link `hooks/on-exit-skill-labels` into Taskwarrior’s hooks directory under the same name. To initialize the inventory, run `python3 hooks/on-exit-skill-labels --refresh`. The hook refreshes after a successful sync, or after local writes when `TASKWARRIOR_SKILL_SYNC=off`. It marks whether each label appears in the inventory, retains known meanings and preferences, and leaves new meanings blank. The inventory includes historical records. Use that file for your customary names instead of adding them to the published skill.
