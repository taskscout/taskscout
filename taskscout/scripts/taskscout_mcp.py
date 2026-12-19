"""Expose TaskScout reports and verified writes to OpenCode."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Annotated, Literal
from uuid import UUID, uuid4

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.fastmcp.utilities.types import Image
from mcp.types import TextContent
from pydantic import Field, PositiveInt

from lookup_aliases import glossary_path, read_glossary

mcp = FastMCP("taskscout", instructions=(
    "For recurring reminders, call ensure_recurring_reminder first. Pass ISO 8601 durations for ordinary intervals and a native bounded rule for an end date. "
    "Handle all requested task actions before replying. Use find_open then complete with "
    "the returned UUID when the user reports finishing an existing task. Use find_closed for undo only. "
    "For one successful task write, copy reply_to_user as a plain paragraph. "
    "For multiple successful writes, copy each reply_to_user_bullet in action order on consecutive lines. "
    "Put any requested draft after the confirmations. "
    "When a new action is needed for a known existing task, create the new action first, then "
    "link the existing task to it using link_dependency. For stamps for a card that is already "
    "on the agenda, Buy stamps is the new action and Mail thank-you card depends on it. "
    "After the verified task confirmation, present any project_definition_prompt as one short "
    "question in a separate paragraph without an Optional prefix. Ground it in the example tasks. If they suggest only "
    "part of the scope, ask for clarification before proposing a finish condition. "
    "Use only plain, unitalicized task descriptions in ordinary lists, including agenda and next. Italicize task titles in prose and dependency references. "
    "Start with the requested report. Use compact fields when the user requests details or a dedicated report requires them. "
    "Omit fields without applicable values. Separate inline-code tags with spaces. "
    "Label blocked_by as depends on and show its open prerequisite titles. "
    "Use report headings without counts and copy any supplied overflow_bullets at the end of the section. "
    "Offer help only with a feasible step toward doing a listed task, such as research or drafting. "
    "Skip the offer when you cannot name such a step. List management, including marking tasks "
    "done or rescheduling them, does not qualify as report follow-up help. "
    "In the same assistant message, use a Markdown horizontal rule (--- on its own line with "
    "a blank line on each side) before a brief report follow-up. Omit the rule if there is no follow-up. "
    "When next or review returns wip_limit_prompt, ask its question in the report aside. Call set_wip_limit only after the user chooses a number or unlimited. "
    "For weekly review closeouts, show the finish conditions in the report and ask about them in the aside. "
    "Call the metadata tools only if the user chooses to act. "
    "For a metadata correction, resolve the exact existing project or tag using the prior exchange "
    "and list_labels when needed. Apply a short correction to the preceding label or field when "
    "the match is unique, and preserve the other confirmed fields. "
    "Use the exact project intention terms finite and perpetual in questions, reports, and confirmations. "
    "A perpetual project has no intended finish condition. A finite project has an observable finish condition. "
    "Ongoing describes activity and does not establish a project’s intention. Clarify ambiguous intention. "
    "When automatic labeling is enabled, save a missing tag meaning with save_tag_meaning and inferred=true "
    "if observed usage already available supports a useful definition. For an add, wait for a successful task write. "
    "Skip guesses, redundant definitions, and prompts for tag meanings. "
    "Use inline code for project names in metadata replies. Keep closeout event tokens out of user-facing text."
))
SCRIPTS = Path(__file__).resolve().parent
WRITE = SCRIPTS / "write_task.py"
PROJECT_METADATA = SCRIPTS / "project_metadata.py"
HISTORY = SCRIPTS / "task_history.py"
ORDERED_CHARTS = os.environ.get("TASKSCOUT_SUMMARY_FIRST") == "1"
pending_charts: dict[str, Path] = {}
LabelNames = Annotated[
    list[str],
    Field(description=(
        "Use the exact name field of one fitting project and any fitting tags. "
        "Meanings are descriptions. Pass an empty list if none fit."
    )),
]

IterationRule = Annotated[
    str,
    Field(min_length=1, description=(
        "Native Taskwarrior iter value. Use ISO 8601 durations such as P1D, P2W, P1M or PT12H for unbounded intervals. "
        "For a bounded series, pass a native rule including an inclusive UNTIL timestamp "
        "(e.g. FREQ=DAILY;UNTIL=20301231T235959Z). "
        "Taskwarrior parses the expression. Resolve a date-only cutoff to 23:59:59 in the configured local time zone, then express it in UTC."
    )),
]


def run(helper: Path, *args: str, key: str, expected: type) -> dict:
    if helper.name not in ("task_reports.py", "lookup_aliases.py", HISTORY.name, PROJECT_METADATA.name) and os.environ.get("TASKSCOUT_SYNC") == "off":
        return {"status": "error", "message": "This helper requires configured sync. Use the skill’s local-only CLI workflow."}
    try:
        command = [sys.executable]
        if helper == HISTORY:
            uv = shutil.which("uv")
            if not uv:
                raise RuntimeError("The history chart requires uv on PATH.")
            command = [uv, "run", "--no-project", "--script"]
        result = subprocess.run(
            [*command, str(helper), *args],
            capture_output=True, text=True, timeout=180,
        )
        if result.returncode:
            detail = result.stderr.strip() or result.stdout.strip()
            return {"status": "error", "message": detail or "TaskScout command failed."}
        data = json.loads(result.stdout)
        if not isinstance(data, expected):
            raise ValueError("Unexpected TaskScout response.")
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        return {"status": "error", "message": str(error)}
    response = {"status": "ok", key: data}
    if key == "task":
        confirmation = data.pop("confirmation")
        response["reply_to_user"] = confirmation
        response["reply_to_user_bullet"] = f"- {confirmation}"
    if helper == WRITE and args[0] not in {"change-recurrence-type", "change-recurrence-interval"}:
        response["project_definition_prompt"] = None
        definitions = run(PROJECT_METADATA, "pending", key="definitions", expected=dict)
        if definitions["status"] == "ok":
            projects = definitions["definitions"]["projects"]
            if projects:
                response["project_definition_prompt"] = projects[0]
    return response


@mcp.tool()
def agenda(full_section: Literal["scheduled", "active"] | None = None) -> dict:
    """Summarize the agenda. For a general agenda request, call with no arguments.

    Set full_section only when the user explicitly asks for the complete
    scheduled or active section.

    - Use headings without counts, including Overdue. Put only the plain task description on each bullet.
    - For every truncated section, copy its final `... and N more` bullet
      from overflow_bullets instead of showing a total. A single extra task is shown directly.
      Up next is a shortlist. Give it no omission bullet.
    - After the Markdown divider, offer a concrete step toward doing one listed task if feasible.
      Choose from Due today when it has tasks. Give no alternatives or general offer.
    - Keep task UUIDs for follow-ups and out of the reply.

    Use overdue for the full overdue list, or full_section for all scheduled
    or started tasks.
    """
    args = ["--reports", full_section] if full_section else []
    response = run(SCRIPTS / "task_reports.py", "agenda", "--task-records", *args, key="agenda", expected=dict)
    if not full_section and response["status"] == "ok":
        report = response["agenda"]
        report["Overdue"] = report["Overdue"]["tasks"]
        response["overflow_bullets"] = {
            heading: f"- ... and {count} more" for heading, count in report["omitted"].items()
        }
    return response


@mcp.tool()
def deadlines(days_ahead: Annotated[int, Field(ge=0, le=365)] = 0) -> dict:
    """Use for what's due today (0 days) or coming due soon (7 days by default).

    Use an Overdue heading without a count. List every task in its rotating sample
    of up to three, even if the due list is empty. Copy the returned Overdue
    overflow bullet at the end of the section when present. For due today, if you
    can offer a concrete step toward doing a task from Due today, copy aside_prefix
    exactly between the report and the offer. The three hyphens must appear on a
    line by themselves with a blank line on each side. If no concrete offer is
    feasible, return the report alone. For the full overdue list, use overdue.
    """
    response = run(SCRIPTS / "task_reports.py", "deadlines", "--days", str(days_ahead),
                   key="reports", expected=dict)
    if response["status"] == "ok":
        sample = response["reports"]["Overdue"]
        omitted = sample["count"] - len(sample["tasks"])
        if omitted > 0:
            response["overflow_bullets"] = {"Overdue": f"- ... and {omitted} more"}
        if days_ahead == 0 and response["reports"]["Due today"]:
            response["aside_prefix"] = "\n\n---\n\n"
    return response


@mcp.tool()
def overdue(include_due_today: bool = False) -> dict:
    """List all overdue tasks, oldest deadline first. For due today and overdue, set include_due_today to true. A deadline that passed earlier today appears under Overdue."""
    reports = ["overdue", "due"] if include_due_today else ["overdue"]
    return run(SCRIPTS / "task_reports.py", "agenda", "--reports", *reports,
               key="reports", expected=dict)


@mcp.tool(name="next")
def next_tasks(limit: PositiveInt = 5, wip_limit: PositiveInt | Literal["unlimited"] | None = None) -> dict:
    """Return available next actions and overdue count. If a work-in-progress limit is set and reached, lead with the finish or unblock suggestion. If wip_limit_prompt is present, ask its question after the report divider. Use set_wip_limit after the user chooses three, another positive number, or unlimited. Pass a one-off limit only if the user supplied one."""
    capacity = ["--wip-limit", str(wip_limit)] if wip_limit is not None else []
    result = run(SCRIPTS / "task_reports.py", "next", "--summary", "--limit", str(limit), *capacity,
                 key="report", expected=dict)
    if result["status"] == "ok":
        report = result.pop("report")
        return {**result, **report}
    return result


@mcp.tool()
def set_wip_limit(limit: PositiveInt | Literal["unlimited"]) -> dict:
    """Save the user's explicit work-in-progress choice across chats. Pass a positive integer for an advisory limit, or unlimited for no limit. Call only after the user chooses or confirms a value. Render the returned reply_to_user."""
    result = run(SCRIPTS / "task_reports.py", "set-wip-limit", "--wip-limit", str(limit),
                 key="preference", expected=dict)
    if result["status"] == "ok":
        result["reply_to_user"] = result["preference"].pop("reply_to_user")
    return result


