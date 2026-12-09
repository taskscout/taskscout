# Get to work with TaskScout

Tackle your to-do list and plan your day, with an AI assistant. TaskScout is a skill for AI agents such as Codex. The agent runs Taskwarrior on your computer. Chat with it there or connect remotely from your phone. Turn a brain dump into a task list, or line up a whole project so each task unlocks the next.

[Install TaskScout](install.md) with one command, then start getting things done.

- **Plan the day.** See scheduled tasks, deadlines, active work, and next tasks.
- **Make changes.** Add tasks and set reminders.
- **Repeat tasks.** Use a fixed schedule or restart the interval when you finish, like watering plants three days after you last watered them.
- **Manage subtasks.** Optionally, parent tasks can finish automatically when all subtasks are complete.

## Deadlines, reminders, and dependencies

- “The invoice has to go out today” sets a deadline for 23:59:59 in your local time. “Give me a nudge today” makes the task visible at midnight at the start of today.
- “By eoy” means the end of December 31. “Ping me at eoy” uses the start of December 31. You can give a reminder time and a deadline for the same task.
- “First reserve the hall, then print the signs, and only after that send the invitations” creates a chain. Printing depends on reserving, and sending depends on printing.

After a synced write, TaskScout confirms the verified change and any timing. For a chain, it reports the order after verifying the stored links.

## Example conversation

<div class="example-conversation" markdown="1">

<div class="example-turn example-user" markdown="1">
<div class="example-portrait"><img src="assets/you-silhouette.svg?v=5" alt="You" width="36" height="36"></div>
<div class="example-message" markdown="1">
What’s on my agenda today?
</div>
</div>

<div class="example-turn" markdown="1">
<div class="example-portrait"><img src="assets/taskscout-icon.svg" alt="TaskScout" width="36" height="36"></div>
<div class="example-message" markdown="1">
**Due today**

- Pay electricity bill

**Up next**

- Mail thank-you card

I can draft a short note for the card.
</div>
</div>

<div class="example-turn example-user" markdown="1">
<div class="example-portrait"><img src="assets/you-silhouette.svg?v=5" alt="You" width="36" height="36"></div>
<div class="example-message" markdown="1">
Yes, please. It’s for Aunt June. She sent me a tiny ceramic frog, which I put on my desk. I paid that bill. Remind me to buy stamps for the card.
</div>
</div>

<div class="example-turn" markdown="1">
<div class="example-portrait"><img src="assets/taskscout-icon.svg" alt="TaskScout" width="36" height="36"></div>
<div class="example-message" markdown="1">
Marked **Pay electricity bill** complete and added **Buy stamps**. I set **Mail thank-you card** to wait until you’ve bought the stamps.

> Dear Aunt June,
>
> Thank you for the tiny ceramic frog. He’s taken up residence on my desk and already looks like he has strong opinions about my work. I adore the little tyrant.
>
> With a grateful ribbit,<br>
> Jamie
</div>
</div>
</div>
