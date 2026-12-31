# Dedicated OpenCode tools

TaskScout exposes named OpenCode tools for agenda, overdue and due-today deadlines, next actions, weekly review, history and burndown, task creation, automatic label choices, open and closed task lookup, rename, completion, undo of completion and deletion, and lookup aliases. Each calls the shared Taskwarrior helpers.

In OpenCode 2, TaskScout tools work directly in existing agents such as Build. To optionally register a **task** primary agent, rerun the installer with `--install-agent` or answer yes when prompted interactively. If a preferred name is already taken by another config entry, the installer falls back automatically by appending a number starting with 2 (`task` → `task-2`, `task-3`, … for agents; `taskscout` → `taskscout-2`, `taskscout-3`, … for the local MCP server) while reusing existing TaskScout-managed entries on upgrades. It uses [compact instructions](opencode-agent.md), TaskScout tools and read access to TaskScout documentation. Select it for personal task management or use `opencode run --agent task`. For mixed requests that need general-purpose tools, select Build.

Use `add` (with native Taskwarrior `iter` syntax and `recurrence_type`) for new recurring tasks, supplying `due_date` and optional `due_time`, plus optional `wait_date`/`wait_time` when the first occurrence should wait until a reminder date. Pass `targets` (`[{uuid, expected_title}]`) to `add` to duplicate verified tasks with optional `replace_text`/`with_text`, tag/field overrides, and intra-group dependency remapping (or `clear_dependencies=true`). Use `modify` (with `title` or `replace_text`/`with_text`, timing, labels, or `targets`) to edit tasks or set/change a bounded native rule on an existing series. See [Recurring tasks](recurrence.md). Calendar-date parameters use `_date` and clock-time parameters use `_time`.

The TaskScout installer registers the server when it finds OpenCode and `uv` on your PATH. Restart OpenCode to load the tools. The standalone runtime lives in `${XDG_DATA_HOME:-$HOME/.local/share}/taskscout/mcp`.

For manual setup in OpenCode 2, merge this server into `mcp.servers`. In OpenCode 1, place the server directly under `mcp` and omit `codemode`. Replace the path and time zone with your own. The server needs `uv`, Python 3.10 or later, and Taskwarrior on its PATH.

```json
{
  "mcp": {
    "servers": {
      "taskscout": {
        "type": "local",
        "codemode": false,
        "command": ["uv", "run", "--no-project", "--with", "mcp==1.30.0", "python", "/absolute/path/to/taskscout/mcp/scripts/taskscout_mcp.py"],
        "environment": {"TASKSCOUT_TIMEZONE": "Europe/London"}
      }
    }
  }
}
```

Set `TASKSCOUT_TIMEZONE` in each instance’s TaskScout server environment to the user’s own IANA time zone. OpenCode passes the local day and clock time directly to TaskScout. For a bare weekday, pass the name so TaskScout resolves the first matching day on or after today in that time zone. Restart OpenCode after editing the server configuration.

To verify the setup, select TaskScout and ask for your next two tasks. Test writes in a disposable Taskwarrior database by adding one undated task and checking the stored record.

For a missing tag meaning, use `taskscout_save_tag_meaning` with `inferred: true` when automatic labeling is enabled and available examples of tag usage support a useful definition. Leave uncertain or redundant definitions unset. Use `inferred: false` when the user supplies or corrects a definition.

For automatic labeling, use `taskscout_labels` before creating a task. Select at most one project; an invalid multi-project selection returns `needs_labels` before writing. The tool returns the consent setting and observed project and tag meanings when enabled. Add tools accept the chosen names as `labels`. With labeling enabled, an add that omits `labels` returns `needs_labels` before writing. Send the chosen names or an empty list if none fit.

For local-only operation, the report tools respect `TASKSCOUT_SYNC=off`.

Ask for task history or burndown to get one sentence of activity totals and a PNG chart with the convergence estimate. The history tool uses `uv` to load Matplotlib on first use. The result includes the chart's path on the Taskwarrior host for clients that do not render MCP images.