@mcp.tool(name="in_progress")
def finish_tasks(wip_limit: PositiveInt | Literal["unlimited"] | None = None) -> dict:
    """For “What should I finish?”, show started tasks, how long they've been in progress, blockers, and one suggested task to finish or unblock. Pass a limit only if the user supplied one."""
    capacity = ["--wip-limit", str(wip_limit)] if wip_limit is not None else []
    return run(SCRIPTS / "task_reports.py", "finish", *capacity, key="work_in_progress", expected=dict)


@mcp.tool(name="review")
def weekly_review(waiting_for_tag: str | None = None, someday_tag: str | None = None) -> dict:
    """Review every overdue deadline, upcoming deadlines, deferred tasks, and projects with no available action. Pass existing Waiting For and Someday/Maybe tags when known. Show any pending finite-project closeouts with their finish conditions. If wip_limit_prompt is present, ask its question after the divider; save only an explicit choice using set_wip_limit."""
    args = []
    if waiting_for_tag:
        args.extend(["--waiting-for-tag", waiting_for_tag])
    if someday_tag:
        args.extend(["--someday-tag", someday_tag])
    result = run(SCRIPTS / "task_reports.py", "weekly", *args, key="review", expected=dict)
    if result["status"] == "ok" and "wip_limit_prompt" in result["review"]:
        result["wip_limit_prompt"] = result["review"].pop("wip_limit_prompt")
    return result


