"""Expose TaskScout reports and verified writes to OpenCode."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.fastmcp.utilities.types import Image
from mcp.types import TextContent
from pydantic import Field, PositiveInt

from lookup_aliases import glossary_path, read_glossary
from task_dates import display_iteration_rule, display_task_dates

mcp = FastMCP("taskscout", instructions=(
    "Display local dates and times as YYYY-MM-DD or YYYY-MM-DDTHH:MM[:SS]; omit zero seconds and Z. Omit the time portion only for dated midnight; display time-only midnight as 00:00. Native Taskwarrior rules retain required syntax. "
    "For recurring reminders, call ensure_recurring_reminder first. Pass ISO 8601 durations for ordinary intervals and a native bounded rule for an end date. "
    "Scheduled daily agenda reports use the client's automation scheduler, with the user's chosen local time. Offer a completion notification even if the user did not request one, and enable the notification method they choose. Follow the installed references/scheduled-agenda.md workflow. Reserve Taskwarrior recurring reminders for task occurrences. "
    "To set, change, or clear timing on an existing ordinary task (including wait/defer dates via reminder_date, or 'clear' to remove a date), use update_timing with its verified UUID and title. Use update_project to assign, change, or clear the project on an existing open task (to drop an unwanted project, list its open tasks with query and clear each), update_priority to set, change, or clear priority (H, M, L, or 'clear'), update_tags to add, remove, or clear tags, and annotate or denotate to add or remove task notes. When a user includes extra details that do not fit cleanly in a concise title (such as a URL, reference ID, or context note), store them in note on add/add_with_details or annotate on an existing task; display annotations only when specifically inspecting a task. Handle all requested task actions before replying. Use find_open then complete with "
    "the returned UUID when the user reports finishing an existing task (pass completed_date as YYYY-MM-DD or yesterday when they report completing it on a past date). For starting, stopping, or explicitly deleting an existing task, use find_open and then start, stop, or delete with its verified UUID and exact stored title. Do not treat starting or deletion as completion. Use find_closed for undo only. "
    "For questions about one specific task (such as when it is due, its status, tags, recurrence, dependencies/unlocks, annotations, or timeline), call inspect instead of a full report like deadlines or agenda. For filtered or topic task lists (by project, tag, waiting, blocked, priority, missing project, or case-insensitive keyword search), call query. For recent task activity or checking whether or when a task was completed or changed recently (e.g. 'Did I play chess today?'), call recent with days and optional search instead of guessing from history aggregates. For per-project open counts, health flags (no next action, blocked, overdue, stale, missing metadata), next actions, and single-project metadata or origin dates (meaning, intention, earliest task, first observed, completed count), call projects. For dependency chains, biggest blockers, cycles, or dangling links, call dependencies. For missing-field, stale-task, or duplicate hygiene checks, call hygiene. "
    "Every agent must copy reply_to_user verbatim after a standalone report or successful write. Successful confirmations imply synchronization and verification; mention either only when an error prevents it. Never recalculate or reinterpret its verified local weekday and date. After a successful agenda with listed tasks, append the single standing offer described below. "
    "For multiple successful writes, copy each reply_to_user_bullet in action order on consecutive lines. "
    "Put any requested draft after the confirmations. End after the confirmations, requested content and any returned project question. "
    "When a new action is needed for a known existing task, create the new action first, then "
    "link the existing task to it using link_dependency. For stamps for a card that is already "
    "on the agenda, Buy stamps is the new action and Mail thank-you card depends on it. Link dependencies only when one task is clearly required to do the other; a shared topic alone is insufficient. Use unlink_dependency to remove a prerequisite. "
    "After the verified task confirmation, present any project_definition_prompt as one short "
    "question in a separate paragraph without an Optional prefix. Ask only about the missing scope and/or completion criteria, "
    "grounding scope in the example tasks. If an endpoint is unclear, ask what would count as completion, if anything. "
    "Use only plain, unitalicized task descriptions in ordinary lists, including agenda and next. Italicize task titles in prose and dependency references. "
    "Reports are read-only. Never act without the user’s request. "
    "Copy the entire report, including its first closing question when supplied. Separate any appended report aside with a Markdown horizontal rule (--- with blank lines on both sides). Never include two asides in one response; stop after the first offer or follow-up question. Request details only for custom reports. Keep task UUIDs and closeout events in context. "
    "Omit fields without applicable values. Separate inline-code tags with spaces. "
    "Label blocked_by as depends on and show its open prerequisite titles. "
    "Use report headings without counts and copy any supplied overflow_bullets at the end of the section. "
    "End the response after the rendered report or verified confirmations. For a successful agenda report with listed tasks, append exactly one short, specific offer of substantive help with doing one listed task (e.g., drafting, researching, or outlining steps — never merely marking it done or changing its status), without alternatives, as a natural closing question after the Markdown horizontal rule. Omit it for an empty agenda. Other reports and writes omit unsolicited offers and closing questions. "
    "Call set_wip_limit only after the user chooses a number or unlimited. "
    "Call the metadata tools only if the user chooses to act. "
    "For a metadata correction, resolve the exact existing project or tag using the prior exchange "
    "and list_labels when needed. Apply a short correction to the preceding label or field when "
    "the match is unique, and preserve the other confirmed fields. "
    "Use the exact project intention terms finite and perpetual in classifications, reports, and confirmations. "
    "A perpetual project has no intended finish condition. A finite project has an observable finish condition. "
    "Ongoing describes activity and does not establish a project’s intention. Derive the intention from the user’s answer about completion criteria. "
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

NoteText = Annotated[
    str,
    Field(description="Optional annotation (URL, reference ID, phone number, or extra detail that does not fit cleanly in the concise title)."),
]

SearchText = Annotated[
    str,
    Field(description="Case-insensitive keywords matched across description, project, tags, and annotations."),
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
        zone = os.environ.get("TASKSCOUT_TIMEZONE")
        data = display_task_dates(data, ZoneInfo(zone) if zone else None)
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
        written_task = response.get("task") or {}
        written_project = written_task.get("project")
        if written_project and written_task.get("created") is not False:
            definitions = run(PROJECT_METADATA, "pending", "--project", written_project,
                              key="definitions", expected=dict)
            if definitions["status"] == "ok":
                projects = definitions["definitions"]["projects"]
                if projects:
                    response["project_definition_prompt"] = projects[0]
    return response


def rendered_report(mode, *args, include_details=False):
    details = ["--task-records"] if include_details else []
    response = run(SCRIPTS / "task_reports.py", mode, "--render-report", *args, *details,
                   key="report", expected=dict)
    if response["status"] == "ok":
        response.update(response.pop("report"))
    elif response["message"].startswith("Taskwarrior sync failed"):
        response["reply_to_user"] = "Taskwarrior sync failed. I couldn't generate the report."
    else:
        response["reply_to_user"] = "TaskScout couldn't generate the report."
    return response


@mcp.tool()
def agenda(full_section: Literal["scheduled", "active"] | bool | None = None, include_details: bool = False) -> dict:
    """General agenda; call once without arguments and copy reply_to_user. When successful and tasks are listed, end with exactly one concrete offer of substantive help with doing one listed task (e.g., drafting, researching, or outlining steps — never merely marking it done or changing its status), without alternatives, phrased as a short question after a Markdown horizontal rule (--- with blank lines on both sides). Only the explicit section names scheduled or active select full sections. A boolean uses the ordinary agenda. Set include_details for custom task metadata. Use overdue for all overdue tasks."""
    args = ["--reports", full_section] if isinstance(full_section, str) else []
    return rendered_report("agenda", *args, include_details=include_details)


@mcp.tool()
def deadlines(days_ahead: Annotated[int, Field(ge=0, le=365)] = 0, include_details: bool = False) -> dict:
    """For due today (0) or coming due soon (7), including a rotating overdue sample. Copy reply_to_user and stop. For a full overdue list use overdue. Set include_details for custom task metadata."""
    return rendered_report("deadlines", "--days", str(days_ahead), include_details=include_details)


@mcp.tool()
def overdue(include_due_today: bool = False, include_details: bool = False) -> dict:
    """List all overdue tasks, oldest deadline first. For “due today or overdue” or both groups, set include_due_today=true. Copy reply_to_user. Set include_details for custom task metadata."""
    reports = ["overdue", "due"] if include_due_today else ["overdue"]
    return rendered_report("agenda", "--reports", *reports, include_details=include_details)


@mcp.tool(name="next")
def next_tasks(limit: PositiveInt = 5, wip_limit: PositiveInt | Literal["unlimited"] | None = None,
               include_details: bool = False) -> dict:
    """Available next actions with overdue count and any WIP recommendation or question. Copy reply_to_user. Pass a one-off WIP limit only if requested. Set include_details for custom task metadata."""
    capacity = ["--wip-limit", str(wip_limit)] if wip_limit is not None else []
    return rendered_report("next", "--limit", str(limit), *capacity, include_details=include_details)


@mcp.tool()
def set_wip_limit(limit: PositiveInt | Literal["unlimited"]) -> dict:
    """Save the user's explicit work-in-progress choice across chats. Pass a positive integer for an advisory limit, or unlimited for no limit. Call only after the user chooses or confirms a value. Render the returned reply_to_user."""
    result = run(SCRIPTS / "task_reports.py", "set-wip-limit", "--wip-limit", str(limit),
                 key="preference", expected=dict)
    if result["status"] == "ok":
        result["reply_to_user"] = result["preference"].pop("reply_to_user")
    return result


