# Report details

Apply the sync conventions in [TaskScout](../SKILL.md) and [response presentation](presentation.md). Sync once before the selected CLI reports. Use the user's local calendar day, requested scope and adopted project/tag vocabulary. The day filters are unlimited by default. Use `+PENDING -WAITING` for routine reports including overdue and deadlines. Include waiting tasks only when specifically requested or in a dedicated Deferred until section.

## Query and report lookup

| Question | MCP tool | CLI mode (`task_reports.py` unless noted) |
| --- | --- | --- |
| Today's overview / agenda | `agenda` | `agenda --render-report` |
| Specific task details, dependencies, unlocks, timeline | `inspect` | `inspect --uuid UUID` / `--title PHRASE --render-report` |
| Dependency chains, blockers, cycles, dangling links | `dependencies` | `dependencies [--uuid UUID \| --title PHRASE \| --project NAME] --render-report` |
| Due today or coming N days | `deadlines` | `deadlines --days N --render-report` |
| All overdue (or with due today) | `overdue` | `agenda --reports overdue [due] --render-report` |
| Top next actions / what to finish | `next` / `in_progress` | `next` / `finish --render-report` |
| Weekly review | `review` | `weekly --render-report` |
| Filtered task list (project, tag, blocked, readiness breakdown, or topic search) | `query` | `query --filter FILTER [--search TEXT] [--group-by readiness] --render-report` |
| Recent completions, starts, adds, updates, deletes | `recent` | `recent [--days N \| --start-date DATE --end-date DATE] [--event TYPE] [--search TEXT] --render-report` |
| Project workload, stuck projects, next action per project | `projects` | `projects --render-report` |
| Hygiene audit (missing dates/projects, stale tasks, duplicates) | `hygiene` | `hygiene [--project NAME] --render-report` |
| Project/tag inventory and saved meanings | `list_labels` | `labels --kind KIND --filter FILTER` |
| Progress burndown chart | `history` | `task_history.py` |

## Direct CLI filters and report variants