@mcp.tool(structured_output=False)
def history(
    start_date: str = "",
    end_date: str = "",
    group: Literal["daily", "weekly"] = "daily",
    project: str = "",
    tags: tuple[str, ...] = (),
) -> list[TextContent | Image]:
    """Use for task history, burndown, and progress questions such as “How am I
    doing on my home tasks?” Return one sentence with the reporting period, counts, and filters, and a PNG chart
    with the convergence estimate. Both start_date and end_date are
    inclusive YYYY-MM-DD dates. By default show 14 days or 8 weeks through today.
    Copy the activity-summary sentence verbatim. If the result supplies a
    chart ID, emit the visible sentence before calling show_chart
    with that ID. End the turn after the chart without repeating the sentence.
    Otherwise, use the attached image. Add a local link labeled Task burndown
    only if the client is known to lack inline tool image display.
    """
    args = [f"--group={group}"]
    args.extend(f"--{key}={value}" for key, value in
                (("start-date", start_date), ("end-date", end_date), ("project", project)) if value)
    args.extend(f"--tag={tag}" for tag in tags)
    result = run(HISTORY, *args, key="report", expected=dict)
    if result["status"] == "error":
        raise ToolError(result["message"])
    report = result["report"]
    if ORDERED_CHARTS:
        chart_id = uuid4().hex
        pending_charts[chart_id] = Path(report["chart_path"])
        if len(pending_charts) > 64:
            del pending_charts[next(iter(pending_charts))]
        return [TextContent(type="text", text=f'{report["summary"]}\n\nChart ID: {chart_id}\nChart path: {report["chart_path"]}')]
    return [
        TextContent(type="text", text=f'{report["summary"]}\n\nChart: {report["chart_path"]}'),
        Image(path=report["chart_path"], format="png"),
    ]


