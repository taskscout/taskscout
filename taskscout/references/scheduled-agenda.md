# Scheduled daily agenda

Help a user receive a fresh TaskScout agenda every day at a chosen local time, with a notification that leads to the result. This is an agent scheduling workflow. An ordinary recurring Taskwarrior task or reminder cannot generate the report.

## Establish the desired setup

- Use the user's requested local clock time. If it is missing, ask which daily time they prefer. Resolve the user's IANA time zone from their settings or confirmed location. Ask only if it is unclear. Schedule by local clock time in that zone so daylight saving changes preserve the chosen hour.
- Confirm the agent client and where Taskwarrior and TaskScout run. Offer a completion notification even if the user asked only for a schedule. If the user has no established delivery preference, offer an available mobile push, desktop notification, or other private channel and ask whether they want it. Combine this with the preferred-time question if both details are missing. When the schedule is already specified, save it and make the notification offer as the closing question. Respect an existing choice or an explicit decline, and enable only the chosen notification route. Inspect available scheduling and notification features first. Keep the same Taskwarrior data, sync settings, and local zone as an ordinary agenda request.
- Run a normal read-only agenda to verify the environment if needed. Use a scheduler that can reach this same Taskwarrior installation and an agent capable of the assistance offer. If the host must stay awake or a client must remain running, explain that dependency.
- For unattended execution, verify that the agent has the permission needed to read and sync the agenda and to deliver the chosen alert. Resolve approval prompts during the test run with the narrow access needed for this report.
- Check existing schedules for the daily agenda. Update the matching automation in place when changing the time or delivery. Preserve its prompt, history, and notification choice. If multiple schedules match, clarify which one to change.

Use this prompt for a new daily report:

> Use TaskScout to show my complete agenda for today. If any tasks are listed, add a Markdown horizontal rule (`---` with blank lines on both sides), followed by exactly one specific, practical offer to help with exactly one listed task, without alternatives. Wait for my choice before acting.

Use the normal agenda tool and its read-only sync/error handling. The report must show current tasks every run. Keep a private, accessible chat or report history, and send a completion notification that opens the result when possible. Keep task details out of notification previews unless the user specifically wants them included. Use the user's existing trusted notification service; request their approval before adding a new destination or service.

## Choose the available scheduler

### OpenCode 2

Use OpenCode's native automations when available. Set them up in a general-purpose agent such as Build with access to configuration and the installed TaskScout helpers. The dedicated **Tasks** primary agent runs the scheduled reports.

1. Inspect the installed OpenCode version and confirm automations are available and TaskScout MCP is connected. Use the client's automation tools, Automations view, or local `opencode api` interface. See [OpenCode automations and API](https://opencode.ai/docs/build/api).
2. Use a dedicated root session with agent ID `Tasks` and a prompt action explicitly targeting that session. An automation that sends a prompt to a generic subagent can select different instructions. Verify the target session's agent and location before saving. Avoid switching unrelated sessions.
3. On supported OpenCode 2 versions with the `api` CLI, use the installed helper from a setup-capable agent. Pass the absolute helper path and verified executable if OpenCode is outside PATH. For example, for a user who chooses 08:30 in Europe/Paris:

```sh
python3 scripts/schedule_opencode_agenda.py --time 08:30 --timezone Europe/Paris
```

The helper creates or updates an automation named **Daily TaskScout agenda** with the exact local time and returns its saved ID, status, next run, and Tasks session. Use `--name` for a separately identified existing agenda schedule. It leaves an existing paused schedule paused. If enabling it is requested, resume it through OpenCode and verify its status. The helper accepts `--directory` for the location that has TaskScout access, `--opencode` for the verified CLI, and `--notify-phone` once the optional phone bridge is ready. Existing phone delivery is preserved when adjusting the time. Use `--no-phone-notification` to switch to native client notifications.

#### Mobile notifications

Use native completion push if the paired mobile client can deliver the scheduled report that way. Test that a completed automation produces an alert, particularly when the phone is set to receive attention-needed notifications only.

When a compatible OpenCode 2 client supports experimental phone push and normal completion alerts are insufficient, TaskScout ships an opt-in [scheduled phone alerts plugin](scheduled-phone-alerts.ts). It runs on the OpenCode server, sends an attention notification for explicitly marked scheduled prompts, and opens the associated session. The notification contains a generic completion message rather than task contents.

- Pair the mobile client with the OpenCode server using the client's supported connection process. Check that notifications are allowed on the intended device, and that OpenCode's push system and the target session are enabled. If multiple devices are paired, verify their notification preferences. Use the client's pairing flow for credentials.
- Check the server's version and [plugin API](https://opencode.ai/docs/build/plugins/server/). Inspect existing notification plugins before installing. If a compatible `scheduled-phone-alerts` plugin is already active, reuse it. With the user's requested mobile notification setup, copy the shipped template into the server's OpenCode plugin directory, such as `${XDG_CONFIG_HOME:-$HOME/.config}/opencode/plugins/scheduled-phone-alerts.ts`. Preserve existing plugin files. Reload or restart OpenCode and verify the plugin is active.
- Pass `--notify-phone` with the scheduling helper, or append `[notify-phone]` on its own final line in the scheduler's delivered prompt. The helper checks for an active plugin and an eligible paired device. The marker is a contract with this plugin only, and should be omitted when other notification methods are used. It should not appear in the agenda report itself.
- This plugin uses OpenCode's experimental idle-session and push interfaces. If these interfaces or phone pairing are unavailable, use a supported native alert or another approved private notification method.

The helper saves the schedule. Use OpenCode's **Run now** for one verification run after notification setup, unless the user prefers to verify the first scheduled occurrence. It preserves the next daily occurrence.

### Codex or ChatGPT

Use the client's own scheduled task or automation feature if present. Select a local execution environment with the installed TaskScout skill or MCP and its Taskwarrior data. In the desktop app, keep the machine and app running when local access is required. Verify that the chosen project or chat can read the user's task data. Schedule the daily prompt, then enable the available completion/push notification in the client's settings and verify delivery to the user's device. See [ChatGPT scheduled tasks](https://learn.chatgpt.com/docs/automations?surface=app).

### Claude Code or another local agent

Prefer local scheduled tasks when offered by the installed client, for example [Claude Code Desktop scheduled tasks](https://code.claude.com/docs/en/desktop-scheduled-tasks). Choose the local execution option and confirm the installed tools are accessible unattended. Claude Code Desktop may stagger the actual start time by a few minutes and run a missed agenda when the computer wakes. Explain timing or catch-up behavior when relevant. For a client with no durable native scheduling, use the user's operating system scheduler (such as launchd, systemd user timers, or Windows Task Scheduler) to invoke its supported noninteractive agent command. Ensure it receives the agenda prompt and can invoke TaskScout independently of a terminal window. Store results privately; use the client's own notification or an already-configured system or mobile channel. Test the actual delivery mechanism.

Cloud schedulers are appropriate only when the real TaskScout data and tools are reachable in that execution environment. If no trustworthy notification method is available, report that limitation and ask which available delivery surface the user prefers.

## Verify the outcome

Read the saved schedule back and confirm its destination, time, time zone, active status, and next run. Run one verification report as part of notification setup unless the user prefers to wait for the first scheduled occurrence. Verify that the generated output is a real TaskScout agenda plus the single appropriate assistance offer, that it has performed no task writes, and that the next daily occurrence remains scheduled. Check that the configured alert appears on the user's chosen device or ask them to confirm receipt if delivery is observable only there. Distinguish saved scheduling and successful notification delivery in the confirmation. Include how to adjust the daily time or pause the schedule later.