@mcp.tool(name="in_progress")
def finish_tasks(wip_limit: PositiveInt | Literal["unlimited"] | None = None,
                 include_details: bool = False) -> dict:
    """For “What should I finish?”, show started tasks, age, blockers and the supplied recommendation. Copy reply_to_user. Pass a one-off limit only if requested. Set include_details for custom task metadata."""
    capacity = ["--wip-limit", str(wip_limit)] if wip_limit is not None else []
    return rendered_report("finish", *capacity, include_details=include_details)


@mcp.tool(name="review")
def weekly_review(waiting_for_tag: str | None = None, someday_tag: str | None = None,
                  include_details: bool = False) -> dict:
    """Weekly review, including deadlines, deferred work, next-action gaps and finite-project closeouts. Copy reply_to_user including any questions. Pass existing Waiting For and Someday/Maybe tags when known. Set include_details for custom task metadata."""
    args = []
    if waiting_for_tag:
        args.extend(["--waiting-for-tag", waiting_for_tag])
    if someday_tag:
        args.extend(["--someday-tag", someday_tag])
    return rendered_report("weekly", *args, include_details=include_details)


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

    For a brand-new project, add or move a task with project=<name> first.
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
def query(
    filter: str = "( +PENDING or +WAITING )",
    limit: PositiveInt = 20,
    include_details: bool = False,
    search: SearchText = "",
) -> dict:
    """List tasks matching a Taskwarrior filter (such as project:home, +fun, +WAITING, +BLOCKED, project:, priority:H, or status:completed) and/or case-insensitive search keywords. Defaults to open tasks ( +PENDING or +WAITING ) sorted by urgency unless filter specifies a status. Copy reply_to_user. Set include_details for extra task metadata."""
    args = [f"--filter={filter}", "--limit", str(limit)]
    if phrase := search.strip():
        args.append(f"--search={phrase}")
    return rendered_report("query", *args, include_details=include_details)