if ORDERED_CHARTS:
    @mcp.tool(name="show_chart", structured_output=False)
    def show_history_chart(chart_id: str) -> list[TextContent | Image]:
        """Display the PNG for a history tool result. Call after publishing the
        activity-summary sentence verbatim. After success, end the turn.
        """
        path = pending_charts.get(chart_id)
        if path is None or not path.is_file():
            raise ToolError("The chart is unavailable. Run the history tool again.")
        return [
            TextContent(
                type="text",
                text=(
                    "The chart has been attached for the user. Any image-input notice applies "
                    "only to the model. The user already has the summary and chart. If the "
                    "client requires a final response, emit only TASKSCOUT_CHART_COMPLETE."
                ),
            ),
            Image(path=path, format="png"),
        ]


@mcp.tool()
def confirm_project_closeout(name: str, event: str) -> dict:
    """Record the user's confirmation that a reported finite project reached its finish condition."""
    return run(PROJECT_METADATA, "closeout", "--", name, event, key="closeout", expected=dict)


@mcp.tool()
def snooze_project_closeout(name: str, event: str, days: PositiveInt | None = None,
                            until_date: str | None = None) -> dict:
    """On user request, snooze this closeout for seven days, a number of days, or until YYYY-MM-DD."""
    args = []
    if days is not None:
        args.append(f"--days={days}")
    if until_date is not None:
        args.append(f"--until-date={until_date}")
    return run(PROJECT_METADATA, "snooze-closeout", *args, "--", name, event,
               key="closeout", expected=dict)


@mcp.tool()
def pending_project_metadata(review: bool = False) -> dict:
    """After sync, find one project to define, or up to three for an explicit definition review."""
    args = ["--review"] if review else []
    return run(PROJECT_METADATA, "pending", *args, key="definitions", expected=dict)


