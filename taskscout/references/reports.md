# Filters and date reports

Use `field:value` for a field match, `field.modifier:value` for a comparison, `+tag` to include a tag, and `-tag` to exclude one. Separate filters are ANDed. Put alternatives in a parenthesized group and pass the whole group as one array element. Use relative date words such as `today`, `tomorrow`, and `friday`. For topic lookups, check descriptions, project names, and tags. Prefer virtual tags where they express the intended filter. Use `+PENDING -WAITING` for routine reports, including overdue and deadline reports. Include waiting tasks only when the request specifically calls for them or in a dedicated deferred-work section, using `( +PENDING or +WAITING )` when both are needed.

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
| Overdue | `+PENDING -WAITING +OVERDUE` |
| Due today | `+PENDING -WAITING +TODAY` |
| Scheduled today | `+PENDING -WAITING scheduled:today` |
| In progress | `+PENDING -WAITING +ACTIVE` |
| Waiting | `+WAITING` |
| Blocked | `+PENDING -WAITING +BLOCKED` |

Use these filters with `export` after syncing. See the [Taskwarrior virtual-tag reference](https://taskwarrior.org/docs/tags/) for more filters.

For today's agenda, use the user's local time zone. These filters match the entire local calendar day. Apply requested filters and leave these reports unlimited by default.

- Scheduled today: `task +PENDING -WAITING scheduled:today export`.
- Due today: `task +PENDING -WAITING +TODAY export`.

Use `scheduled:` for when work is planned, `due:` for its deadline, and `wait:` for when a waiting task becomes visible. The `+SCHEDULED` tag matches any scheduled date.

## Agenda, next actions, and history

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

For the standalone next-action report, show the overdue count above the returned tasks. If `wip_limit_prompt` is returned, ask its question after the divider. Otherwise, if there is no capacity warning and you can offer a concrete step toward doing a listed task, make one offer for one task after the divider.

### Task history and burndown

For task history, burndown, and progress questions such as “How am I doing on my home tasks?”, use the `history` MCP tool when available. Pass inclusive ISO dates as `start_date` and `end_date`. Otherwise run `uv` with the argument array `["run", "--no-project", "--script", "/absolute/path/to/scripts/task_history.py"]`, resolving the script relative to the skill. Pass `--no-sync` for local-only operation. For the default report, use 14 daily bars from local midnight 13 days ago through now. Pass `--group=weekly` for weekly buckets, `--start-date=YYYY-MM-DD` and `--end-date=YYYY-MM-DD` for inclusive dates, and `--project=NAME` or `--tag=NAME` for scope. Copy the activity-summary sentence verbatim. When the history MCP tool returns a chart ID, emit the activity sentence as visible reply text before calling `show_chart`. End the turn after the chart. Otherwise, when the client displays the tool’s inline image, give only the summary sentence. If the client is known to lack inline display, add a local Markdown link labeled “Task burndown” using the returned PNG path. Keep the chart out of model inputs. Use lowercase project names in the reply. The default sentence starts “In the past fortnight” and uses “you’ve added.” For a custom range through today, use “From YYYY-MM-DD to now.” For a historical range, state both dates. The chart includes the convergence estimate. A filtered report uses current project and tag membership for every historical period. A move can change past bars and past activity totals for that scope. A description-only rename preserves both.

For other filters, reports, or fields, sync and use direct `task` commands as usual. For example, use `task project:study limit:5 export next` for a filtered raw report. Use full records or the fields needed for write verification.
