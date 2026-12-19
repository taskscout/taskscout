# Work in progress and weekly review

## Work in progress

For “What should I finish?”, call `in_progress` or run `task_reports.py finish`. Show visible started tasks oldest first, their age, and any blockers. Lead with the suggested action if one is available. Use an explicit work-in-progress limit only when the user has supplied one or `TASKSCOUT_WIP_LIMIT` is configured. For a one-off limit, pass `wip_limit` to `in_progress` or `next`, or use `--wip-limit N` in the CLI.

When the next-action report shows the work-in-progress limit has been reached, show the count and limit, then the suggested task to finish or unblock before offering new work. If nothing can be continued or unblocked from the report, say so. Visible started tasks count toward the limit even while blocked. The limit is advisory.

## Weekly review

Use `review` for a Getting Things Done-style review. Include the full visible overdue list with original due dates and blockers, visible upcoming deadlines through the next seven days, deferred tasks, and Taskwarrior projects with open work but no available next action. Use the user's existing Waiting For and Someday/Maybe tags when known. For the CLI pass `--waiting-for-tag NAME` and `--someday-tag NAME`. Show tasks hidden until a date under Deferred until. Put any question about what to finish, renegotiate, delegate, defer, or drop after the divider. Make changes only when requested.

When the weekly review returns “Finite projects to close out,” list each project and its finish condition. Ask whether the condition was met or there is another action to add in the aside after the divider. An unconfirmed closeout remains eligible for future weekly reviews, including older prompts merely recorded as shown. A ready task in a different project does not satisfy the exact project’s next-action check. A project with any open task, including a deferred task or recurring template, cannot qualify for closeout.

If the user confirms that the finish condition was met, call `confirm_project_closeout` with the report’s exact project name and event, or run `scripts/project_metadata.py closeout NAME EVENT`. Keep the event available for a follow-up and out of the review text. Confirmation records the outcome for that cycle in the glossary. If the user asks to defer, use `snooze_project_closeout` or `scripts/project_metadata.py snooze-closeout NAME EVENT`. The default is seven days. Pass `days` or a resolved local ISO date via `until_date` (CLI `--days` or `--until-date`) when specified. A snoozed closeout returns at the next weekly review on or after that date if the same project still qualifies. If more work is needed, add a task only when requested. Perpetual projects and entries without an explicit finite intention continue through the ordinary review and definition-prompt workflows.

During a review, surface old planning dates for the user’s decision before clearing them. See the [GTD Weekly Review checklist](https://gettingthingsdone.com/wp-content/uploads/2016/04/GTD-WeeklyReview.pdf).