@mcp.tool()
def save_project_metadata(name: str, meaning: str | None = None,
                          intention: Literal["finite", "perpetual"] | None = None,
                          finish_condition: str | None = None) -> dict:
    """Save metadata for an exact existing Taskwarrior project.

    Use finite or perpetual as the intention label in replies. Clarify whether
    a project described as ongoing has an intended finish condition.

    For corrections, pass only the changed fields. If the user corrects the project
    name from the previous turn, pass the verified existing name and carry forward
    the user's previous metadata change. Ask only if the target or change is still
    ambiguous after checking. Use local ISO dates for relative finish dates.

    On success, render reply_to_user as Markdown. It includes the saved metadata.
    """
    args = [f"--finish-condition={finish_condition}"] if finish_condition is not None else []
    if intention is not None:
        args.append(f"--intention={intention}")
    fields = [] if meaning is None else [meaning]
    response = run(PROJECT_METADATA, "save", *args, "--", name, *fields,
                   key="definition", expected=dict)
    if response["status"] == "ok":
        response["reply_to_user"] = response["definition"].pop("reply_to_user")
    return response


@mcp.tool()
def snooze_project_metadata(name: str, days: PositiveInt = 7) -> dict:
    """Defer a definition prompt for the user-requested interval."""
    return run(PROJECT_METADATA, "snooze", f"--days={days}", "--", name,
               key="definition", expected=dict)


@mcp.tool()
def list_labels(kind: Literal["both", "projects", "tags"] = "both", filter: str = "+PENDING") -> dict:
    """List projects or tags on tasks matching a Taskwarrior filter.

    Default to +PENDING. For an explicitly scoped request, use tags or field:value
    filters, for example +COMPLETED end.after:sow. Copy reply_to_user as Markdown.
    Use this regardless of automatic labeling. Pass projects or tags when requested.
    """
    response = run(SCRIPTS / "task_reports.py", "labels", "--kind", kind, f"--filter={filter}",
                   key="inventory", expected=dict)
    if response["status"] == "ok":
        response["reply_to_user"] = response["inventory"].pop("reply_to_user")
    return response


@mcp.tool()
def save_tag_meaning(name: str, meaning: str, inferred: bool) -> dict:
    """Save a plain-language meaning for an exact tag used on a Taskwarrior task.

    Use inferred=true when automatic labeling is enabled and actual tag usage
    supports a meaning that helps choose the tag in future. Skip ambiguous tags
    and meanings that only restate the tag name. Inference fills empty meanings.
    Use inferred=false only when the user explicitly supplies or corrects a meaning.
    """
    args = ["--inferred"] if inferred else []
    response = run(PROJECT_METADATA, "save-tag", *args, "--", name, meaning,
                   key="tag", expected=dict)
    if response["status"] == "ok" and response["tag"]["saved"]:
        response["reply_to_user"] = f"Saved the meaning for `+{name}` — {response['tag']['meaning']}"
    return response


@mcp.tool(name="labels")
def label_choices() -> dict:
    """Read consent and existing label meanings before choosing labels for a new task."""
    try:
        glossary = read_glossary(glossary_path())
    except (OSError, ValueError):
        return {"status": "error", "message": "Could not read the private label glossary."}

    enabled = glossary.get("auto_labeling") is True
    choices = {"status": "ok", "enabled": enabled}
    if enabled:
        for group in ("projects", "tags"):
            entries = glossary.get(group)
            choices[group] = [
                {"name": label, "meaning": entry.get("meaning", "")}
                for label, entry in entries.items()
                if isinstance(entry, dict) and entry.get("observed") is True
            ] if isinstance(entries, dict) else []
    return choices


def pending_label_selection(labels, no_auto_labels):
    if labels is not None or no_auto_labels:
        return None
    choices = label_choices()
    if not choices.get("enabled"):
        return None
    return {
        **choices,
        "status": "needs_labels",
        "message": (
            "No task was written. Call the same add tool again with the same task "
            "details. In labels, copy the exact name field of one fitting project "
            "and any fitting tags. Pass labels: [] if none fit."
        ),
    }