@mcp.tool()
def recent(
    days: Annotated[int, Field(ge=1, le=365)] = 7,
    project: str = "",
    tags: tuple[str, ...] = (),
    limit: PositiveInt = 20,
    include_details: bool = False,
    search: SearchText = "",
) -> dict:
    """List tasks recently completed, started, added, updated, or deleted in the last N local days (default 7, use 1 for today) with optional project, tags, or keyword search, without generating a chart. Use this (not history aggregates or find_open) to check whether or when a task was done recently (e.g. 'Did I play chess today?'). Copy reply_to_user. Set include_details for extra task metadata."""
    args = ["--days", str(days), "--limit", str(limit)]
    if project:
        args.extend(["--project", project])
    for tag in tags:
        args.extend(["--tag", tag])
    if phrase := search.strip():
        args.append(f"--search={phrase}")
    return rendered_report("recent", *args, include_details=include_details)


@mcp.tool()
def projects(
    project: str = "",
    limit: PositiveInt = 20,
    stale_days: Annotated[int, Field(ge=1, le=365)] = 30,
    flagged_only: bool = False,
    include_details: bool = False,
) -> dict:
    """Summarize open projects by workload and health flags (no ready action, blocked, overdue, stale, missing metadata) plus each project's top next action. Pass project for one project (also shows saved meaning/intention, earliest task entry, first-observed date, and completed count, even if no tasks remain open), or flagged_only to focus on projects needing attention. Copy reply_to_user. Set include_details for extra task metadata."""
    args = ["--limit", str(limit)]
    if project:
        args.extend(["--project", project])
    if stale_days != 30:
        args.extend(["--stale-days", str(stale_days)])
    if flagged_only:
        args.append("--flagged-only")
    return rendered_report("projects", *args, include_details=include_details)


@mcp.tool(name="inspect")
def inspect_task(
    uuid: UUID | None = None,
    title: str = "",
    include_closed: bool = False,
    include_details: bool = False,
) -> dict:
    """Inspect one task's status, project, tags, priority, urgency, timing, recurrence, open prerequisites (depends on), dependents it unlocks, timeline, and annotations. Pass uuid when known, or title. Set include_closed to search completed or deleted tasks when no open task matches. Copy reply_to_user. Set include_details for extra task metadata."""
    phrase = title.strip()
    if uuid is None and not phrase:
        return {"status": "error", "message": "Provide a task uuid or title."}
    args = ["--uuid", str(uuid)] if uuid is not None else ["--title", phrase]
    if include_closed:
        args.append("--include-closed")
    return rendered_report("inspect", *args, include_details=include_details)


