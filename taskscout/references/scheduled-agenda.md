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

The helper creates or updates an automation named **Daily TaskScout agenda** with the exact local time and returns its saved ID, status, next run, and Tasks session. Use `--name` for a separately identified existing agenda schedule. It leaves an existing paused schedule paused. If enabling it is requested, resume it through OpenCode and verify its status. The helper accepts `--directory` for the location that has TaskScout access and `--opencode` for the verified CLI. Use `--notify-phone` to check the configured mobile notification route. Existing iPhone session settings and attention-alert markers are recognized when changing the time. Use `--no-phone-notification` to remove the optional attention-alert marker. Manage native phone notification preferences in the app itself.

#### Official OpenCode Mobile notifications

Pair the official [OpenCode Mobile app](https://opencode.ai/mobile) with the OpenCode 2 server using `opencode pair --remote` on the host. Allow notifications on the intended phone. Use the app's built-in notification setup for the user's platform:

- **iPhone:** In the app's Notifications settings, verify that the server's notification plugin is installed and active. If needed, use the app's **Set Up with OpenCode** action or install the official `opencode-mobile-notifications` plugin with `opencode plugin add opencode-mobile-notifications`, with the user's requested notification setup. Open the dedicated agenda session in the iPhone app and turn on **Always Notify** in its session details. The app establishes and maintains the notification callback for that session. The helper recognizes the active `opencode-notify-callback` plugin and the session's `metadata.notification.always` setting and HTTPS callback. If the session is new and still needs setup, the helper saves the schedule and reports the remaining app step. Rerun it with `--notify-phone` after enabling Always Notify. Treat the callback as private and keep it out of prompts, terminal output, and logs.
- **Android:** Allow notifications in Android and enable the official app's native OpenCode server notifications for all activity so successful runs can generate alerts. The helper checks the server's active, unexpired core push registrations and the selected session's notification level.

For a custom automation that creates a fresh root Tasks session each run, use the official iPhone app to configure Always Notify on its designated controller session, then carry that session's notification metadata into each new root session through the local OpenCode API. Refresh the source when the phone renews its callback. Preserve the existing automation action and schedule when editing it. If the callback is missing or unavailable, generate the report and report the delivery limitation. See the [official iOS notification implementation](https://github.com/anomalyco/opencode-mobile/blob/dev/ios/docs/drawer-and-settings.md#notifications-and-the-app-badge).

Native notification previews can contain summaries generated by OpenCode. Confirm the user's preview preferences and use the phone's notification settings accordingly. Test actual delivery because readiness checks alone cannot confirm that a notification appears.

#### Optional attention-only alerts

For a compatible core-push connection configured for attention-only notifications, TaskScout ships an opt-in [scheduled phone alerts plugin](scheduled-phone-alerts.ts). It sends a generic attention alert for explicitly marked scheduled prompts and opens the associated session. This is useful when native completion alerts are insufficient.

- Check the server's version and [plugin API](https://opencode.ai/docs/build/plugins/server/). Inspect existing notification plugins before installing. If a compatible `scheduled-phone-alerts` plugin is already active, reuse it. With the user's requested setup, copy the shipped template into the server's OpenCode plugin directory, such as `${XDG_CONFIG_HOME:-$HOME/.config}/opencode/plugins/scheduled-phone-alerts.ts`. Preserve existing plugin files. Reload or restart OpenCode and verify the plugin is active.
- Pass `--notify-phone` with the helper. It selects the official iPhone callback or native all-activity push when configured. For an eligible attention-only core device, it appends `[notify-phone]` on its own final line and checks the optional plugin. For custom automations using this optional plugin, apply the marker only to the final delivered prompt. Omit it for official iPhone callback notifications and other native delivery. Leave it out of the report itself.
- If the experimental core push interfaces or pairing are unavailable, use a supported official alert or another approved private notification method.

The helper saves the schedule. Use OpenCode's **Run now** for one verification run after notification setup, unless the user prefers to verify the first scheduled occurrence. It preserves the next daily occurrence.

### Codex or ChatGPT

Use the client's own scheduled task or automation feature if present. Select a local execution environment with the installed TaskScout skill or MCP and its Taskwarrior data. In the desktop app, keep the machine and app running when local access is required. Verify that the chosen project or chat can read the user's task data. Schedule the daily prompt, then enable the available completion/push notification in the client's settings and verify delivery to the user's device. See [ChatGPT scheduled tasks](https://learn.chatgpt.com/docs/automations?surface=app).

### Claude Code or another local agent

Prefer local scheduled tasks when offered by the installed client, for example [Claude Code Desktop scheduled tasks](https://code.claude.com/docs/en/desktop-scheduled-tasks). Choose the local execution option and confirm the installed tools are accessible unattended. Claude Code Desktop may stagger the actual start time by a few minutes and run a missed agenda when the computer wakes. Explain timing or catch-up behavior when relevant. For a client with no durable native scheduling, use the user's operating system scheduler (such as launchd, systemd user timers, or Windows Task Scheduler) to invoke its supported noninteractive agent command. Ensure it receives the agenda prompt and can invoke TaskScout independently of a terminal window. Store results privately; use the client's own notification or an already-configured system or mobile channel. Test the actual delivery mechanism.

Cloud schedulers are appropriate only when the real TaskScout data and tools are reachable in that execution environment. If no trustworthy notification method is available, report that limitation and ask which available delivery surface the user prefers.

## Verify the outcome

Read the saved schedule back and confirm its destination, time, time zone, active status, and next run. Run one verification report as part of notification setup unless the user prefers to wait for the first scheduled occurrence. Verify that the generated output is a real TaskScout agenda plus the single appropriate assistance offer, that it has performed no task writes, and that the next daily occurrence remains scheduled. Check that the configured alert appears on the user's chosen device or ask them to confirm receipt if delivery is observable only there. Distinguish saved scheduling and successful notification delivery in the confirmation. Include how to adjust the daily time or pause the schedule later.