@mcp.tool(name="add")
def add_undated(
    title: Annotated[str, Field(description=(
        "Concise action. When linking to another task, omit a purpose phrase that only "
        "names that task. For 'buy stamps for the card', pass 'Buy stamps'."
    ))],
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
) -> dict:
    """Add, sync, and verify one new undated task or reminder.

    When a new action is needed for a known existing task, follow this add with
    link_dependency using the newly added task's UUID as prerequisite_uuid.
    A report of completed work never creates a task. When this tool returns
    needs_labels, choose fitting names and call it again with labels, using []
    if none fit. Set no_auto_labels when the user asks to leave the task unlabeled.
    """
    if selection := pending_label_selection(labels, no_auto_labels):
        return selection
    args = ["--no-auto-labels"] if no_auto_labels else []
    for label in labels or []:
        args.extend(["--labels", label])
    return run(WRITE, "add", *args, "--", title, key="task", expected=dict)


@mcp.tool()
def ensure_rolling_reminder(
    title: str,
    iter: IterationRule,
    first_due_date: str = "today",
    first_due_time: str = "",
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
) -> dict:
    """Ensure a reminder with a maximum gap measured from completion.

    Use for "at least every other day" (iter="P2D") and similar rolling
    habits. Use the established task title when known. An existing matching
    cadence keeps its current deadline. A conflict stops before any write.
    The first deadline defaults to local end of day today for a new series.
    When needs_labels is returned, retry with fitting labels or [].
    """
    return ensure_recurring_reminder(
        title, iter, "chained", first_due_date, first_due_time, no_auto_labels, labels,
    )


@mcp.tool()
def ensure_recurring_reminder(
    title: str,
    iter: IterationRule,
    recurrence_type: Literal["chained", "fixed", "fixed+"],
    first_due_date: str = "today",
    first_due_time: str = "",
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
) -> dict:
    """Check for an active recurring reminder, then create and verify it if missing.

    Honor an explicitly requested type. "At least every three days" and
    "three days after I finish" mean chained. "Every three days" means fixed.
    "Every three days, skip missed dates" means fixed+. Use these defaults
    without asking about the type. All three use native iter. For corrections
    to an existing series, call change_recurrence_type or change_recurrence_interval.
    An existing matching series keeps its deadline. A conflict stops before
    writing. The first deadline for a new series defaults to local end of day
    today (23:59:59). Leave first_due_time unset for date-only or end-of-day
    deadlines. Use it only for an explicit clock time. For a bounded series,
    state the requested end date after the verified confirmation. If needs_labels is
    returned, retry with fitting labels or [].
    """
    if selection := pending_label_selection(labels, no_auto_labels):
        return selection
    zone = os.environ.get("TASKSCOUT_TIMEZONE")
    if not zone:
        return {"status": "error", "message": "TASKSCOUT_TIMEZONE is required for the first deadline."}
    args = [
        f"--iter={iter}", "--repeat-type", recurrence_type,
        "--due", first_due_date, "--timezone", zone,
    ]
    if first_due_time:
        args.extend(["--due-time", first_due_time])
    if no_auto_labels:
        args.append("--no-auto-labels")
    for label in labels or []:
        args.extend(["--labels", label])
    response = run(WRITE, "add", *args, "--", title, key="task", expected=dict)
    if response["status"] == "ok":
        cadence = {
            "chained": "from completion",
            "fixed": "on the original schedule",
            "fixed+": "on the original schedule, skipping past slots",
        }
        rule = response["task"].get("iter") or response["task"]["recur"]
        suffix = f" Repeats {cadence[recurrence_type]} (`{rule}`)."
        response["reply_to_user"] += suffix
        response["reply_to_user_bullet"] += suffix
        if not response["task"]["created"]:
            response["project_definition_prompt"] = None
    return response