@mcp.tool()
def dependencies(
    uuid: UUID | None = None,
    title: str = "",
    project: str = "",
    limit: PositiveInt = 10,
    include_details: bool = False,
) -> dict:
    """Analyze open dependency chains: biggest blockers, shortest prerequisite paths, cycles, and dangling links. Pass uuid or title for one task's chain, or project to scope overview. Copy reply_to_user. Set include_details for extra task metadata."""
    args = ["--limit", str(limit)]
    if uuid is not None:
        args.extend(["--uuid", str(uuid)])
    elif phrase := title.strip():
        args.extend(["--title", phrase])
    elif proj := project.strip():
        args.extend(["--project", proj])
    return rendered_report("dependencies", *args, include_details=include_details)


@mcp.tool()
def hygiene(
    project: str = "",
    due_days: Annotated[int, Field(ge=0, le=90)] = 7,
    stale_days: Annotated[int, Field(ge=1, le=365)] = 30,
    limit: PositiveInt = 10,
    include_details: bool = False,
) -> dict:
    """Audit open tasks for hygiene issues without modifying anything: due soon without scheduled work, scheduled without a deadline, missing project (with read-only project suggestions), stale untouched tasks, and exact duplicate titles. Pass project to scope. Copy reply_to_user. Set include_details for extra task metadata."""
    args = ["--days", str(due_days), "--stale-days", str(stale_days), "--limit", str(limit)]
    if proj := project.strip():
        args.extend(["--project", proj])
    return rendered_report("hygiene", *args, include_details=include_details)


