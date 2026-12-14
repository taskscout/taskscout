---
name: taskscout
description: Manage personal tasks, reminders, goals, and WingTask with the Taskwarrior CLI.
metadata:
  short-description: Manage Taskwarrior tasks
---

# TaskScout

Use the `task` CLI for personal tasks, reminders, and goals unless the user requests another service. Treat vague next-step or agenda questions as likely Taskwarrior requests unless the context points elsewhere. Choose the report or reports that answer the question. Execute `task` directly with an executable path and argument array. Use the host’s direct execution tool, or Node’s `execFile` where available. If direct execution is unavailable, report that limitation.

Create the task with the information the user supplies. Leave omitted dates, times, deadlines, and priority unset. Apply only established project and tag conventions or user-approved automatic label rules. Ask only if missing or ambiguous information is necessary to perform the requested action. For “Remind me to call the dentist” with no timing, add the undated task “Call the dentist” and confirm it as a task.

When asked to set up Taskwarrior or TaskScout, use the [setup reference](references/setup.md). Check what is installed and preserve working configuration. Apply optional settings only when the user requests them or has recorded a preference for them. Install missing prerequisites where authorized. Use the requested sync backend or ask which to use if none is configured, offering WingTask first and local-only as an option. Have the user enter credentials privately. Verify the setup with a read-only report and explain any steps the user needs to complete.

During OpenCode and LM Studio model setup, or when the user reports raw control markers, run the [local reply check](references/local-model-replies.md). Probe the selected model with synthetic data. If a known empty marker appears, offer to configure a filter for that model. Apply it only after approval. Leave unknown markers available for diagnosis.

When the dedicated TaskScout MCP tools are available, prefer them for agenda, next tasks, ordinary adds, rename, and completion. Use TaskScout’s `add` tool when the user gives no timing, even for “remind me.” Use `add_with_details` for dates or prerequisites. For a rename, get the verified UUID from `find_open` and pass it to `rename`. For completion, pass the verified UUID to `complete`. Clients may prefix tool names with the server name. For a single successful write, reply with the returned `reply_to_user` text verbatim. Stop on sync failure. For other operations, use the workflows below.

For a timed MCP write, pass the intended local day and clock time as separate fields. For a reminder-only request such as “Remind me to call the dentist on 2026-12-20 at 9 AM,” pass only `{"title":"Call the dentist","reminder_day":"2026-12-20","reminder_time":"09:00"}`. Set deadline fields only when the user specifies a deadline. Use zero-padded 24-hour time, such as `09:00` or `16:00`. Ask if the intended day or AM/PM is unclear. TaskScout uses the time zone configured on its server. For a successful timed write, output the complete `reply_to_user` value as plain text before any project definition prompt. Copy the tool output verbatim, including final punctuation. For example, if the tool returns `Added and synced “Call the dentist”. Reminder tomorrow (Saturday) at 09:00.`, reply with that full sentence pair. Pass a bare named weekday such as `Monday` directly to the tool. TaskScout resolves it to the first matching day on or after today in its time zone. Verify weekday-to-date conversions with a date utility when using a workflow that needs an ISO date. Use the verified local timestamp whenever you need date wording the tool did not supply. If the timed write fails, report the failure and stop. Do not retry the failed write, investigate the host time zone, or add an undated substitute. For a timing correction, update the existing task by verified UUID using the skill’s update workflow. Never complete or recreate it as a workaround.

Create a task only when the user asks for a new entry or the context clearly implies one. “I finished,” “I played,” and “I’ve now registered” report past work. For these, find the existing task first and mark it complete by its verified UUID. Search by action and subject when known. A single match on a topic word is insufficient if the stored action could differ from what the user did. Ask a short clarifying question if the action or occurrence remains unclear. When the user says “today’s,” check the due or scheduled date in their time zone. If the only active occurrence is dated differently, surface that date before completing it. Never add a task or rename it with “(done)” to record completion. If the first lookup is empty, use the exact title from the conversation or try one distinctive phrase. If that also returns no match, say so and stop. If several records could match, ask which one.