For OpenCode clients that render tool images in timeline order, set `TASKSCOUT_SUMMARY_FIRST=1` in the TaskScout MCP server environment. In this mode the assistant gives the activity sentence once, then calls `show_chart` to display the PNG. Always assume the chart is successfully displayed for the user: do not repeat the summary or claim the chart could not be shown (even if the client appends a model-side image-input notice). Configure the model’s stop sequences to include `TASKSCOUT_CHART_COMPLETE` so the final completion marker stays out of the chat. For an OpenAI-compatible model, add the marker to the model’s `body.stop` array. Keep text-only models configured with `capabilities.input: ["text"]` in OpenCode so the PNG stays out of their inputs.

For Swift-Qwen4 in LM Studio, enable **Draft MTP** with **Max Draft Tokens 2**, **Min Draft Tokens 0**, and **Drafting Probability Cutoff 0.1**. Select that loaded model instance in OpenCode.

The installer includes the [global confirmation instructions](opencode-confirmations.md) for every OpenCode agent. For recognized standalone requests, the optional [verified reply filter](local-model-replies.md#verified-confirmations) displays the tool confirmation directly. To compare local models against synthetic requests, run the [TaskScout model evaluation](model-evaluation.md). For LM Studio, start with a 24,576-token context and match it in OpenCode. The latest Swift-Qwen4 agenda check with the focused TaskScout agent used 8,126 initial input tokens. The actual count varies with enabled tools and instructions. An 8,192-token context may fail before the first reply.

The default agenda shows all tasks due today and scheduled today (chronologically), up to three overdue tasks (or four when only four are overdue), all started tasks by descending urgency, and up to three urgent next actions bounded by the advisory WIP limit and a nine-bullet report cap. Overdue includes the most recent deadlines since yesterday began, then fills spare slots from the rotating older backlog.

- Copy the script-generated `reply_to_user` verbatim. It includes section headings, task bullets, and omission bullets. A single extra task is shown directly. Request `include_details` for custom reports requiring task metadata.
- End after the complete rendered report. For a successful agenda with listed tasks, add exactly one concrete offer to help with one listed task as a closing question, without alternatives. Separate any report aside with a Markdown horizontal rule (`---` with blank lines on both sides). Include at most one closing aside in any response. Add other content when the user explicitly requests it.
- All task reports return `reply_to_user` as complete Markdown and associate each listed task’s description with its verified UUID in structured data. Keep UUIDs and closeout events for follow-ups. If a task was omitted or the mapping is no longer available, use `query` (with `status: "open"`). Leave project-definition prompts out of the agenda.

Use the overdue tool for the complete list or weekly review to see deadlines, deferred work, and projects that need a next action.

If you already use tags for delegated follow-ups or Someday/Maybe, set `TASKSCOUT_WAITING_FOR_TAG` or `TASKSCOUT_SOMEDAY_TAG` in the server environment to their names. The weekly review surfaces those lists, and routine next-action results skip them.

Successful MCP task writes can return a `project_definition_prompt` when an active project needs a definition. After giving the verified task result, ask one short project-definition question in a separate paragraph without an “Optional” prefix, covering only the missing scope and/or completion criteria, and wait for the user's reply before calling `settings(action="save_project_metadata", ...)` (supply `finish_condition` only for `finite` projects). For an explicit definition review, call `settings(action="pending_project_metadata", review=true)`. Weekly review includes pending finite-project closeouts. Only call `settings(action="confirm_project_closeout", ...)` or `settings(action="snooze_project_closeout", ...)` when the user chooses to act. The default closeout snooze is seven days.

Ask what’s due today or coming due soon to see deadlines with the same overdue count and rotating sample as the daily agenda. The default upcoming window runs through the next seven days.

Ask “What should I finish?” for started tasks, their age, blockers, and a suggested action. In next actions and weekly review, TaskScout suggests an advisory limit of three only when four or more tasks are in progress and no choice is configured. Choose a different positive limit or unlimited if preferred. `settings(action="set_wip_limit", limit=...)` saves that choice across chats. `TASKSCOUT_WIP_LIMIT` can supply a default for users who have yet to save a preference.

When the user clearly implies that one task is necessary to do another, link the verified tasks and say which one now waits. For example, if the user asks to buy stamps for the card they plan to mail, add or find “Buy stamps,” then use `modify` with `add_prerequisite` set to the stamp task UUID on the card task UUID. A shared topic alone is insufficient.

## Security and isolation notes

TaskScout routes all script-level `task` CLI invocations through `scripts/task_runner.py`, which validates the `task` executable name, isolates child `stdin` (`DEVNULL` unless piping `import -` with validated JSON task objects free of control characters, disallowed `rc`/`hook` keys, or invalid UUID/status fields), enforces a single-command allowlist, restricts single-task mutations (`modify`, `done`, `delete`, `start`, `stop`, `annotate`, `denotate`) strictly to one pre-command task UUID (blocking `or`/multi-target widening and stray post-command arguments), restricts `rc.hooks=off` to read-only commands (`export`, `count`, `history.daily`) and `limit:<n>` to `export` filters, enforces explicit non-dotted modifier field allowlists and value validators on `add` and `modify` (blocking field abbreviations, dotted attributes, internal/identifier fields, `description`/`status`/`end` on `add`, empty `description` on `modify`, non-`pending` `status` on `modify`, invalid `depends` UUIDs, invalid `priority`/`project`/`iter_type`/`iter` values, and non-timestamp `due`/`scheduled`/`wait`/`end` values), enforces positional command/modifier rules, hardcoded `rc.*` overrides, `import -` (stdin only), `--` restricted to single non-empty text arguments on `add`/`annotate`/`denotate`, and C0/C1 control-character checks (both before and after `--`) while rejecting caller-supplied `rc`/`rc:`/`rc=`/`rc.*` overrides, `limit.*` query filters, command abbreviations, `--` before a command, and dangerous commands (`execute`, `exec`, `shell`, `edit`, `config`, `context`). Database-sourced UUIDs and project filter values are re-validated before passing back into `task` CLI commands, `task_runner.py` restricts `stdin` payloads strictly to `import -` (forcing `DEVNULL` for all other commands; `schedule_opencode_agenda.py` also forces `DEVNULL`, validates the `opencode` executable name, and validates session and automation IDs), `task_titles.py` rejects C0/C1 control characters in task titles before subprocess dispatch, `lookup_aliases.py`, `write_task.py`, and `on-exit-skill-labels` open private glossary and lock files with `O_NOFOLLOW` to refuse symlinks (and `install.sh` refuses symlinked service files), `request.py` and `reply_filter.py` refuse HTTP redirects, bound client socket timeouts, validate loopback `Host`/`Origin` headers against DNS rebinding and cross-origin proxy requests, and bound/validate request targets and response/proxy headers, line reads, and payloads (rejecting fragments, multi-level percent-encoded traversal/backslashes/control chars, malformed Keychain tokens, non-ASCII/duplicate `Content-Length`, missing HTTP/1.1 `Host`, trailing empty-port `Host` headers, duplicate or control-character forwarded headers, `GET` bodies, truncated bodies, invalid or duplicate upstream `Content-Type`, and oversized streams or SSE lines), and TaskScout exposes no MCP tool for editing `.taskrc`.

The OpenCode **Tasks** primary agent uses a default-deny permission policy (no outbound web search, fetch, or general shell tools) to reduce data-exfiltration risk. Prompt instructions alone cannot reliably prevent task data from leaking if an agent combines private task reads with untrusted web/email content and outbound network access in the same session. For web lookups or mixed tasks, switch to a general-purpose agent without TaskScout read access rather than granting outbound network tools to **Tasks**.

Future **Cloak & Dagger Mode** design options under consideration include:
- **Dual-agent / tainted-session isolation:** treat any session that reads task data as tainted and block outbound tools for the remainder of that session.
- **Write-only profile:** expose only capture tools (`add`, `annotate`) without read tools (`query`, `agenda`, `inspect`, `export`) when working alongside untrusted external content.
- **OS/network egress enforcement:** enforce outbound restrictions at the process or host level rather than relying on model compliance.