@mcp.tool()
def list_labels(kind: Literal["both", "projects", "tags"] = "both", filter: str = "+PENDING") -> dict:
    """List project or tag names (not tasks—use query to list tasks for a topic) matching a Taskwarrior filter.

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


def pending_label_selection(labels, no_auto_labels, project=""):
    if no_auto_labels:
        return None
    choices = label_choices()
    if not choices.get("enabled"):
        return None
    projects = {entry["name"] for entry in choices.get("projects", [])}
    if project:
        if labels is None or not (set(labels) & projects) - {project}:
            return None
    elif labels is not None and len(set(labels) & projects) <= 1:
        return None
    return {
        **choices,
        "status": "needs_labels",
        "message": (
            "No task was written. Call the same add tool again with the same task "
            "details. Choose at most one project. In labels, copy the exact name field of one fitting project "
            "and any fitting tags. Pass labels: [] if none fit."
        ),
    }


def _require_timezone(message: str) -> tuple[str, dict | None]:
    zone = os.environ.get("TASKSCOUT_TIMEZONE")
    if not zone:
        return "", {"status": "error", "message": message}
    return zone, None


def _build_add_args(
    *, no_auto_labels: bool = False, labels: list[str] | None = None,
    project: str = "", priority: str = "", note: str = "", extra: tuple[str, ...] | list[str] = (),
) -> tuple[list[str] | None, dict | None]:
    if note and not note.strip():
        return None, {"status": "error", "message": "Provide non-empty note text."}
    if selection := pending_label_selection(labels, no_auto_labels, project):
        return None, selection
    args = ["--no-auto-labels"] if no_auto_labels else []
    if project:
        args.extend(["--project", project])
    if priority:
        args.extend(["--priority", priority])
    if cleaned_note := note.strip():
        args.extend(["--annotate", cleaned_note])
    args.extend(extra)
    for label in labels or []:
        args.extend(["--labels", label])
    return args, None


@mcp.tool(name="add")
def add_undated(
    title: Annotated[str, Field(description=(
        "Concise imperative action; omit unnecessary articles and other synsemantic words without changing word order. Preserve titles explicitly named or quoted by the user and meaningful wording. When linking to another task, omit a purpose phrase that only "
        "names that task. For 'buy stamps for the card', pass 'Buy stamps'."
    ))],
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
    project: Annotated[str, Field(description="Explicit project requested by the user (may be new). Otherwise leave empty and use labels.")] = "",
    priority: Literal["H", "M", "L", ""] = "",
    note: NoteText = "",
) -> dict:
    """Add, sync, and verify one new undated task or reminder.

    When a new action is needed for a known existing task, follow this add with
    link_dependency using the newly added task's UUID as prerequisite_uuid.
    A report of completed work never creates a task. Pass project only when the
    user explicitly names a project (including a new one); otherwise when this
    tool returns needs_labels, choose fitting names and call it again with labels,
    using [] if none fit. Set no_auto_labels when the user asks to leave the task unlabeled.
    Store extra details (such as a URL or reference note) in note rather than bloating title.
    """
    args, error = _build_add_args(
        no_auto_labels=no_auto_labels, labels=labels, project=project, priority=priority, note=note,
    )
    if error is not None:
        return error
    return run(WRITE, "add", *args, "--", title, key="task", expected=dict)


@mcp.tool()
def ensure_rolling_reminder(
    title: str,
    iter: IterationRule,
    first_due_date: str = "",
    first_due_time: str = "",
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
    project: Annotated[str, Field(description="Explicit project requested by the user (may be new). Otherwise leave empty and use labels.")] = "",
    reminder_date: Annotated[str, Field(description="Optional Taskwarrior wait date to hide/defer the first occurrence until that date.")] = "",
    reminder_time: str = "",
    priority: Literal["H", "M", "L", ""] = "",
) -> dict:
    """Ensure a reminder with a maximum gap measured from completion.

    Use for "at least every other day" (iter="P2D") and similar rolling
    habits. Use the established task title when known. An existing matching
    cadence keeps its current deadline. A conflict stops before any write.
    The first deadline defaults to reminder_date when set, otherwise today.
    Pass project only when the user explicitly names one; otherwise when
    needs_labels is returned, retry with fitting labels or [].
    """
    return ensure_recurring_reminder(
        title, iter, "chained", first_due_date, first_due_time, no_auto_labels, labels, project,
        reminder_date, reminder_time, priority,
    )


@mcp.tool()
def ensure_recurring_reminder(
    title: str,
    iter: IterationRule,
    recurrence_type: Literal["chained", "fixed", "fixed+"],
    first_due_date: str = "",
    first_due_time: str = "",
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
    project: Annotated[str, Field(description="Explicit project requested by the user (may be new). Otherwise leave empty and use labels.")] = "",
    reminder_date: Annotated[str, Field(description="Optional Taskwarrior wait date (hides/defers the first occurrence until this date, e.g. 'every September 1st' with an October deadline).")] = "",
    reminder_time: str = "",
    priority: Literal["H", "M", "L", ""] = "",
) -> dict:
    """Check for an active recurring reminder, then create and verify it if missing.

    Honor an explicitly requested type. "At least every three days" and
    "three days after I finish" mean chained. "Every three days" means fixed.
    "Every three days, skip missed dates" means fixed+. Use these defaults
    without asking about the type. All three use native iter. For corrections
    to an existing series, call change_recurrence_type or change_recurrence_interval.
    An existing matching series keeps its deadline. A conflict stops before
    writing. Default "every <Month>" without a day to the 1st of that month.
    Pass reminder_date (and optional reminder_time) when the first
    occurrence should wait until a reminder date (e.g. 'every September 1st to
    get a flu shot by October 15' -> reminder_date='2027-09-01',
    first_due_date='2027-10-15'). The first deadline defaults to reminder_date
    when given, otherwise local end of day today (23:59:59). Leave
    first_due_time unset for date-only or end-of-day deadlines. Use it only for
    an explicit clock time. For a bounded series, state the requested end date
    after the verified confirmation. Pass project only when the user explicitly
    names one; otherwise if needs_labels is returned, retry with fitting labels or [].
    """
    if reminder_time and not reminder_date:
        return {"status": "error", "message": "A clock time needs a corresponding date."}
    common_args, error = _build_add_args(
        no_auto_labels=no_auto_labels, labels=labels, project=project, priority=priority,
    )
    if error is not None:
        return error
    zone, error = _require_timezone("TASKSCOUT_TIMEZONE is required for the first deadline.")
    if error is not None:
        return error
    due_date = first_due_date or reminder_date or "today"
    args = [
        f"--iter={iter}", "--repeat-type", recurrence_type,
        "--due", due_date, "--timezone", zone,
    ]
    if first_due_time:
        args.extend(["--due-time", first_due_time])
    if reminder_date:
        args.extend(["--wait", reminder_date])
    if reminder_time:
        args.extend(["--wait-time", reminder_time])
    args.extend(common_args)
    response = run(WRITE, "add", *args, "--", title, key="task", expected=dict)
    if response["status"] == "ok":
        cadence = {
            "chained": "from completion",
            "fixed": "on the original schedule",
            "fixed+": "on the original schedule, skipping past slots",
        }
        rule = response["task"].get("iter") or response["task"]["recur"]
        suffix = f" Repeats {cadence[recurrence_type]} (`{display_iteration_rule(rule, ZoneInfo(zone))}`)."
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
    title: Annotated[str, Field(description=(
        "Concise imperative title. Omit unnecessary articles and other synsemantic words without changing word order while preserving meaning, names, and titles explicitly named or quoted by the user. "
        "Capitalize the first letter and remove request framing and timing."
    ))],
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
            'Taskwarrior wait date (hides/defers until date or reminder). Pass a named weekday such as Monday verbatim. '
            'For “Remind me on DATE at TIME” or “wait until DATE”, put DATE here and omit all deadline fields. '
            'In “Remind me to do X by tonight”, tonight is a deadline for X, so omit the reminder fields.'
        )),
    ] = "",
    reminder_time: Annotated[
        str,
        Field(description=(
            'Local time for the wait/reminder date in 24-hour format (HH:MM).'
        )),
    ] = "",
    prerequisite_uuid: UUID | None = None,
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
    scheduled_date: Annotated[str, Field(description="Taskwarrior scheduled date (planned work date, not wait).")] = "",
    scheduled_time: Annotated[str, Field(description="Planned local start time in 24-hour format.")] = "",
    project: Annotated[str, Field(description="Explicit project requested by the user (may be new). Otherwise leave empty and use labels.")] = "",
    priority: Literal["H", "M", "L", ""] = "",
    note: NoteText = "",
) -> dict:
    """Add, sync, and verify a task with a deadline, wait/reminder, planned start, priority, note, or prerequisite.

    Use only for a new task. deadline_date sets due, reminder_date sets Taskwarrior's wait field (hides/defers until date), and scheduled_date sets scheduled. Pass project only when the user explicitly names one; otherwise when this tool returns needs_labels, choose fitting
    names and call it again with labels, using [] if none fit. Set no_auto_labels
    when the user asks to leave the task unlabeled.
    “Remind me to do X by the end of the day” means deadline_date=today only.
    Set reminder fields only for a separately requested notification time.
    Prefer concise action titles without unnecessary articles or other synsemantic words (without changing word order); preserve explicitly named or quoted titles and meaningful wording. Keep timing out of the title, and store extra details (such as a URL or reference note) in note. Pass the intended date
    (today, tomorrow, a weekday name, eoy, or YYYY-MM-DD) with any requested local time in zero-padded 24-hour HH:MM or HH:MM:SS.
    Pass a named weekday directly so TaskScout resolves it in the configured time zone.
    Ask if the intended day or AM/PM is unclear. “Remind me” alone supplies no date.
    On success, output only reply_to_user and any returned project_definition_prompt; then stop.
    On error, report that the timed write failed
    and stop. A prerequisite UUID must come from a verified result.
    """
    if any(clock and not day for day, clock in (
        (deadline_date, deadline_time), (reminder_date, reminder_time), (scheduled_date, scheduled_time),
    )):
        return {"status": "error", "message": "A clock time needs a corresponding date."}
    args = ["add"]
    if deadline_date or reminder_date or scheduled_date:
        zone, error = _require_timezone(
            "TaskScout could not save the timing because its local server time zone is not configured."
        )
        if error is not None:
            return error
        args.extend(["--timezone", zone])
    extra = []
    for flag, value in (
        ("--due", deadline_date), ("--due-time", deadline_time),
        ("--wait", reminder_date), ("--wait-time", reminder_time),
        ("--scheduled", scheduled_date), ("--scheduled-time", scheduled_time),
    ):
        if value:
            extra.extend([flag, value])
    if prerequisite_uuid:
        extra.extend(["--depends", str(prerequisite_uuid)])
    common_args, error = _build_add_args(
        no_auto_labels=no_auto_labels, labels=labels, project=project, priority=priority, note=note, extra=extra,
    )
    if error is not None:
        return error
    args.extend(common_args)
    return run(WRITE, *args, "--", title, key="task", expected=dict)


CLEAR_DATES = {"clear", "none"}


@mcp.tool()
def update_timing(
    uuid: UUID,
    expected_title: str,
    deadline_date: Annotated[str, Field(description="Due date, or 'clear' to remove it.")] = "",
    deadline_time: str = "",
    reminder_date: Annotated[str, Field(description="Taskwarrior wait date (hides/defers until date or reminder), or 'clear' to remove it.")] = "",
    reminder_time: str = "",
    scheduled_date: Annotated[str, Field(description="Taskwarrior scheduled date (planned work date, not wait), or 'clear' to remove it.")] = "",
    scheduled_time: str = "",
) -> dict:
    """Correct or clear timing on one verified ordinary task: deadline_date sets due, reminder_date sets Taskwarrior's wait field (hides/defers until date), and scheduled_date sets scheduled. Use its UUID and exact stored title. Pass only changed date fields, using named weekdays verbatim and local HH:MM when specified, or 'clear' to remove a date. Preserves all other fields. On success copy reply_to_user exactly."""
    dates = (("--due", deadline_date, deadline_time), ("--wait", reminder_date, reminder_time),
             ("--scheduled", scheduled_date, scheduled_time))
    if not any(day for _, day, _ in dates) or any(
        clock and (not day or day.strip().casefold() in CLEAR_DATES)
        for _, day, clock in dates
    ):
        return {"status": "error", "message": "Provide at least one changed date; a clock time needs a non-clear date."}
    args = ["modify", str(uuid), "--expect-title", expected_title]
    if any(day and day.strip().casefold() not in CLEAR_DATES for _, day, _ in dates):
        zone, error = _require_timezone("TaskScout's local server time zone is not configured.")
        if error is not None:
            return error
        args.extend(["--timezone", zone])
    for flag, day, clock in dates:
        if day:
            args.extend([flag, "clear" if day.strip().casefold() in CLEAR_DATES else day])
        if clock:
            args.extend([flag + "-time", clock])
    return run(WRITE, *args, key="task", expected=dict)