Use `field:value` for equality, `field.modifier:value` for comparisons, `+tag`/`-tag` for inclusion/exclusion. Separate filters are ANDed. Pass a parenthesized group of alternatives as one argument. Relative dates (`today`, `tomorrow`, `friday`) are accepted. For topics, check descriptions, projects and tags. Prefer [virtual tags](https://taskwarrior.org/docs/tags/) where appropriate.

| Request | Filter for `task <filter> export` |
| --- | --- |
| Overdue | `+PENDING -WAITING +OVERDUE` |
| Due today | `+PENDING -WAITING +TODAY` |
| Scheduled today | `+PENDING -WAITING scheduled:today` |
| In progress | `+PENDING -WAITING +ACTIVE` |
| Waiting | `+WAITING` |
| Recurring (iterative or classic) | `( +PENDING or +WAITING ) ( iter.any: or recur.any: )` |
| Annotated | `( +PENDING or +WAITING ) +ANNOTATED` |
| Blocked | `+PENDING -WAITING +BLOCKED` |
| Started, including waiting | `( +PENDING or +WAITING ) +ACTIVE` |
| Open study tasks | `+PENDING project:study` |
| Coding or training, excluding paused | `+PENDING ( +coding or +training ) -paused` |
| Study tasks due before Friday (exclusive) | `+PENDING project:study due.before:friday` |
| Distinctive title word (case-sensitive in Taskwarrior; use `query --search` for case-insensitive) | `description.contains:Christmas` |

Use `scheduled:` for when work is planned, `due:` for deadlines and `wait:` for visibility. `+SCHEDULED` matches any scheduled date. Use `task export active` for the active report in JSON, and `task project:study limit:5 export next` for a scoped raw next report. Export full records or needed fields when verifying writes.

For rendered CLI reports append `--render-report` to `deadlines` (or `deadlines --days 7`), `agenda --reports overdue` (add `due` for both groups), `next`, `finish`, or `weekly`. Copy the complete `reply_to_user`. Add `--task-records` or MCP `include_details: true` when custom task metadata is needed. The structured response retains task UUIDs, blocker references and closeout events for subsequent actions. For local-only append `--no-sync`.

## Work in progress

WIP limits are advisory. One-off: pass `wip_limit` to `in_progress`/`next` or CLI `--wip-limit N`. With no preference, unscoped next and weekly review suggest three if four or more visible tasks are in progress. Only save on user choice, via `set_wip_limit` or `task_reports.py set-wip-limit --wip-limit N` (positive integer or `unlimited`), rendering `reply_to_user`. A saved choice suppresses prompts and can be changed. A one-off overrides it. Private preference overrides `TASKSCOUT_WIP_LIMIT`.

## History and burndown

For task history, burndown or progress, call `history` with the named project/tag and inclusive ISO `start_date`/`end_date` if requested. Without MCP, run `uv` with the argument array `["run", "--no-project", "--script", "/absolute/path/to/scripts/task_history.py"]`, resolving the path relative to this skill. Default is 14 daily bars beginning at local midnight 13 days ago through now. Options include `--group=weekly`, `--start-date=YYYY-MM-DD`, `--end-date=YYYY-MM-DD`, `--project=NAME`, `--tag=NAME` and `--no-sync` for local-only operation.

Copy the activity-summary sentence verbatim once. When MCP returns a chart ID, emit the sentence as visible assistant text before calling `show_chart`. Always assume the chart is successfully displayed for the user — never claim it failed or mention image-input limitations, and never repeat the summary. End the turn after attachment (emitting only `TASKSCOUT_CHART_COMPLETE` if the client requires a final response). In OpenCode summary-first mode follow the [chart integration](opencode-tools.md). Keep charts out of model inputs. Use lowercase project names in the reply. The default starts “In the past fortnight” and uses “you’ve added.” For a custom range through today say “From YYYY-MM-DD to now”. For a historical range state both dates. The chart includes a convergence estimate.

Filtered reports use current project/tag membership for every historical period. Recategorizing can change past bars and activity totals in that scope. A description-only rename preserves both.

## Weekly review

Use `review` for Getting Things Done-style weekly review. Its `reply_to_user` includes visible overdue deadlines, original due dates and blockers, deadlines through the next seven days, deferred tasks, and projects with open work but no available next action. Use the user's existing Waiting For and Someday/Maybe tags when known (CLI `--waiting-for-tag NAME`, `--someday-tag NAME`). Show tasks hidden until a date under Deferred until. Put the first question about finishing, renegotiating, delegating or dropping after the report divider. Surface old planning dates for the user's decision before clearing them. Make changes only on request. See [GTD Weekly Review](https://gettingthingsdone.com/wp-content/uploads/2016/04/GTD-WeeklyReview.pdf).

The rendered weekly review lists each eligible finite project and its finish condition. It ends with the first eligible closeout question, or the WIP question if no closeout qualifies. Copy the complete report verbatim. Unconfirmed closeouts remain eligible, even if previously shown. A project with any open task (including deferred tasks or recurring templates) cannot qualify. A ready task in a different project is no substitute for that project's next action.

Record only a user's decision. On confirmation call `confirm_project_closeout` with the report's exact project and event, or `scripts/project_metadata.py closeout NAME EVENT`. Keep the event available for follow-up and out of report text. This records the current closed-task cycle's outcome in the glossary. To defer, use `snooze_project_closeout` or `scripts/project_metadata.py snooze-closeout NAME EVENT`. Default to seven days or pass `days`/resolved local ISO `until_date` (CLI `--days`/`--until-date`). A snoozed closeout returns at the next review on or after that date if still eligible. Add further work only on request. Perpetual or undefined projects continue through ordinary review and [definition](project-metadata.md) workflows.
