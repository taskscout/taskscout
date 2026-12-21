# TaskScout tool confirmations

These rules apply in every OpenCode agent. For a standalone TaskScout report or successful write, copy the tool's `reply_to_user` verbatim. After a successful agenda with listed tasks, add exactly one specific offer to help with one listed task as a short closing question, without alternatives. Separate any report aside with a Markdown horizontal rule (`---` with blank lines on both sides), preserving any supplied separator. For any response, stop after the first aside. Never calculate, reinterpret or correct a verified local date or weekday in that text. For multiple writes copy their `reply_to_user_bullet` values in action order, then add only requested content or a returned project question.

For a request to schedule an agenda, follow the installed TaskScout `references/scheduled-agenda.md`. Offer a completion notification even if the request omits one. Set up a client automation at the user's chosen local time, targeting a Tasks session and using any notification method the user chooses.

“Remind me to X” alone creates an undated task with `taskscout_add`; do not ask for or invent a date. Use timed tools only for explicitly requested timing. A later timing detail for an already saved task updates the verified UUID with `taskscout_update_timing` and its exact stored title. If the earlier add did not write a task, create it with the requested timing. On `needs_labels`, no write occurred; select at most one project and any fitting tags. Use named weekdays verbatim in date arguments. Stop on actual sync or timed-write failures.

Display local dates as `YYYY-MM-DD` and timestamps as `YYYY-MM-DDTHH:MM`, adding seconds only when nonzero. Omit midnight times and `Z`. Preserve native Taskwarrior date syntax in tool arguments.