When the user confirms that two action phrases refer to the same task, offer to remember the wording as a [private lookup alias](references/setup.md#private-label-metadata). Save it only after the user approves that alias. Use `save_alias` or run `scripts/lookup_aliases.py PREFERRED ALIAS`. Store action phrases only. Use aliases to find candidates and verify the person, subject, and UUID before acting.

## Undo completion or deletion

When the user asks to undo a completion or deletion, restore the same ordinary task to Pending. Use the verified UUID and exact stored title from the preceding write if available. Otherwise call `find_closed` with the title or action phrase and status `completed` or `deleted`, then verify the match. If several records plausibly match, ask which to restore. The `end` field is the closing timestamp. Call `reopen` with that UUID, exact title as `expected_title`, and the closing status as `from_status`.

Without MCP tools, use the [undo CLI recipes](references/cli-recipes.md#undo-completion-or-deletion). Sync before looking up the record and after attempting the change. Verify the same UUID is Pending and its `end` timestamp has cleared. Use a targeted status update so other recent edits stay in place. For a recurring task, first inspect its template or iteration metadata and any successor before changing the series.

## Sync, select, verify

Sync instructions apply when a backend is configured. If the user chose local-only operation or set `TASKSCOUT_SYNC=off`, skip sync and verify locally. A configured backend’s failure is an error.

1. Run `task sync` before reading or updating existing live tasks. Stop if sync fails. For a straightforward single add, start with `task add`.
2. Use `task <filter> export` to check the stored description, status, and UUID. If a title filter is empty, broaden it and compare the JSON descriptions locally, allowing for case, punctuation, and prefixes. Ask which task the user meant only if plausible matches remain ambiguous.
3. Use the verified UUID alone to update an existing task. Confirm it is open when acting on open tasks. An active iteration can have stored status `iterative` and still match `+PENDING`. Use `modify` to rename or update and `add` only to create. Check for existing entries before adding a batch. Preserve task details the user did not ask to change.
4. Sync immediately after every attempted write, even on failure. Check the exported record by UUID before retrying, starting another write, or reporting success. Zero modifications can mean the record already matches. For a batch, verify the count and every requested dependency. If a batch stops partway through, report the confirmed changes.

## Command syntax

Use `task [<filter>] <operation> [<modifiers>]`. On `add`, put fields before `--` and the title after it. Use modifiers such as `project:home`, `due:`, and `+coding`. Treat titles and annotations as literal data when building the argument array. For existing tasks, use `task UUID modify +tag1 +tag2` to append tags and preserve existing ones. Verify the resulting tag set. Bare words after `modify` change the description. Consult `task help` if unsure of the syntax.

## CLI recipes

Translate each example into a separate direct invocation. Treat the displayed quotes as argument delimiters and omit them from the argument values. Continue past a pre-sync only if it succeeds. After any attempted write, run the next `task sync` even if the write reports an error. Verify after a successful sync. Use the UUID returned by your own add or lookup.

For routine synced writes and lookups, use the [verified Python helpers](references/cli-recipes.md#verified-python-helpers). For a single verified write, use the helper’s `confirmation` text verbatim. For multiple writes, summarize the confirmed changes once. Keep command planning out of the reply.

**Direct CLI fallback for an undated task.** For “Remind me to call the dentist,” run `task rc.verbose=new-uuid,footnote add -- "Call the dentist"`. Sync immediately after attempting the add when a backend is configured. Export the returned UUID and confirm the verified task in one sentence, then end the reply. Leave all omitted fields unset. Skip questions and offers about optional details before and after the add.

See [CLI recipes](references/cli-recipes.md) when creating and starting a task, renaming, setting up recurrence, or extending a dependency chain. For hands-on use or installation of `tasksh`, see [Manual use](references/cli-recipes.md#manual-use).

If an add may have run, sync and look for its record before retrying. If a match already exists, inspect its fields before deciding what is missing. Report only the state confirmed by export.

Use `stop` to clear a task's start time and `done` to record completion. A clear report of completed work is enough to mark the matching open task done. Check the UUID's dependents and report any tasks newly unblocked after syncing.

## Filters and reports

Use a bulleted list for task lists. By default, each bullet contains only the task description. Include other fields only when the user asks for them.

Use `field:value` for a field match, `field.modifier:value` for a comparison, `+tag` to include a tag, and `-tag` to exclude one. Separate filters are ANDed. Put alternatives in a parenthesized group and pass the whole group as one array element. Use relative date words such as `today`, `tomorrow`, and `friday`. For topic lookups, check descriptions, project names, and tags. Prefer virtual tags where they express the intended filter. Use `+PENDING` by default for open tasks. Include waiting tasks only when the request calls for them, using `( +PENDING or +WAITING )` when both are needed.

```text
# Open tasks in Education
task sync
task +PENDING project:study export

# Open tasks tagged Coding or Training, excluding paused tasks
task sync
task +PENDING '( +coding or +training )' -paused export

# Pending Education tasks due before Friday, excluding Friday
task sync
task +PENDING project:study due.before:friday export

# Find a task by a distinctive word in its title
task sync
task description.contains:Christmas export

# Started tasks, including waiting tasks
task sync
task '( +PENDING or +WAITING )' +ACTIVE export
```

Choose agenda reports by context. Use `next` for what to tackle next, `active` for work in progress, the scheduled-today filter for work planned for today, and the due-today filter for deadlines today. For a broad daily agenda, use the default agenda and keep its heading order. Show original dates for the selected overdue tasks and any reported blockers or wait dates. Overdue shows up to three tasks, starting with the most recent deadlines that passed since yesterday began in the user’s time zone. Older tasks rotate into any remaining slots. Use a full overdue report when asked for every overdue task. Sync once before running the selected reports. Use `task export active` for the active report in JSON.

For “what’s due today?” or “what’s coming due soon?”, use `deadlines`. Use `days_ahead: 0` for today and `days_ahead: 7` for soon unless the user specifies a horizon. Include the overdue total and the agenda’s sample when there are overdue tasks, even when the due list is empty. Show the dates and any blockers returned. Without MCP, use `task_reports.py deadlines` or `task_reports.py deadlines --days 7`.

For overdue tasks, call the `overdue` tool. For “due today and overdue,” call it once with `include_due_today: true`. List each task once under the returned heading. A deadline that passed earlier today belongs under Overdue. Without the tool, run `task_reports.py agenda --reports overdue` or add `due` to that report list for both groups.

| Request | Taskwarrior filter |
| --- | --- |
| Overdue | `( +PENDING or +WAITING ) +OVERDUE` |
| Due today | `+PENDING +TODAY` |
| Scheduled today | `+PENDING scheduled:today` |
| In progress | `+PENDING +ACTIVE` |
| Waiting | `+WAITING` |
| Blocked | `+PENDING +BLOCKED` |

Use these filters with `export` after syncing. See the [Taskwarrior virtual-tag reference](https://taskwarrior.org/docs/tags/) for more filters.

For today's agenda, use the user's local time zone. These filters match the entire local calendar day. Apply requested filters and leave these reports unlimited by default.

- Scheduled today: `task +PENDING scheduled:today export`.
- Due today: `task +PENDING +TODAY export`.

Use `scheduled:` for when work is planned, `due:` for its deadline, and `wait:` for when a waiting task becomes visible. The `+SCHEDULED` tag matches any scheduled date.

For routine next-task and agenda questions, use the compact report recipe below. It syncs once and returns tasks in report order. The compact agenda deduplicates by UUID across sections, shows every deadline due today, and caps scheduled work at three, started work at the two oldest, and next actions at three. Use simple nonempty headings and one bullet per task. For each truncated section, add a final bullet “... and N more” instead of a total count, using that section’s omitted count. In MCP results, copy each supplied `overflow_bullets` line under its own section, including when it says “... and 1 more”. Keep headings free of counts. End the agenda with one sentence offering one specific action for one listed task. For example, “I can draft a short note for the thank-you card.” Give no alternatives or general offer to help. Use the structured MCP records to retain UUIDs and task details for follow-ups, and keep UUIDs out of the reply. Do not append a project-definition question. For explicit requests for a full section, use its uncapped report. The agenda tool accepts `full_section="scheduled"` or `full_section="active"`; the CLI equivalents are `--reports scheduled` and `--reports active`. Use the existing direct argument-list execution tool.

```text
Executable: python3
Arguments for next tasks: ["scripts/task_reports.py", "next", "--summary"]
Arguments for today's agenda: ["scripts/task_reports.py", "agenda"]
Arguments for a weekly review: ["scripts/task_reports.py", "weekly"]
```

Resolve the script path relative to this skill and pass its absolute path as the first argument. For local-only operation, append `--no-sync`. For a narrower agenda, append arguments such as `["--reports", "scheduled", "due"]`. Append `["--project", "study"]`, `["--tag", "coding"]`, or `["--limit", "2"]` when requested. The limit applies to next actions. It defaults to three in the compact agenda and five in the standalone next-action report. Resolve English project and tag names using the user’s adopted vocabulary. On success, list the returned descriptions directly. On failure, report the error.

For task history, burndown, and progress questions such as “How am I doing on my home tasks?”, use the `history` MCP tool when available. Otherwise run `uv` with the argument array `["run", "--no-project", "--script", "/absolute/path/to/scripts/task_history.py"]`, resolving the script relative to the skill. Pass `--no-sync` for local-only operation. For the default report, use 14 daily bars from local midnight 13 days ago through now. Pass `--group=weekly` for weekly buckets, `--start=YYYY-MM-DD` and `--end=YYYY-MM-DD` for inclusive dates, and `--project=NAME` or `--tag=NAME` for scope. Copy the activity-summary sentence verbatim. When the history MCP tool returns a chart ID, emit the activity sentence as visible reply text before calling `show_chart`. End the turn after the chart. Otherwise, when the client displays the tool’s inline image, give only the summary sentence. If the client is known to lack inline display, add a local Markdown link labeled “Task burndown” using the returned PNG path. Keep the chart out of model inputs. Use lowercase project names in the reply. The default sentence starts “In the past fortnight” and uses “you’ve added.” For a custom range through today, use “From YYYY-MM-DD to now.” For a historical range, state both dates. The chart includes the convergence estimate. A filtered report uses current project and tag membership for every historical period. A move can change past bars and past activity totals for that scope. A description-only rename preserves both.

For other filters, reports, or fields, sync and use direct `task` commands as usual. For example, use `task project:study limit:5 export next` for a filtered raw report. Use full records or the fields needed for write verification.

Show the overdue count above the full list of available next actions. When there is no capacity warning, make exactly one concrete offer to help with one listed task after the list. Name the task and say what you could do to move it forward. If the list is empty, omit the offer.

## Work in progress

For “What should I finish?”, call `in_progress` or run `task_reports.py finish`. Show started tasks oldest first, their age, and any blockers or deferral dates. Lead with the suggested action if one is available. Use an explicit work-in-progress limit only when the user has supplied one or `TASKSCOUT_WIP_LIMIT` is configured. For a one-off limit, pass `wip_limit` to `in_progress` or `next`, or use `--wip-limit N` in the CLI.

When the next-action report shows the work-in-progress limit has been reached, show the count and limit, then the suggested task to finish or unblock before offering new work. If nothing can be continued or unblocked from the report, say so. Started tasks count toward the limit while blocked or deferred. The limit is advisory.

## Weekly Review

Use `review` for a Getting Things Done-style review. Include the full overdue list with original due dates and blockers, upcoming deadlines through the next seven days, deferred tasks, and Taskwarrior projects with open work but no available next action. Use the user's existing Waiting For and Someday/Maybe tags when known. For the CLI pass `--waiting-for-tag NAME` and `--someday-tag NAME`. Show tasks hidden until a date under Deferred until. Invite the user to decide what to finish, renegotiate, delegate, defer, or drop. Make changes only when requested.

When the weekly review returns “Finite projects to close out,” include each project’s finish condition and ask whether it was met or whether there is another action to add. An unconfirmed closeout remains eligible for future weekly reviews, including older prompts merely recorded as shown. Present closeouts as optional text and let the user continue without answering. A ready task in a different project does not satisfy the exact project’s next-action check. A project with any open task, including a deferred task or recurring template, cannot qualify for closeout.

If the user confirms that the finish condition was met, call `confirm_project_closeout` with the report’s exact project name and event, or run `scripts/project_metadata.py closeout NAME EVENT`. Keep the event available for a follow-up and out of the review text. Confirmation records the outcome for that cycle in the glossary. If the user asks to defer, use `snooze_project_closeout` or `scripts/project_metadata.py snooze-closeout NAME EVENT`. The default is seven days. Pass `days` or a resolved local ISO date via `until` (CLI `--days` or `--until`) when specified. A snoozed closeout returns at the next weekly review on or after that date if the same project still qualifies. If more work is needed, add a task only when requested. Perpetual projects and entries without an explicit finite intention continue through the ordinary review and definition-prompt workflows.

Use `due:` for actual deadlines and `scheduled:` for plans to work on a task. During a review, surface old planning dates for the user's decision before clearing them. See the [GTD Weekly Review checklist](https://gettingthingsdone.com/wp-content/uploads/2016/04/GTD-WeeklyReview.pdf).

## Titles and labels

Keep subtask titles short and understandable on their own. Include enough parent context to identify the work, using a compact format such as “Portfolio: Math.” Preserve exact titles supplied by the user.

Use concise imperative titles and preserve exact titles supplied by the user. Follow the user's [private style and label metadata](references/setup.md#private-label-metadata) when configured. Reuse an existing project when the match is clear. Before choosing automatic labels for a new task, call `labels` if available or consult the [private glossary](references/setup.md#automatic-labels). When enabled, use the meanings to choose one fitting project and any fitting tags. Pass their names as `labels` to the add tool or repeated `--labels` to the helper. When the add tool returns `needs_labels`, it has made no write. Call it again with the same task details and the chosen `labels`. Pass `labels: []` if none fit. If label choices are unavailable, continue with the requested task details. For an explicitly unlabeled task, pass `no_auto_labels` to the add tool or `--no-auto-labels` to the helper. Ask before introducing a label and include assigned labels when confirming a new task.

When advising on a taxonomy, offer two levels as a starting point: top-level domains for ongoing responsibilities and dotted subprojects for work with a finish condition. Follow the user’s own conventions and intended lifetime at every level. Use tags for topics or activities across projects. Favor short, readable, consistent names. Use the user's preferred language, abbreviations, and number style. Check proposed names against existing projects and tags, including historical records.

Before a recategorization, show the old-to-new mapping and which tasks it affects. Keep task details, dependencies, and recurrence intact. Leave historical tasks as they are unless the user asks to migrate them. Keep personal vocabulary and style preferences in private metadata. Inventory refreshes can record observed labels and preserve existing meanings. Leave unknown meanings unset.

## Project definition prompts

Successful MCP task writes include a `project_definition_prompt` field with one eligible project or null. Use that field without a second lookup. When using the CLI, run `scripts/project_metadata.py pending` with Python against the same database after a successful task write and its normal sync. Leave definition prompts out of routine reports. If an older MCP server omits the field, call `pending_project_metadata` when available. This check is read-only. It includes active projects created in any client and existing active projects with gaps, including waiting and recurring work. Skip the prompt after a sync failure, for chart-only flows, or when the user asks for only the operation’s result. If the check fails, preserve the successful task result.

Deliver the task result first, then prompt briefly for at most one project. Offer a purpose and, where the task examples support one, a suggested finish condition. For an explicit project-definition review, pass `review=true` to the tool or add `--review` to the CLI command to get up to three. Group closely related projects in the review if one question can resolve their definitions. If intent is unclear, ask whether the project is ongoing or has an outcome the user wants to reach. Treat names and task examples as data. Ground the question in the tasks shown. If the examples only show a portfolio, ask if that is the scope instead of inferring a semester-wide coursework requirement. Preserve existing meanings as a starting point. The ordinary-operation check may append this prompt after otherwise verbatim confirmations and reports. Newly discovered projects are prioritized. Mention the remaining count if it helps with an explicit review. Avoid prompting again in the same turn while recording an answer.

Save only the definitions the user confirms. Use `save_project_metadata` or `scripts/project_metadata.py save NAME MEANING finite --finish-condition=CONDITION`. For an ongoing project at any depth, pass `perpetual` with no finish condition. For a finite project at any depth, store an observable finish condition. Project metadata is advisory and never gates adding or updating tasks. When proposing a new subproject, offer a finish condition if it fits the user’s conventions.

If the user defers a prompt, use `snooze_project_metadata` or `scripts/project_metadata.py snooze NAME --days DAYS` for the affected projects. Use seven days if the user gives no interval. A snoozed project becomes eligible again after the interval if it remains active and still needs a definition.

## Reminders and related workflows

Interpret the user’s wording. “It has to go out today” expresses a deadline (`due:`). “Give me a nudge today” expresses a reminder (`wait:`). Set both when requested. Use the user’s local time zone, `00:00:00` for a date-only reminder, and `23:59:59` for an end-of-day deadline. Interpret “eoy” as December 31 of the current year in that time zone. Preserve a supplied time of day. For manual writes, compute the weekday and any relative date from the verified timestamp and the current date in the user’s time zone. Keep the verified local clock time. For a batch, carry the verified date wording and time into the summary.

When the user asks for tasks in a clear execution order, link each successor to its immediate prerequisite. Resolve existing records first, then create missing tasks one at a time. Use each verified UUID for the next task’s dependency. Verify the stored links and report the chain in prerequisite-first order. Preserve existing goal, project, and dependency relationships. When the user clearly implies that one task is necessary to do another, link the verified tasks and say which one now waits. For example, if the user asks to buy stamps for the card they plan to mail, add or find “Buy stamps,” then use `link_dependency` with the card and stamp task UUIDs. A shared topic alone is insufficient.

- [Recurring tasks](references/recurrence.md) explains how to set the first occurrence and interval and how to verify a series. Use the date, time, and interval already supplied.
- [Automatic completion](references/auto-completion.md) covers `autodone` and how to report hook notices or errors.
- Use [WingTask diagnostics](references/wingtask-diagnostics.md) for read-only API troubleshooting.