@mcp.tool()
def update_project(
    uuid: UUID,
    expected_title: str,
    project: Annotated[str, Field(description="Exact existing or user-requested new project name, or 'clear' to remove it.")],
) -> dict:
    """Set, change, or clear the project on one verified open task (ordinary or iterative) using its UUID and exact stored title. Preserves all other fields. To drop an unwanted project from open tasks, list them with query(filter='project:<name>') and clear each with project='clear'. On success copy reply_to_user."""
    target = project.strip()
    if not target:
        return {"status": "error", "message": "Provide a project name or 'clear'."}
    value = "clear" if target.casefold() in CLEAR_DATES else target
    return run(WRITE, "modify", str(uuid), f"--expect-title={expected_title}", f"--project={value}",
               key="task", expected=dict)


@mcp.tool()
def update_priority(
    uuid: UUID,
    expected_title: str,
    priority: Annotated[Literal["H", "M", "L", "clear"], Field(description="Taskwarrior priority (H, M, L) or 'clear' to remove it.")],
) -> dict:
    """Set, change, or clear the priority on one verified open task (ordinary or iterative) using its UUID and exact stored title. Preserves all other fields. On success copy reply_to_user."""
    value = "clear" if priority == "clear" else priority
    return run(WRITE, "modify", str(uuid), f"--expect-title={expected_title}", f"--priority={value}",
               key="task", expected=dict)


