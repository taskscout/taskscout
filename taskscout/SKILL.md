---
name: taskscout
description: Manage personal tasks, reminders, goals, and WingTask. Use for everyday agenda and next-action questions such as “What’s going on today?” and “What should I do next?”.
metadata:
  short-description: Manage Taskwarrior tasks
---

# TaskScout

## Mixed requests and write confirmations

For one successful task write, copy its `reply_to_user` as a plain paragraph. For two or more successful task writes in the same turn, copy each `reply_to_user_bullet` verbatim into one Markdown list in action order. If the tool only supplies `reply_to_user`, prefix it with `- `. Use consecutive list items with no blank lines between them. Count only writes that succeeded. Put requested material such as a draft after the confirmations, separated by a blank line.

In a mixed request, identify each action before calling any tools. Carry out the writes in order and wait for each result before using its UUID in another call. For a new dependency, leave the purpose clause out of the new title when it only names the task being linked. For example, “Remind me to buy stamps for the card” creates `Buy stamps` and links it to the existing card task.

When the user names an existing task that needs the new task, the request includes a dependency even without the words “link” or “depends on.” For “I paid that bill. Remind me to buy stamps for the card. Please draft the note,” expect three successful write confirmations before the draft.

1. Call `find_open` for “Pay electricity bill” and complete the verified match using its UUID. Use `find_closed` only for undo.
2. Call `add` with `{"title":"Buy stamps"}`. Save the new stamp UUID from the successful result.
3. Look up “Mail thank-you card” with `find_open`. With both verified UUIDs in hand, call `link_dependency` with the card UUID as `uuid` and the stamp UUID as `prerequisite_uuid`. Never pass a placeholder UUID.
4. Use the three tool confirmations as bullets. For these task titles the result would be:

   - Completed and synced *Pay electricity bill*.
   - Added and synced *Buy stamps*.
   - *Mail thank-you card* — depends on: *Buy stamps*.

   If you have only the completion and add confirmations, the dependency step is still pending. Draft the note below the verified confirmations.

Use the `task` CLI for personal tasks, reminders, and goals unless the user requests another service. Treat “What’s going on today?”, “What’s happening today?”, and similar unscoped questions about the user’s day as requests for the TaskScout agenda. Use the next-action report for unscoped questions such as “What should I do next?” Apply these defaults in a fresh chat. The current directory or repository name alone provides insufficient scope for a workspace status report. Follow any different scope made clear by the wording or prior conversation. Execute `task` directly with an executable path and argument array. Use the host’s direct execution tool, or Node’s `execFile` where available. If direct execution is unavailable, report that limitation.

Create the task with the information the user supplies. Leave omitted optional fields unset, including dates, times, deadlines, and priority. Apply only established project and tag conventions or user-approved automatic label rules. Ask only if missing or ambiguous information is necessary to perform the requested action. For “Remind me to call the dentist” with no timing, add the undated task “Call the dentist” and confirm it as a task.

When asked to set up Taskwarrior or TaskScout, use the [setup reference](references/setup.md). Check what is installed and preserve working configuration. Tell the user before applying the standard color and case-insensitive search defaults. Apply compatible defaults without pausing. Ask before replacing conflicting settings. Apply other optional settings only when the user requests them. Install missing prerequisites where authorized. Use the requested sync backend or ask which to use if none is configured, offering WingTask first and local-only as an option. Have the user enter credentials privately. Verify the setup with a read-only report and explain any steps the user needs to complete.

During OpenCode and LM Studio model setup, or when the user reports raw control markers, run the [local reply check](references/local-model-replies.md). Probe the selected model with synthetic data. If a known empty marker appears, offer to configure a filter for that model. Apply it only after approval. Leave unknown markers available for diagnosis.

When the dedicated TaskScout MCP tools are available, prefer them for agenda, next tasks, ordinary adds, rename, and completion. Use TaskScout’s `add` tool when the user gives no timing, even for “remind me.” Use `add_with_details` for dates or prerequisites. For a rename, get the verified UUID from `find_open` and pass it to `rename`. For completion, pass the verified UUID to `complete`. Clients may prefix tool names with the server name. Stop on sync failure. For other operations, use the workflows below.

