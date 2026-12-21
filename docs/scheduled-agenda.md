# Get a daily agenda

TaskScout can help you arrange a daily agenda report at the time you choose. Ask in your agent chat:

> Send me my TaskScout agenda every day at 8:30 AM and notify me on my phone when it's ready.

Choose your own time and notification preference. If you ask for a daily report without specifying delivery, TaskScout will offer a completion notification. Your report includes today's agenda and, when it lists tasks, one specific offer of assistance.

## Set up the schedule

Your agent will help select an appropriate scheduler for your installation. The scheduled agent needs access to the same Taskwarrior data and settings you use for ordinary TaskScout requests. Keep the host available when your tools run locally.

- **OpenCode 2:** Ask Build to configure the automation and its notification options. The scheduled prompt runs in a dedicated **Tasks** session. For the official [OpenCode Mobile app](install.md#use-taskscout-from-your-phone), allow notifications. On iPhone, use the app’s **Notifications** settings to set up its notification plugin, then turn on **Always Notify** for the agenda session. On Android, enable completion notifications in the app’s server notification settings.
- **Codex or ChatGPT:** Ask your client to schedule a daily local task with access to TaskScout and enable completion notifications for your device. Use its Scheduled view to manage reports.
- **Claude Code or another agent:** Use the client's local scheduler where available. Your agent can help with an operating system scheduler and a supported notification channel when necessary.

## Try it once

Ask your agent to run a test report and check the alert on the device where you want to receive it. The scheduled report should remain available in its chat or history, ready for you to review.

Afterwards you can ask to change the time, change where you receive notifications, or pause the daily report.