@mcp.tool()
def change_recurrence_type(
    uuid: UUID, expected_title: str, recurrence_type: Literal["chained", "fixed", "fixed+"],
) -> dict:
    """Correct the type of an existing recurring series.

    Use the current occurrence's verified UUID and exact stored title. Reuse
    them from the last result when available, or call find_open first. A wording
    correction such as "I meant fixed" is sufficient authorization. Preserve
    the interval and current deadline. Classic-to-iterative conversion can
    return a new UUID. Use the returned UUID for follow-ups. If several series
    could match, ask which one. On error, report it without retrying as a new add.
    """
    return run(WRITE, "change-recurrence-type", f"--expect-title={expected_title}",
               str(uuid), recurrence_type, key="task", expected=dict)


@mcp.tool()
def change_recurrence_interval(uuid: UUID, expected_title: str, iter: IterationRule) -> dict:
    """Change an existing series's native iteration expression, including setting,
    extending or removing its end date. Reuse the verified current UUID and exact
    title, preserving its recurrence type and current deadline. The new expression
    replaces the old one in full, so retain the interval and end condition unless
    the user asks to change them. Use ISO 8601 durations or a simple FREQ rule
    with optional INTERVAL and UNTIL or COUNT. A classic-to-iterative conversion
    can return a new UUID. Use it for follow-ups.
    """
    return run(WRITE, "change-recurrence-interval", f"--expect-title={expected_title}",
               f"--iter={iter}", str(uuid), key="task", expected=dict)


@mcp.tool()
def add_with_details(
    title: str,
    deadline_date: Annotated[
        str,
        Field(description=(
            'Date the task is due. Pass a named weekday such as Monday verbatim. Omit for a reminder-only request. Only set if the user '
            'says the task is due or must be completed by this date.'
        )),
    ] = "",
    deadline_time: Annotated[
        str,
        Field(description=(
            'Time the task is due. Omit for a reminder-only request.'
        )),
    ] = "",
    reminder_date: Annotated[
        str,
        Field(description=(
            'Date of the reminder. Pass a named weekday such as Monday verbatim. For “Remind me on DATE at TIME”, put DATE here and omit '
            'all deadline fields. In “Remind me to do X by tonight”, tonight is a deadline for X, so omit the reminder fields.'
        )),
    ] = "",
    reminder_time: Annotated[
        str,
        Field(description=(
            'Time of the reminder. For “Remind me on DATE at TIME”, put TIME here in '
            '24-hour format.'
        )),
    ] = "",
    prerequisite_uuid: UUID | None = None,
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
    scheduled_date: Annotated[str, Field(description="Date the work is planned.")] = "",
    scheduled_time: Annotated[str, Field(description="Planned local start time in 24-hour format.")] = "",
) -> dict:
    """Add, sync, and verify a task with a deadline, reminder, planned start, or prerequisite.

    Use only for a new task. When this tool returns needs_labels, choose fitting
    names and call it again with labels, using [] if none fit. Set no_auto_labels
    when the user asks to leave the task unlabeled.
    “Remind me to do X by the end of the day” means deadline_date=today only.
    Set reminder fields only for a separately requested notification time.
    Keep timing out of the title. Pass the intended date
    (today, tomorrow, a weekday name, eoy, or YYYY-MM-DD) with any requested local time in zero-padded 24-hour HH:MM or HH:MM:SS.
    Pass a named weekday directly so TaskScout resolves it in the configured time zone.
    Ask if the intended day or AM/PM is unclear. “Remind me” alone supplies no date.
    On success, return reply_to_user verbatim before any separate project definition question.
    On error, report that the timed write failed
    and stop. A prerequisite UUID must come from a verified result.
    """
    if any(clock and not day for day, clock in (
        (deadline_date, deadline_time), (reminder_date, reminder_time), (scheduled_date, scheduled_time),
    )):
        return {"status": "error", "message": "A clock time needs a corresponding date."}
    args = ["add"]
    if no_auto_labels:
        args.append("--no-auto-labels")
    if deadline_date or reminder_date or scheduled_date:
        zone = os.environ.get("TASKSCOUT_TIMEZONE")
        if not zone:
            return {
                "status": "error",
                "message": "TaskScout could not save the timing because its local server time zone is not configured.",
            }
        args.extend(["--timezone", zone])
    if selection := pending_label_selection(labels, no_auto_labels):
        return selection
    for flag, value in (
        ("--due", deadline_date), ("--due-time", deadline_time),
        ("--wait", reminder_date), ("--wait-time", reminder_time),
        ("--scheduled", scheduled_date), ("--scheduled-time", scheduled_time),
    ):
        if value:
            args.extend([flag, value])
    if prerequisite_uuid:
        args.extend(["--depends", str(prerequisite_uuid)])
    for label in labels or []:
        args.extend(["--labels", label])
    return run(WRITE, *args, "--", title, key="task", expected=dict)