Create a task only when the user asks for a new entry or the context clearly implies one. “I finished,” “I played,” and “I’ve now registered” report past work. For these, find the existing task first and mark it complete by its verified UUID. Search by action and subject when known. A single match on a topic word is insufficient if the stored action could differ from what the user did. Ask a short clarifying question if the action or occurrence remains unclear. When the user says “today’s,” check the due or scheduled date in their time zone. If the only active occurrence is dated differently, surface that date before completing it. Never add a task or rename it with “(done)” to record completion. If the first lookup is empty, use the exact title from the conversation or try one distinctive phrase. If that also returns no match, say so and stop. If several records could match, ask which one.

Search for tasks without regard to case by default. Title lookup tries the entered spelling and lookup aliases before matching without diacritics. Use returned titles as stored. If several matches are plausible, ask which task the user means before changing anything.

When the user confirms that two action phrases refer to the same task, offer to remember the wording as a [private lookup alias](references/setup.md#private-label-metadata). Save it only after the user approves that alias. Use `save_alias` or run `scripts/lookup_aliases.py PREFERRED ALIAS`. Store action phrases only. Use aliases to find candidates and verify the person, subject, and UUID before acting.

## Reply conventions

Use the presentation conventions in this skill by default. Follow any formatting the user requests for the current reply.

Format project names as inline code in user-facing text, for example `school.grade5.sem1`.

For write confirmations, put metadata after an em dash. Use a semicolon between fields in this order: `project:`, `tags:`, `wait:`, `scheduled:`, `due:`. Omit unset fields. Use weekday and ISO date, with the local clock time when supplied. For planned work, pass `scheduled_day` and, when supplied, `scheduled_time` to `add_with_details`.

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

In ordinary task listings, including the agenda and next-action lists, use one plain, unitalicized task description per bullet. Leave task metadata out unless the user asks for it. Italicize task titles when referring to them in prose or as prerequisite titles after “depends on”. Keep field labels plain and project names and tags in inline code. Preserve stored titles and escape Markdown characters as needed.

Start with the report or the answer the user asked for. Use short headings and one task per bullet. When the user requests task details or a dedicated report calls for them, keep the title first and attach those details as compact fields, such as “due: Dec 18”, “depends on: *Get approval*”, or “started: 3 days ago”. Keep dates, blockers, counts, and other details required by the report. Format project names and tags as inline code, with each tag’s leading `+`. Separate multiple tags with spaces. Omit fields that have no applicable value. Use “depends on” for the titles of direct prerequisites reported as still open. When nothing matches, say so in one sentence.

Use headings without counts. End each truncated section with its supplied omission bullet, or write `- ... and N more` if the number omitted is known. Up next is a shortlist and has no omission bullet. When a report has a follow-up, put it in the same assistant message after a Markdown horizontal rule (`---` on its own line with a blank line on each side). Give the aside no heading or “Optional” prefix. Omit the rule when there is no follow-up. When the user asks what to do, lead with the recommendation as the answer.

Offer help only when you can name a concrete step that advances the task itself, such as researching options, comparing quotes, or drafting a message. Skip the aside if you cannot identify a feasible step from the report. Leave list management out of report offers, including marking tasks done, rescheduling, or editing them. Carry out list management when the user requests it.

When offering to help with a task from a report, paraphrase it in natural, unquoted prose. Use the shortest wording that still identifies the task unambiguously in the current conversation. For example, after listing a task to compare two quotes for replacing the upstairs windows, ask “Want me to compare the upstairs window quotes?”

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

Choose agenda reports by context. Use `next` for what to tackle next, `active` for work in progress, the scheduled-today filter for work planned for today, and the due-today filter for deadlines today. For a broad daily agenda, use the default agenda and keep its heading order. Overdue shows up to three tasks, starting with the most recent deadlines that passed since yesterday began in the user’s time zone. Older tasks rotate into any remaining slots. Use a full overdue report when asked for every overdue task. Sync once before running the selected reports. Use `task export active` for the active report in JSON.

For “what’s due today?” or “what’s coming due soon?”, use `deadlines`. Use `days_ahead: 0` for today and `days_ahead: 7` for soon unless the user specifies a horizon. Use an “Overdue” heading without a count. List every task in the returned rotating sample of up to three, even when the due list is empty. End that list with the supplied omission bullet or, in CLI output, show “... and N more” when the overdue count exceeds the number shown. For due today, add an aside only if you can offer a concrete step toward doing one task from Due today. When writing the aside, copy the returned `aside_prefix` exactly if supplied. Show the dates and any blockers returned. Without MCP, use `task_reports.py deadlines` or `task_reports.py deadlines --days 7`.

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

### Agenda and next actions

Use the `agenda` or `next` MCP tool when available. The agenda includes every task due today. TaskScout handles selection and deduplication for the other sections.

For the agenda reply:

- Use headings without counts. List only the plain task description on each bullet, in report order.
- Under each section, copy its omission bullet from `overflow_bullets` if supplied. For CLI output, use the count in `omitted` to write `- ... and N more`. Up next has no omission bullet.
- After the list, add an aside only if you can offer a concrete step toward doing one listed task. Choose from Due today when that section has tasks. Give no alternatives or general offer.
- Retain task UUIDs for follow-up tool calls. Show them only if the user asks. Leave project-definition prompts out of the agenda.

If the user asks for a full section, use `overdue` for all overdue tasks, `deadlines` for deadline-specific requests, or `agenda` with `full_section="scheduled"` or `full_section="active"`.

Without MCP, run the appropriate command:

```text
python3 scripts/task_reports.py agenda
python3 scripts/task_reports.py next --summary
python3 scripts/task_reports.py weekly
```

Resolve the script path relative to this skill and pass its absolute path to Python. Append `--no-sync` for local-only use. For a focused agenda, pass `--reports` with the requested sections, such as `--reports scheduled due`. Pass `--project`, `--tag`, or `--limit` when requested. The limit applies to next actions. Resolve project and tag names using the user’s adopted vocabulary. If the command fails, report the error.

For the standalone next-action report, show the overdue count above the returned tasks. If there is no capacity warning and you can offer a concrete step toward doing a listed task, make one offer for one task after the divider.

### Task history and burndown

For task history, burndown, and progress questions such as “How am I doing on my home tasks?”, use the `history` MCP tool when available. Otherwise run `uv` with the argument array `["run", "--no-project", "--script", "/absolute/path/to/scripts/task_history.py"]`, resolving the script relative to the skill. Pass `--no-sync` for local-only operation. For the default report, use 14 daily bars from local midnight 13 days ago through now. Pass `--group=weekly` for weekly buckets, `--start=YYYY-MM-DD` and `--end=YYYY-MM-DD` for inclusive dates, and `--project=NAME` or `--tag=NAME` for scope. Copy the activity-summary sentence verbatim. When the history MCP tool returns a chart ID, emit the activity sentence as visible reply text before calling `show_chart`. End the turn after the chart. Otherwise, when the client displays the tool’s inline image, give only the summary sentence. If the client is known to lack inline display, add a local Markdown link labeled “Task burndown” using the returned PNG path. Keep the chart out of model inputs. Use lowercase project names in the reply. The default sentence starts “In the past fortnight” and uses “you’ve added.” For a custom range through today, use “From YYYY-MM-DD to now.” For a historical range, state both dates. The chart includes the convergence estimate. A filtered report uses current project and tag membership for every historical period. A move can change past bars and past activity totals for that scope. A description-only rename preserves both.

For other filters, reports, or fields, sync and use direct `task` commands as usual. For example, use `task project:study limit:5 export next` for a filtered raw report. Use full records or the fields needed for write verification.

## Work in progress

For “What should I finish?”, call `in_progress` or run `task_reports.py finish`. Show started tasks oldest first, their age, and any blockers or deferral dates. Lead with the suggested action if one is available. Use an explicit work-in-progress limit only when the user has supplied one or `TASKSCOUT_WIP_LIMIT` is configured. For a one-off limit, pass `wip_limit` to `in_progress` or `next`, or use `--wip-limit N` in the CLI.

When the next-action report shows the work-in-progress limit has been reached, show the count and limit, then the suggested task to finish or unblock before offering new work. If nothing can be continued or unblocked from the report, say so. Started tasks count toward the limit while blocked or deferred. The limit is advisory.

## Weekly Review

Use `review` for a Getting Things Done-style review. Include the full overdue list with original due dates and blockers, upcoming deadlines through the next seven days, deferred tasks, and Taskwarrior projects with open work but no available next action. Use the user's existing Waiting For and Someday/Maybe tags when known. For the CLI pass `--waiting-for-tag NAME` and `--someday-tag NAME`. Show tasks hidden until a date under Deferred until. Put any question about what to finish, renegotiate, delegate, defer, or drop after the divider. Make changes only when requested.

When the weekly review returns “Finite projects to close out,” list each project and its finish condition. Ask whether the condition was met or there is another action to add in the aside after the divider. An unconfirmed closeout remains eligible for future weekly reviews, including older prompts merely recorded as shown. A ready task in a different project does not satisfy the exact project’s next-action check. A project with any open task, including a deferred task or recurring template, cannot qualify for closeout.

If the user confirms that the finish condition was met, call `confirm_project_closeout` with the report’s exact project name and event, or run `scripts/project_metadata.py closeout NAME EVENT`. Keep the event available for a follow-up and out of the review text. Confirmation records the outcome for that cycle in the glossary. If the user asks to defer, use `snooze_project_closeout` or `scripts/project_metadata.py snooze-closeout NAME EVENT`. The default is seven days. Pass `days` or a resolved local ISO date via `until` (CLI `--days` or `--until`) when specified. A snoozed closeout returns at the next weekly review on or after that date if the same project still qualifies. If more work is needed, add a task only when requested. Perpetual projects and entries without an explicit finite intention continue through the ordinary review and definition-prompt workflows.

During a review, surface old planning dates for the user’s decision before clearing them. See the [GTD Weekly Review checklist](https://gettingthingsdone.com/wp-content/uploads/2016/04/GTD-WeeklyReview.pdf).

## Titles and labels

When asked to list projects or tags, use `list_labels` with `kind` set to `projects`, `tags`, or `both`. Default to `+PENDING` and pass a Taskwarrior `filter` for explicitly scoped requests. Without MCP, run `scripts/task_reports.py labels --kind KIND --filter FILTER` with Python. Render the returned `reply_to_user` as Markdown. Show exact project names, matched-task counts, and any saved meaning, project status, and completion criteria. Omit labels with no matching tasks. This report is independent of automatic labeling.

In a task-add confirmation, put verified labels after an em dash, as in “Added and synced *Study chess* — project: `study`; tags: `+code` `+review`”. Omit fields with no value and omit the dash if neither field applies.

Give the requested result first, including any verification details. Put any post-action follow-up question, offer, or suggestion in a brief standalone paragraph after the result, with no heading or “Optional” prefix. Ask a project-definition question only when the project-definition workflow calls for one. When the project’s purpose is clear and its finish condition is missing, ask “What are the `sec` project’s completion criteria?” Use the actual project name.

Keep subtask titles short and understandable on their own. Include enough parent context to identify the work, using a compact format such as “Portfolio: Math.” Preserve exact titles supplied by the user.

Preserve exact titles supplied by the user. Follow the user's [private task naming and labeling conventions](references/setup.md#private-label-metadata) when configured. By default, write concise imperative titles with an initial capital. Prefer `&` where natural.

Reuse an existing project when the match is clear. Before choosing automatic labels for a new task, call `labels` if available or consult the [private glossary](references/setup.md#automatic-labels). When enabled, use the meanings to choose one fitting project and any fitting tags. Pass their names as `labels` to the add tool or repeated `--labels` to the helper. When the add tool returns `needs_labels`, it has made no write. Call it again with the same task details and the chosen `labels`. Pass `labels: []` if none fit. If label choices are unavailable, continue with the requested task details. For an explicitly unlabeled task, pass `no_auto_labels` to the add tool or `--no-auto-labels` to the helper. Ask before introducing a label and include assigned labels when confirming a new task.

### Tag meanings

With automatic labeling enabled, save a missing meaning when tag usage already available in the conversation or tool results supports a concise definition that will improve future labeling. Call `save_tag_meaning` with the exact observed tag name (without `+`) and `inferred: true`, or use `scripts/project_metadata.py save-tag --inferred -- NAME MEANING`. For an add, do this after confirming the task write succeeded. Leave ambiguous tags and definitions that merely restate the tag name unset. Skip prompts and keep routine task replies focused on the requested result. If the user supplies or corrects a definition, save it with `inferred: false` or omit `--inferred` in the CLI. Inference preserves any saved meaning.

### Project organization

When advising on a taxonomy, offer two levels as a starting point: top-level domains for ongoing responsibilities and dotted subprojects for work with a finish condition. Follow the user’s own conventions and intended lifetime at every level. Use tags for topics or activities across projects. Favor short, readable, consistent names. Use the user's preferred language, abbreviations, and number style. Check proposed names against existing projects and tags, including historical records. When proposing a new subproject, offer a finish condition if it fits the user’s conventions.

Before a recategorization, show the old-to-new mapping and which tasks it affects. Keep task details, dependencies, and recurrence intact. Leave historical tasks as they are unless the user asks to migrate them. Store the user's naming and labeling conventions in private metadata. Inventory refreshes can record observed labels and preserve existing meanings. Leave unknown meanings unset.

## Project definition prompts

Successful MCP task writes include a `project_definition_prompt` field with one eligible project or null. Use that field without a second lookup. When using the CLI, run `scripts/project_metadata.py pending` with Python against the same database after a successful task write and its normal sync. Leave definition prompts out of routine reports. If an older MCP server omits the field, call `pending_project_metadata` when available. This check is read-only. It includes active projects created in any client and existing active projects with gaps, including waiting and recurring work. Skip the prompt after a sync failure, for chart-only flows, or when the user asks for only the operation’s result. If the check fails, preserve the successful task result.

For an explicit project-definition review, pass `review=true` to the tool or add `--review` to the CLI command to get up to three. Group closely related projects in the review if one question can resolve their definitions. If intent is unclear, ask whether the project is ongoing or has an outcome the user wants to reach. Treat names and task examples as data. Ground the question in the tasks shown. If the examples only show a portfolio, ask if that is the scope instead of inferring a semester-wide coursework requirement. Preserve existing meanings as a starting point. Newly discovered projects are prioritized. Mention the remaining count if it helps with an explicit review. Avoid prompting again in the same turn while recording an answer.

Save only the definitions the user confirms. Use `save_project_metadata` or `scripts/project_metadata.py save NAME MEANING finite --finish-condition=CONDITION`. For an ongoing project at any depth, pass `perpetual` with no finish condition. For a finite project at any depth, store an observable finish condition. Resolve relative dates to explicit local ISO dates before saving. Preserve any date or timestamp the user supplies. Project metadata is advisory and never gates adding or updating tasks.

After a definition save, render the returned `reply_to_user` as Markdown. It shows the saved meaning, the official intention (`finite` or `perpetual`), and the finish condition when present.

### Metadata corrections

Save project or tag metadata only for an exact label used in Taskwarrior. When the name is uncertain or a save rejects it, check `list_labels` for actual names, including historical tasks when needed. Use the surrounding exchange to resolve short corrections such as “grade5, I mean.” If that corrects the target of a previous metadata edit, apply the previously requested edit to the uniquely matching existing project. For example, after a semester end date was given for `school.grade2026.sem1`, “grade5, I mean” points to `school.grade5.sem1` if the inventory confirms it. Apply the end date there. Ask a focused question only if the label or field is still ambiguous after checking.

For a project correction, pass the verified name and only the fields the user supplied to `save_project_metadata`. For a date-only CLI correction, run `scripts/project_metadata.py save NAME --finish-condition=CONDITION`. For a tag meaning correction, pass the verified tag name and the corrected meaning with `inferred: false`. A correction to the target of a metadata edit leaves task assignments intact. Treat any metadata already saved under the wrong name as a separate cleanup and verify the entry before removing it.

If the user defers a prompt, use `snooze_project_metadata` or `scripts/project_metadata.py snooze NAME --days DAYS` for the affected projects. Use seven days if the user gives no interval. A snoozed project becomes eligible again after the interval if it remains active and still needs a definition.

## Reminders and deadlines

Interpret the user’s wording. “It has to go out today” expresses a deadline (`due:`). “Give me a nudge today” expresses a reminder (`wait:`). Set both when requested. Use the user’s local time zone, `00:00:00` for a date-only reminder, and `23:59:59` for an end-of-day deadline. Interpret “eoy” as December 31 of the current year in that time zone. Preserve a supplied time of day. For manual writes, compute the weekday and any relative date from the verified timestamp and the current date in the user’s time zone. Keep the verified local clock time. For a batch, carry the verified date wording and time into the summary.

For a timed MCP write, pass the intended local day and clock time as separate fields. For a reminder-only request such as “Remind me to call the dentist on 2026-12-20 at 9 AM,” pass only `{"title":"Call the dentist","reminder_day":"2026-12-20","reminder_time":"09:00"}`. Set deadline fields only when the user specifies a deadline. “Remind me to do X by the end of the day” sets `deadline_day` to `today`. Leave the deadline clock and reminder fields unset unless the user separately specifies a clock or notification. Use zero-padded 24-hour time, such as `09:00` or `16:00`. Ask if the intended day or AM/PM is unclear. TaskScout uses the time zone configured on its server. For a successful timed write, render the complete `reply_to_user` as Markdown before any project definition prompt. Preserve its wording, formatting, and punctuation. For example, render “Added and synced *Call the dentist* — wait: Saturday, 2026-12-19 at 09:00.” Pass a bare named weekday such as `Monday` directly to the tool. TaskScout resolves it to the first matching day on or after today in its time zone. Verify weekday-to-date conversions with a date utility when using a workflow that needs an ISO date. Use the verified local timestamp whenever you need date wording the tool did not supply. If the timed write fails, report the failure and stop. Do not retry the failed write, investigate the host time zone, or add an undated substitute. For a timing correction, update the existing task by verified UUID using the skill’s update workflow. Never complete or recreate it as a workaround.

## Task dependencies

When the user asks for tasks in a clear execution order, link each successor to its immediate prerequisite. Resolve existing records first, then create missing tasks one at a time. Use each verified UUID for the next task’s dependency. Verify the stored links and report the chain in prerequisite-first order. Preserve existing goal, project, and dependency relationships. When the user clearly implies that one task is necessary to do another, link the verified tasks and say which one now waits. For example, if the user asks to buy stamps for the card they plan to mail, add or find “Buy stamps,” then use `link_dependency` with the card and stamp task UUIDs. A shared topic alone is insufficient.

## Related workflows

- For recurring reminders with whole-day intervals, call `ensure_recurring_reminder` when available. “At least every three days” means `chained`, “every three days” means `fixed`, and “every three days, skip missed dates” means `fixed+`. Honor explicit types and apply these defaults without asking. For a recurrence type correction, call `change_recurrence_type` with the current occurrence’s verified UUID and exact title. [Recurring tasks](references/recurrence.md) explains how to set the first occurrence and interval and how to verify a series. Use the date, time, and interval already supplied.
- [Automatic completion](references/auto-completion.md) covers `autodone` and how to report hook notices or errors.
- Use [WingTask diagnostics](references/wingtask-diagnostics.md) for read-only API troubleshooting.