@mcp.tool()
def update_tags(
    uuid: UUID,
    expected_title: str,
    add_tags: Annotated[list[str] | None, Field(description="Tag names to add (without '+').")] = None,
    remove_tags: Annotated[list[str] | None, Field(description="Tag names to remove (without '-').")] = None,
    clear_tags: Annotated[bool, Field(description="Set true to remove all existing tags before applying any add_tags.")] = False,
) -> dict:
    """Add, remove, or clear tags on one verified open task (ordinary or iterative) using its UUID and exact stored title. Preserves all other fields. On success copy reply_to_user."""
    cleaned_add = [tag.strip() for tag in (add_tags or ())]
    cleaned_remove = [tag.strip() for tag in (remove_tags or ())]
    if not cleaned_add and not cleaned_remove and not clear_tags:
        return {"status": "error", "message": "Provide add_tags, remove_tags, or clear_tags=true."}
    if clear_tags and cleaned_remove:
        return {"status": "error", "message": "clear_tags cannot be combined with remove_tags."}
    if overlap := sorted(set(cleaned_add) & set(cleaned_remove)):
        return {"status": "error", "message": "Cannot both add and remove the same tag(s): " + ", ".join(overlap) + "."}
    invalid = [tag for tag in (*cleaned_add, *cleaned_remove) if not re.fullmatch(r"[\w][\w.-]*", tag)]
    if invalid:
        return {"status": "error", "message": "Invalid tag name(s) (omit '+' or '-'): " + ", ".join(invalid) + "."}
    args = ["modify", str(uuid), f"--expect-title={expected_title}"]
    if clear_tags:
        args.append("--clear-tags")
    for tag in dict.fromkeys(cleaned_add):
        args.extend(["--add-tag", tag])
    for tag in dict.fromkeys(cleaned_remove):
        args.extend(["--remove-tag", tag])
    return run(WRITE, *args, key="task", expected=dict)


