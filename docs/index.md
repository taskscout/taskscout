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
Marked **Pay electricity bill** complete and added **Buy stamps**. I set **Mail thank-you card** to wait until you’ve bought the stamps.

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

- **Capture and update tasks.** Add a task or turn a brain dump into a list. Set reminders and deadlines separately. Rename tasks, mark them complete, or restore tasks you completed or deleted.
- **Plan the day.** See what’s due, scheduled, in progress, and up next. The agenda and deadline reports sample overdue work on a rotating basis. Ask for the full overdue list when you need it.
- **Finish what you’ve started.** See how long each task has been in progress and what it depends on. Set a work-in-progress limit to surface something to finish or unblock before starting more.
- **Sequence and repeat work.** Link prerequisites so each step unlocks the next. Repeat tasks on a fixed schedule or count from when you last finished. With the optional hook, a parent can finish when its last subtask is complete.
- **Organize projects.** List projects and tags with pending-task counts and saved definitions, or filter the tasks counted. Enable automatic labeling if you want it. Record what a project is for and how you’ll know it’s done.
- **Review the week.** See overdue and upcoming deadlines, deferred tasks, and projects without a next action. Review finite projects that may be ready to close.
- **See your progress.** Get activity totals and a daily or weekly burndown, filtered by project or tag. The chart distinguishes completed work from changes to the backlog and estimates when a shrinking backlog may clear.

## Methodologies

TaskScout draws on Getting Things Done for next actions and the weekly review, and on personal Kanban for tracking and limiting work in progress.

The enhanced burndown chart uses Mike Cohn’s approach to show completed work and changes in scope separately. [Mike Cohn’s release burndown bar chart](https://www.stat.cmu.edu/~brian/nynke/726-2021/612%20materials/36-612_Agile%20Estimating%20and%20Planning%20by%20Mike%20Cohn.pdf#page=219)
