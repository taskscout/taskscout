# Recurring tasks

For rolling habits with an interval in whole days, use `ensure_rolling_reminder` when available. It checks for an active series, creates only when needed, and verifies the cadence. Pass any requested first deadline. A new series otherwise starts with a deadline at local end of day today. If the tool reports a conflict, inspect the existing series before making changes.

**Recurring tasks:** While `iter` is experimental, default to `recur` for compatibility whenever it can express the requested schedule. Use `iter` only when the requested behavior requires it. For rolling habits such as bathing or shaving “at least once every three days,” treat the interval as the maximum time between completions. With Taskwarrior 3.6.0 or later, use `iter:3d iter_type:chained` for those habits. Use chained recurrence whenever the next deadline should be measured from completion, including when the intended maximum gap is implicit in the habit. Set the first deadline independently from the repeat interval, for example `task add 'Get haircut' due:now+7days iter:3wk iter_type:chained`. Marking the current iteration `done` creates one successor due three weeks after completion. Use `+PENDING` to find ordinary and iterative tasks, or `+ITERATIVE` to find just iterative tasks. Legacy `recur` follows its original schedule and cannot be combined with `iter` on the same task. Verify the current iteration and its settings after syncing.

**Daily reminder.** Honor a start date and time already supplied. “Daily” supplies the interval, so there is no need to ask for a weekday. With legacy `recur`, use `due:` as the recurrence anchor. For a daily reminder starting at midnight, set both `wait:` and `due:` to the first local midnight. For example:

```sh
task add project:recreation wait:2026-12-03T00:00:00 due:2026-12-03T00:00:00 recur:daily -- "Play a game of chess"
```

Use the user's actual local date, time, and project. After syncing, verify the template, the first occurrence, and the requested fields in JSON export.

**Changing an existing recurrence:** Start with the supplied UUID. If it identifies a legacy `recur` occurrence, inspect its `parent` template and the active occurrences before changing the series. When converting recurrence types, preserve the interval, next deadline, and other task details unless the user requests changes. Test the conversion in an isolated Taskwarrior database first. After applying the change, sync and verify by UUID that exactly one active series remains and that its current occurrence has the intended deadline and recurrence settings.
