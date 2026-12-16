# Recurring tasks

For recurring reminders with whole-day intervals, use `ensure_recurring_reminder` when available. Choose `chained` for a maximum gap measured from completion, `fixed` to advance one slot along the original schedule, or `fixed+` to advance to the next slot on or after completion. Pass any requested first deadline. A new series otherwise starts with a deadline at local end of day today. If the tool reports a conflict, inspect the existing series before making changes.

Honor an explicitly named type. Otherwise, use the nature of the timing and how the user wants missed dates handled.

| Wording | Type |
| --- | --- |
| “At least every other day” or “two days after I finish” | `chained` |
| “Every three days” | `fixed` |
| “Every three days, skip missed dates” | `fixed+` |

Use these defaults without asking about the type. If the user corrects the type of a series, call `change_recurrence_type` with the verified current occurrence UUID and exact title, or use `write_task.py change-recurrence-type UUID TYPE --expect-title TITLE`. The correction preserves the interval and current deadline. Ask only if the series itself cannot be identified. When moving from classic to iterative recurrence, TaskScout verifies the replacement before retiring the old template and open occurrences. Completed occurrences stay in history. Use the returned UUID for follow-ups.

**Recurring tasks:** Use classic `recur` for new `fixed` schedules. Use `iter` for `chained` and `fixed+`. Switch new fixed schedules to `iter` when Taskwarrior removes its experimental designation. For rolling habits such as bathing or shaving “at least once every three days,” treat the interval as the maximum time between completions. With Taskwarrior 3.6.0 or later, use `iter:3d iter_type:chained` for those habits. Use chained recurrence whenever the next deadline should be measured from completion, including when the intended maximum gap is implicit in the habit. Set the first deadline independently from the repeat interval, for example `task add 'Get haircut' due:now+7days iter:3wk iter_type:chained`. Marking the current iteration `done` creates one successor due three weeks after completion. Use `+PENDING` to find ordinary and iterative tasks, or `+ITERATIVE` to find just iterative tasks. Legacy `recur` follows its original schedule and cannot be combined with `iter` on the same task. Verify the current iteration and its settings after syncing.

**Daily reminder.** Honor a start date and time already supplied. “Daily” supplies the interval, so there is no need to ask for a weekday. With legacy `recur`, use `due:` as the recurrence anchor. For a daily reminder starting at midnight, set both `wait:` and `due:` to the first local midnight. For example:

```sh
task add project:recreation wait:2026-12-03T00:00:00 due:2026-12-03T00:00:00 recur:daily -- "Play a game of chess"
```

Use the user's actual local date, time, and project. After syncing, verify the template, the first occurrence, and the requested fields in JSON export.

**Changing an existing recurrence:** Start with the supplied UUID. If it identifies a legacy `recur` occurrence, inspect its `parent` template and the active occurrences before changing the series. When converting recurrence types, preserve the interval, next deadline, and other task details unless the user requests changes. Test the conversion in an isolated Taskwarrior database first. After applying the change, sync and verify by UUID that exactly one active series remains and that its current occurrence has the intended deadline and recurrence settings.