@mcp.tool()
def annotate(
    uuid: UUID,
    expected_title: str,
    note: Annotated[str, Field(min_length=1, description="Note text to attach to the task.")],
) -> dict:
    """Add an annotation (note) to one verified open task using its UUID and exact stored title. Preserves all other fields and existing notes; identical notes are idempotent. On success copy reply_to_user."""
    cleaned = note.strip()
    if not cleaned:
        return {"status": "error", "message": "Provide non-empty note text."}
    return run(WRITE, "modify", str(uuid), f"--expect-title={expected_title}",
               "--annotate", cleaned, key="task", expected=dict)


@mcp.tool()
def denotate(
    uuid: UUID,
    expected_title: str,
    note: Annotated[str, Field(min_length=1, description="Exact note text or a unique substring identifying the annotation to remove.")],
) -> dict:
    """Remove one matching annotation (note) from a verified open task using its UUID and exact stored title. Preserves all other fields and remaining notes. On success copy reply_to_user."""
    cleaned = note.strip()
    if not cleaned:
        return {"status": "error", "message": "Provide non-empty note text to remove."}
    return run(WRITE, "modify", str(uuid), f"--expect-title={expected_title}",
               "--denotate", cleaned, key="task", expected=dict)


@mcp.tool()
def find_open(title: str) -> dict:
    """Look up an existing open task to get its verified UUID and stored fields before starting, stopping, deleting, completing, renaming, updating, or linking it. For answering user questions about one specific task (such as when it is due, its status, tags, recurrence, dependencies, or notes), use inspect; for topic lists or 'what X tasks remain?', use query. Sync and find open tasks, including active recurring occurrences. Search by the action phrase when known. Before writing, verify that the description and any relevant dates fit what the user did. A single topic match is insufficient when its action is unclear. A missing match never triggers an add."""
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

    Link only when one task is clearly required to complete the other; a shared topic
    alone is insufficient. Wait for the add or lookup results before calling this tool.
    Pass the task being blocked as uuid and the task it depends on as prerequisite_uuid.
    Both UUIDs must come from tool results. Copy reply_to_user for a single write. When
    this is one of multiple writes, copy reply_to_user_bullet into the list of confirmations.
    """
    return run(WRITE, "link-dependency", str(uuid), str(prerequisite_uuid), key="task", expected=dict)


@mcp.tool()
def unlink_dependency(uuid: UUID, prerequisite_uuid: UUID) -> dict:
    """Remove a prerequisite link from an open task while preserving any other dependencies. Use verified UUIDs."""
    return run(WRITE, "unlink-dependency", str(uuid), str(prerequisite_uuid), key="task", expected=dict)


@mcp.tool(name="complete")
def complete_task(
    uuid: UUID,
    completed_date: Annotated[
        str,
        Field(description="Optional local completion date (today, yesterday, or YYYY-MM-DD). Omit or pass today for current time; past dates stamp 23:59:59 local time; future dates are rejected."),
    ] = "",
) -> dict:
    """Complete the verified open record only after matching its action and any relevant date to the user’s request. Pass completed_date only when the user specifies a completion date (yesterday or a past YYYY-MM-DD). Sync and return newly unblocked tasks. Taskwarrior advances recurring dates natively."""
    args = ["done", str(uuid)]
    if day := completed_date.strip():
        zone, error = _require_timezone(
            "TaskScout could not save the completion date because its local server time zone is not configured."
        )
        if error is not None:
            return error
        args.extend(["--date", day, "--timezone", zone])
    return run(WRITE, *args, key="task", expected=dict)


@mcp.tool(name="start")
def start_task(uuid: UUID, expected_title: str) -> dict:
    """Mark the verified open task as started (in progress). Use the UUID and exact stored title from find_open or a verified report. Sync and verify its start timestamp; starting an already started task preserves its original timestamp. Call when the user asks to start or mark a task in progress."""
    return run(WRITE, "modify", str(uuid), f"--expect-title={expected_title}", "--start",
               key="task", expected=dict)


@mcp.tool(name="stop")
def stop_task(uuid: UUID, expected_title: str) -> dict:
    """Clear the start timestamp on a verified open task (remove from in-progress). Use the UUID and exact stored title from find_open or a verified report. Sync and verify that start is cleared; stopping an unstarted task preserves its state."""
    return run(WRITE, "modify", str(uuid), f"--expect-title={expected_title}", "--stop",
               key="task", expected=dict)


@mcp.tool(name="delete")
def delete_task(uuid: UUID, expected_title: str) -> dict:
    """Delete the verified open task only when the user explicitly asks to delete or remove it. Use its UUID and exact stored title. If it belongs to a recurring series, clarify whether the user wants to end the series or remove an occurrence before acting. Sync and verify deletion. Ordinary deleted tasks can be restored with reopen."""
    return run(WRITE, "delete", str(uuid), f"--expect-title={expected_title}",
               key="task", expected=dict)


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
