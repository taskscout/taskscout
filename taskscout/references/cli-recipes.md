# Taskwarrior CLI recipes

Pass each displayed line as a separate argument-list invocation. Continue after a pre-sync only if it succeeded. Skip sync in local-only mode. Verify after writes. Use the UUIDs from your own exported records.

## Manual use

Suggest `tasksh` when the user wants an interactive prompt for their Taskwarrior list. Enter `next` or `active` without the `task` prefix, use `review 5` to review up to five tasks, and enter `quit` to leave. For agent-driven work, call `task` directly. [Tasksh guide](https://taskwarrior.org/docs/review/)

If the user asks to install `tasksh`, use their system package manager and verify that the command is available. On macOS with Homebrew, run `brew install tasksh`. [Homebrew formula](https://formulae.brew.sh/formula/tasksh)

## Task operations

**Create and start.** Look up the title before adding. After `add`, read the new UUID from the output or find it with a filtered export. Verify the title and project before starting that UUID. Verify the `start` timestamp afterward.

```text
task sync
task project:home description.contains:lights export
task rc.verbose=new-uuid,footnote add project:home -- "Put up outdoor lights"
task sync
task 2dbf1469-14ef-4717-acc0-7a88f8ca5c50 export
task 2dbf1469-14ef-4717-acc0-7a88f8ca5c50 start
task sync
task 2dbf1469-14ef-4717-acc0-7a88f8ca5c50 export
```

**Rename.** Find the existing record, confirm its status and exact title, then modify the UUID. The UUID and task count stay the same. If an update reports zero changes, inspect the exported record.

```text
task sync
task project:home description.contains:lights export
task 0d5a9074-b812-4b1e-8260-6aea15d9aeb7 modify "Put up garden lights"
task sync
task 0d5a9074-b812-4b1e-8260-6aea15d9aeb7 export
```

**Daily recurrence.** Check for an existing matching task or series first. Read [Recurring tasks](recurrence.md). This example uses local midnight for the wait time and local end of day (23:59:59) for the first deadline.

```text
task sync
task project:recreation description.contains:Chess export
task rc.verbose=new-uuid,footnote add project:recreation wait:2026-12-03T00:00:00 due:2026-12-03T23:59:59 iter:P1D iter_type:fixed -- "Play a game of Chess"
task sync
task project:recreation description.contains:Chess export
```

Verify the iterative occurrence, including its dates, `iter` expression and `iter_type`. Initialize wait one native interval before the first deadline plus one second. Taskwarrior advances both dates on completion. A legacy classic recurrence has a template identified by a child’s `parent` field.

**Extend a dependency chain.** Export the project first and resolve each existing record. Create one missing task at a time. Verify its `depends` field before using its UUID for the next task.

```text
task sync
task project:study description.contains:chapter export
task rc.verbose=new-uuid,footnote add project:study depends:456fc4a0-63b5-4f02-a244-c8acade21b71 -- "Study sample chapter 2"
task sync
task 5439b793-0335-4261-b8af-7427ff67bdd3 export
task rc.verbose=new-uuid,footnote add project:study depends:5439b793-0335-4261-b8af-7427ff67bdd3 -- "Study sample chapter 3"
task sync
task 3cd958ce-6490-4b70-8085-95689b6592c2 export
```

## Verified Python helpers

These commands require Python 3, Taskwarrior on PATH, and a configured sync backend. Resolve the script paths relative to the installed skill. In local-only mode, use the direct Taskwarrior recipes above and skip sync.

| Request | Script and arguments |
| --- | --- |
| Undated task | `write_task.py add "Call dentist"` |
| Dated reminder | `add_reminder.py "Call dentist" tomorrow --timezone Europe/London --time 09:00` |
| Date-only deadline | `write_task.py add "Submit the annual packet" --due eoy --timezone Europe/London` |
| Deadline and reminder | `write_task.py add "File the renewal" --due eoy --wait tomorrow --wait-time 09:00 --timezone Europe/London` |
| Recurring reminder | `write_task.py add "Check the printer" --iter P3D --repeat-type fixed+ --due 2026-12-18 --due-time 09:00 --timezone America/Boise` |
| Successor in a chain | `write_task.py add "Print the signs" --depends UUID` |
| Find an open task by title | `find_open_tasks.py "Call dentist"` |
| Rename an open task | `write_task.py modify UUID --title "Reschedule the dentist appointment"` |

Run a helper through Python and pass each argument separately when the client supports it. Use the user's time zone and omit the time option for a date-only reminder. The dated reminder uses a Taskwarrior wait date. Use the direct recipes for fields the helpers do not accept.

The lookup syncs before it searches. It tries the entered spelling and lookup aliases before matching without diacritics. For direct Taskwarrior regex searches, use grouped alternatives like `task '/co(o|ö|Ö)perate/' list` or `task '/r(e|é|É)sum(e|é|É)/' list`. Check the returned description and status before passing its UUID to the write helper. The write helpers sync after each attempted write and verify the stored record. For a single write, return the verified `confirmation` verbatim. Keep its tool-generated date wording and local time. Do not add a time zone or seconds to the clock time unless the confirmation supplies them. The formatter uses the ISO date (prefixing the weekday only when Taskwarrior resolves it to the same date, 1–7 days ahead) with the supplied local clock time. For planned work, use `--scheduled` and optionally `--scheduled-time`, with `--timezone`. For a chain, give the verified order. Mention synchronization only if it fails or the result cannot be verified. Use the UUID of the immediately preceding verified task with `--depends`. Date-only deadlines use 23:59:59 and date-only reminders use 00:00:00 in the supplied time zone. An undated add with `created: false` found an existing matching task. If sync fails, report the failure and stop. If a write may have run, check the synced record before retrying.

## Undo completion or deletion

Use the UUID from the original write or look up the closed task by title. Use `completed` for undoing completion and `deleted` for undoing deletion. Confirm the exact stored title and check the closing timestamp if there are multiple matches.

```sh
python3 find_open_tasks.py --status deleted -- "Distinctive title phrase"
python3 write_task.py reopen UUID --expect-title "Exact stored title" --from-status deleted
```

The scripts sync and verify the change. For a direct CLI recovery, sync, export the verified UUID, then run `task UUID modify status:pending end:`. Sync after the attempt and export the same UUID again. Check for `status:pending` and an absent `end` field. Inspect recurrence and any successor before restoring a recurring record.

## Using the CLI recipes

Translate each example into a separate direct invocation. Treat the displayed quotes as argument delimiters and omit them from the argument values. Continue past a pre-sync only if it succeeds. After any attempted write, run the next `task sync` even if the write reports an error. Verify after a successful sync. Use the UUID returned by your own add or lookup.

For routine synced writes and lookups, use the [verified Python helpers](#verified-python-helpers). For a single verified write, use the helper’s `confirmation` text verbatim. For multiple writes, summarize the confirmed changes once. Keep command planning out of the reply.

**Direct CLI fallback for an undated task.** For “Remind me to call the dentist,” run `task rc.verbose=new-uuid,footnote add -- "Call dentist"`. Sync immediately after attempting the add when a backend is configured. Export the returned UUID and confirm the verified task in one sentence, then end the reply. Leave all omitted fields unset. Skip questions and offers about optional details before and after the add.

See [Task operations](#task-operations) when creating and starting a task, renaming, setting up recurrence, or extending a dependency chain. For hands-on use or installation of `tasksh`, see [Manual use](#manual-use).
