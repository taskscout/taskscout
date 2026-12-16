# Get to work with TaskScout

Tackle your to-do list and plan your day, with an AI assistant. TaskScout is a skill for AI agents such as ChatGPT Codex. The agent runs Taskwarrior on your computer. Chat with it there or connect remotely from your phone. Turn a brain dump into a task list, or line up a whole project so each task unlocks the next.

[Install TaskScout](install.md) with one command, then start getting things done.

## Example conversation

<div class="example-conversation" markdown="1">

<div class="example-turn example-user" markdown="1">
<button type="button" class="example-portrait example-zoom-trigger" data-caption="Jamie" data-zoom-src="assets/jamie-back-off.jpg?v=3" data-zoom-alt="Charcoal truck mudflap with Yosemite Sam above the words BACK OFF" aria-label="Enlarge Jamie profile picture"><img src="assets/you-silhouette.svg?v=5" alt="" width="36" height="36"></button>
<div class="example-message" markdown="1">
What’s on my agenda today?
</div>
</div>

<div class="example-turn" markdown="1">
<button type="button" class="example-portrait example-zoom-trigger" data-caption="TaskScout" aria-label="Enlarge TaskScout profile picture"><img src="assets/taskscout-icon.svg" alt="" width="36" height="36"></button>
<div class="example-message" markdown="1">
**Due today**

- Pay electricity bill

**Up next**

- Mail thank-you card

I can draft a short note for the card.
</div>
</div>

<div class="example-turn example-user" markdown="1">
<button type="button" class="example-portrait example-zoom-trigger" data-caption="Jamie" data-zoom-src="assets/jamie-back-off.jpg?v=3" data-zoom-alt="Charcoal truck mudflap with Yosemite Sam above the words BACK OFF" aria-label="Enlarge Jamie profile picture"><img src="assets/you-silhouette.svg?v=5" alt="" width="36" height="36"></button>
<div class="example-message" markdown="1">
Yes, please. It’s for Aunt June. She sent me a tiny ceramic frog, which now lives on my desk. I paid that bill. Remind me to buy stamps for the card.
</div>
</div>

<div class="example-turn" markdown="1">
<button type="button" class="example-portrait example-zoom-trigger" data-caption="TaskScout" aria-label="Enlarge TaskScout profile picture"><img src="assets/taskscout-icon.svg" alt="" width="36" height="36"></button>
<div class="example-message" markdown="1">
- Completed and synced *Pay electricity bill*.
- Added and synced *Buy stamps*.
- *Mail thank-you card* — depends on: *Buy stamps*.

> Dear Aunt June,
>
> Thank you for the tiny ceramic frog. He’s taken up residence on my desk and already looks like he has strong opinions about my work. I adore the little tyrant.
>
> With a grateful ribbit,<br>
> Jamie
</div>
</div>

<div class="example-turn example-user" markdown="1">
<button type="button" class="example-portrait example-zoom-trigger" data-caption="Jamie" data-zoom-src="assets/jamie-back-off.jpg?v=3" data-zoom-alt="Charcoal truck mudflap with Yosemite Sam above the words BACK OFF" aria-label="Enlarge Jamie profile picture"><img src="assets/you-silhouette.svg?v=5" alt="" width="36" height="36"></button>
<div class="example-message" markdown="1">
Thanks. How am I doing on my home tasks?
</div>
</div>

<div class="example-turn" markdown="1">
<button type="button" class="example-portrait example-zoom-trigger" data-caption="TaskScout" aria-label="Enlarge TaskScout profile picture"><img src="assets/taskscout-icon.svg" alt="" width="36" height="36"></button>
<div class="example-message" markdown="1">
You're welcome. In the past fortnight, you’ve added 5 tasks, completed 3, and deleted 1 in your home project.

<button type="button" class="example-chart example-zoom-trigger" aria-label="Enlarge home task burndown chart"><img src="assets/example-burndown.png?v=2" alt="Home task burndown from 2027-11-23 to 2027-12-06, showing completed, started, and pending tasks"></button>
</div>
</div>
</div>

## TaskScout features

- **Turn a brain dump into a plan.** Add tasks in natural language, set reminders and deadlines, and link steps so each unlocks the next. TaskScout can infer the right project and tags from your definitions.
- **See what needs attention.** Get today’s agenda with a rotating sample of overdue tasks. Use the weekly review to catch deferred work and projects that need a next action.
- **Repeat work on your terms.** Use a fixed schedule or chained recurrence, like getting a haircut three weeks after your last one.
- **Find out if you’re catching up.** A burndown chart shows whether your backlog is shrinking and when it might clear.
- **Browse projects and tags.** See task counts and project completion criteria.
- **Unicode-aware task lookup.** TaskScout extends Taskwarrior’s search to match across accents and capitalization. Search for “résumé” or “resume” to find tasks written either way.
- **Works alongside the Taskwarrior CLI.** Both share the same task database. I often use the CLI at my desk, and TaskScout on the go or mid-conversation.

### Deadlines

TaskScout improves on [Taskwarrior’s naïve interpretation](https://taskwarrior.org/docs/dates/) of date-only deadlines. In Taskwarrior, `due:friday` means `00:00` at the start of Friday. In TaskScout, “due Friday” gives you **all of Friday to finish**. TaskScout sets the deadline to `23:59:59` local time and shows just the date.

Date-only reminders and scheduled starts use `00:00` (Taskwarrior-style, because here it makes sense), so the task is available from the start of the day. If you specify a time, TaskScout saves and shows it.

## Methodologies

TaskScout draws on [Getting Things Done](https://gettingthingsdone.com/what-is-gtd/) for next actions and the weekly review, and on [Personal Kanban](https://personalkanban.com/learn/personal-kanban/) for tracking and limiting work in progress.

When you ask what to work on next, TaskScout uses [Taskwarrior’s urgency scoring](https://taskwarrior.org/docs/urgency/) to weigh factors such as approaching deadlines, priority, and whether finishing a task would unblock other work.

TaskScout’s enhanced burndown chart follows [Mike Cohn’s release burndown method](https://www.stat.cmu.edu/~brian/nynke/726-2021/612%20materials/36-612_Agile%20Estimating%20and%20Planning%20by%20Mike%20Cohn.pdf#page=219), showing how much work was completed and how the scope changed.
