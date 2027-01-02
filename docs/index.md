# Get to work with TaskScout

Tackle your to-do list and plan your day, with an AI assistant. TaskScout is an MCP server for AI agents such as ChatGPT Codex and OpenCode. The agent runs Taskwarrior on your computer. Chat with it there or connect remotely from your phone. Turn a brain dump into a task list, or line up a whole project so each task unlocks the next.

[Install TaskScout](install.md) on your own computer with one command, or try [TaskScout Cloud](https://cloud.taskscout.org) — designed to be the world’s most private AI-assisted task list service, with enforced privacy against co-tenants, cybercriminals, and state-level adversaries. [How it works →](#open-source-and-taskscout-cloud)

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
Yes, please. It’s for Aunt June. She sent me a tiny ceramic frog, which now lives on my desk. Oh, and I paid that bill. Remind me to buy stamps for the card.
</div>
</div>

<div class="example-turn" markdown="1">
<button type="button" class="example-portrait example-zoom-trigger" data-caption="TaskScout" aria-label="Enlarge TaskScout profile picture"><img src="assets/taskscout-icon.svg" alt="" width="36" height="36"></button>
<div class="example-message" markdown="1">
- Completed *Pay electricity bill*.
- Added *Buy stamps*.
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

TaskScout improves how date-only deadlines are interpreted. Whereas Taskwarrior’s `due:friday` sets a deadline at the *start* of Friday, TaskScout’s “due Friday” gives you until the *end* of Friday to finish. It saves the deadline as `23:59:59` local time but shows only the date.

A date-only *reminder* or *scheduled start*, on the other hand, takes effect at the start of the day.

## Methodologies

TaskScout draws on Getting Things Done for next actions and the weekly review, and on Personal Kanban for tracking and limiting work in progress.

When you ask what to work on next, TaskScout uses [Taskwarrior’s urgency scoring](https://taskwarrior.org/docs/urgency/) to weigh factors such as approaching deadlines, priority, and whether finishing a task would unblock other work.

TaskScout’s enhanced burndown chart follows [Mike Cohn’s release burndown method](https://www.stat.cmu.edu/~brian/nynke/726-2021/612%20materials/36-612_Agile%20Estimating%20and%20Planning%20by%20Mike%20Cohn.pdf#page=219), showing how much work was completed and how the scope changed.

## Open source and TaskScout Cloud

TaskScout itself is free and open source under the AGPLv3. You can install it on your own computer, inspect every line, and run it indefinitely without paying a cent.

**TaskScout Cloud** is the proprietary infrastructure built to run TaskScout for multiple subscribers without requiring you to trust the operator, the host machine, or the network between them. It is designed to provide the strongest enforced privacy of any AI-assisted productivity service — against malicious co-tenants, external hackers, criminal and terrorist groups, and intelligence agencies alike — by ensuring that plaintext data stays outside everyone’s reach, including ours:

- **Encrypted all the way inside.** Public entry points and host systems forward only opaque encrypted traffic. Transport encryption ends solely inside a hardware-isolated execution environment in Stockholm, so intermediaries never handle your credentials, requests, or tasks.
- **Tamper-evident software, verified by hardware.** The running environment boots from an immutable, integrity-checked image with debugging disabled. Decryption keys are released only after hardware attestation proves that the exact expected code and environment are running — a policy check enforced below the operating system, not a promise in a privacy policy.
- **Strict per-account isolation.** Each subscriber operates in an isolated process with ephemeral working memory and a separately encrypted state snapshot keyed to an opaque identifier. Routine server logs record only static diagnostic codes — never task titles, notes, or conversation text.
- **Anonymous by default.** Sign-up asks for no email address, no name, and no profile. Inactive accounts are cleared automatically after thirty days.
- **No silent backdoors.** Even with full administrative access to the underlying infrastructure, TaskScout LLC cannot unlock a subscriber’s stored state outside the attested environment. When you want help troubleshooting, the opt-in `diagnostics` tool generates a preview-only, secret-scrubbed bundle that you inspect before sharing — and it never transmits anything on its own.

Hardware-enforced privacy has one clear boundary: TaskScout Cloud cannot control what happens to text once your own AI client sends it to an external model provider. To keep even that step on hardware you control, you can run TaskScout against a local model or self-host it at any time, and you can always export your Taskwarrior data with no lock-in.

Operating confidential multi-tenant infrastructure takes dedicated attested hardware, continuous security engineering, and ongoing operations. Your subscription pays directly for that defense — not for ads, not for data brokering, and not for an artificial wall around open-source code.