@mcp.tool()
def find_open(title: str) -> dict:
    """Look up an existing task before completing, renaming, or linking it. Sync and find open tasks, including active recurring occurrences. Search by the action phrase when known. Before writing, verify that the description and any relevant dates fit what the user did. A single topic match is insufficient when its action is unclear. A missing match never triggers an add."""
    result = run(SCRIPTS / "find_open_tasks.py", "--", title, key="tasks", expected=list)
    if len(result.get("tasks", ())) > 1:
        return {
            "status": "ambiguous",
            "candidates": [task["description"] for task in result["tasks"]],
            "matches": result["tasks"],
            "message": "Use the action and any supplied date to narrow the lookup. Ask if the intended record remains unclear.",
        }
    return result


@mcp.tool(name="rename")
def rename_task(uuid: UUID, title: str) -> dict:
    """Rename an open task by its verified UUID, then sync and verify the new title."""
    return run(WRITE, "modify", str(uuid), f"--title={title}", key="task", expected=dict)


@mcp.tool()
def link_dependency(uuid: UUID, prerequisite_uuid: UUID) -> dict:
    """Make the existing task wait for a verified prerequisite. Preserve existing links.

    Use when the user asks for a dependency or the prerequisite is clear from
    the conversation, such as buying stamps for the card they plan to mail.
    Wait for the add or lookup results before calling this tool. Pass the task being
    blocked as uuid and the task it depends on as prerequisite_uuid. Both UUIDs must
    come from tool results. Copy reply_to_user for a single write. When this is one
    of multiple writes, copy reply_to_user_bullet into the list of confirmations.
    """
    return run(WRITE, "link-dependency", str(uuid), str(prerequisite_uuid), key="task", expected=dict)


@mcp.tool(name="complete")
def complete_task(uuid: UUID) -> dict:
    """Complete the verified open record only after matching its action and any relevant date to the user’s request. Sync and return newly unblocked tasks."""
    return run(WRITE, "done", str(uuid), key="task", expected=dict)


@mcp.tool()
def find_closed(title: str, status: Literal["completed", "deleted"]) -> dict:
    """Look up a previously completed or deleted task only when the user asks to undo that change. Use find_open for a task the user has just reported finishing. Verify the description, status, and date when selecting a UUID. Ask if multiple plausible matches remain."""
    return run(SCRIPTS / "find_open_tasks.py", "--status", status, "--", title, key="tasks", expected=list)


@mcp.tool(name="reopen")
def reopen_task(
    uuid: UUID, expected_title: str, from_status: Literal["completed", "deleted"] = "completed",
) -> dict:
    """Undo completion or deletion of an ordinary task by verified UUID and exact stored title. Set from_status to deleted to undo deletion. Inspect the series before reversing a recurring task."""
    return run(WRITE, "reopen", str(uuid), f"--expect-title={expected_title}",
               "--from-status", from_status, key="task", expected=dict)


@mcp.tool(name="save_alias")
def remember_lookup_alias(canonical: str, alias: str) -> dict:
    """Save equivalent action phrases in the private glossary only after the user explicitly approves the alias."""
    return run(SCRIPTS / "lookup_aliases.py", "--", canonical, alias, key="alias", expected=dict)


if __name__ == "__main__":
    mcp.run()
