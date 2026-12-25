# Recurring tasks

Use `ensure_recurring_reminder` when available. Choose `chained` for a maximum gap measured from completion, `fixed` to advance one slot along the original schedule, or `fixed+` to advance to the next slot on or after completion. Honor an explicitly named type. Otherwise, use the nature of the timing and how the user wants missed dates handled.

| Wording | Type |
| --- | --- |
| “At least every other day” or “two days after I finish” | `chained` |
| “Every three days” | `fixed` |
| “Every three days, skip missed dates” | `fixed+` |

Use the native Taskwarrior `iter` expression. Use ISO 8601 durations for unbounded intervals, such as `P1D`, `P2W`, `P1M`, `P1Y`, `PT12H`, or `PT30M`. Taskwarrior also accepts RFC 5545 recurrence rules. For a finite series, supply the native rule with `UNTIL` or `COUNT`. Resolve a date-only end to 23:59:59 on that local date and express `UNTIL` in basic UTC ISO 8601 form (`YYYYMMDDTHHMMSSZ`). Use the actual time zone and dates supplied by the user. Taskwarrior handles validation and recurrence. Its separate `until:` attribute expires an individual iterative task and moves with the next iteration. See the [iterative-task manual](https://github.com/GothenburgBitFactory/taskwarrior/blob/v3.6.0/doc/man/task-iterative.5.in).

Set the first deadline independently from the interval. Default “every <Month>” without a day to the 1st of that month without asking. Use `first_due_date` (prefer `YYYY-MM-DD`) and optional `first_due_time` (`HH:MM` or `HH:MM:SS`). Pass optional `reminder_date` (and `reminder_time`) when the first occurrence should wait/defer until a reminder date before or on its deadline (for example, `reminder_date="2027-09-01"` and `first_due_date="2027-10-15"` for an annual flu shot reminder every September 1st due October 15); `first_due_date` defaults to `reminder_date` when given, otherwise local end of day today. Calendar-day intervals with `fixed` and `fixed+` preserve the original clock time. `chained` schedules from the exact completion time. A matching active series retains its current deadline. If the tool reports a conflict, inspect the existing series before making changes.

For example, for a daily series from December 18 through December 24, 2026, at 19:00 in America/Boise with missed dates skipped, pass:

```json
{"title":"Do the chocolate Advent calendar","iter":"FREQ=DAILY;UNTIL=20261225T065959Z","recurrence_type":"fixed+","first_due_date":"2026-12-18","first_due_time":"19:00"}
```

When a user gives a correction to an existing series, call `change_recurrence_type` to correct its type or `change_recurrence_interval` to correct its rule, including setting, extending, or removing an end date. Pass the verified current occurrence UUID and exact title. Retain the current interval components and end condition unless the user requests changes. If adding a cutoff to `P1D`, for example, supply the corresponding native bounded RRULE as `iter`. If removing the only cutoff from a daily rule, supply `P1D`. Interval edits use ISO 8601 durations or simple RFC 5545 frequency rules containing `FREQ`, optional `INTERVAL`, and either `UNTIL` or `COUNT`. TaskScout checks their syntax and basic bounds before passing the unchanged value to Taskwarrior; new tasks use Taskwarrior’s own validation. The helper preserves the current deadline and recurrence type. When moving a classic series to iterative recurrence, TaskScout verifies the replacement before retiring the old template and open occurrences. Completed occurrences stay in history. Use the returned UUID for follow-ups.

For direct CLI use with Taskwarrior 3.6 or later, pass the same native interval and type for all new series. For example:

```sh
task add project:recreation due:2026-12-03T23:59:59 wait:2026-12-03 iter:P1D iter_type:fixed -- "Play a game of chess"
```

After syncing, verify the stored recurrence and current occurrence by UUID. Initialize wait one native interval before the first deadline plus one second, then let Taskwarrior advance the wait with the deadline. Native recurrence preserves their wall-clock spacing; skipped, chained and irregular calendar intervals can shift a successor’s wait relative to its actual predecessor. Use `+PENDING` to find ordinary and iterative tasks, or `+ITERATIVE` for just iterative tasks. For a classic `recur` occurrence, inspect its `parent` template and open occurrences before changing it. For verified CLI changes use `write_task.py change-recurrence-type UUID TYPE --expect-title TITLE` or `write_task.py change-recurrence-interval UUID --iter RULE --expect-title TITLE`.
