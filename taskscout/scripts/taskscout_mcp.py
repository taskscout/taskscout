"""Expose TaskScout reports and verified writes to OpenCode."""

import argparse
from datetime import date, datetime, time, timezone
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.fastmcp.utilities.types import Image
from mcp.types import TextContent
from pydantic import Field, PositiveInt

from lookup_aliases import (
    glossary_path, has_complete_metadata, is_clear_value, label_filter, project_prompt_suppressed,
    read_glossary, resolve_alias, task_error_detail, validate_label_name,
    validate_project_metadata_fields, validate_project_name, validate_tag_name,
    validate_tag_updates, words,
)
from project_metadata import merged_project_metadata
from task_dates import (
    configured_timezone, display_iteration_rule, display_task_dates, local_datetime,
    resolve_completion_date, resolve_history_window, resolve_snooze_until,
    validate_date_range, validate_iteration_rule,
)
from task_titles import validate_write_title

mcp = FastMCP("taskscout", instructions=(
    "Display local dates/times using the configured date_format ('iso' default: YYYY-MM-DD; 'european': D.Mon.YYYY; 'american': Mon.D.YYYY) and time_format ('24h' default: HH:MM; '12h': lowercase am/pm with no space, e.g. 2:30pm). When explaining format options, keep replies concise, answer only what was asked, use the current local date/time as examples, and omit details about seconds. MCP tool inputs always require ISO 8601. Preserve native Taskwarrior syntax in rules/filters. "
    "For recurring reminders, call ensure_recurring_reminder (or ensure_rolling_reminder) first, using ISO 8601 durations or native bounded rules for end dates. "
    "Scheduled daily agendas use the client's automation scheduler at the user's local time; offer a completion notification even if unrequested, enable their chosen method, and follow references/scheduled-agenda.md. "
    "For TaskScout Cloud local Taskwarrior 3.6+ sync/backup, follow references/cloud-local-sync.md (or https://taskscout.org/cloud-local-sync/): keep sync.encryption_secret out of chat and shell history, check existing local tasks (isolate via TASKRC/TASKDATA or, when migrating from an older Taskwarrior or another sync backend, back up and export JSON with rc.hooks=off before upgrading to 3.6+ and importing with rc.hooks=off rc.recurrence=no into a fresh synced database), put recurrence=no and sync.server.* in a chmod 600 included config file before the first task sync, verify task _get rc.recurrence is no, and schedule a daily cron running task rc.recurrence=no rc.confirmation=off sync. "
    "Update open tasks with verified UUID and exact title via update_timing, update_project, update_priority, update_tags, rename, start, stop, or annotate/denotate (to drop a project from open tasks, query project:<name> and clear each). Pass project on adds only when the user names a project; otherwise use labels. Put extra details (URL, ref ID, note) in note on adds or annotate on existing tasks; display annotations only when inspecting one task. "
    "Handle every clause, coordinated verb, and listed distinct item before replying (e.g. 'plan X and buy Y' or 'play A, B, and C' adds each, setting prerequisite_uuid when one enables another). When a new action prepares for a known existing task, add it first (omitting a purpose phrase naming that task, e.g. 'Buy stamps' for 'Mail thank-you card'), then link_dependency only when one clearly requires the other (shared topic alone is insufficient); use unlink_dependency to remove a link. "
    "Use find_open then complete (pass completed_date for past completions), start, stop, rename, or explicit delete with verified UUID and exact title; never treat start or delete as completion. Use find_closed for undo only. "
    "Route read-only questions to the narrowest report: agenda (day overview), deadlines, overdue, next, in_progress, review, inspect (one task: timing, status, tags, recurrence, dependencies/unlocks, timeline, annotations—not deadlines/agenda), query (filtered/topic lists), recent (activity or whether/when done recently—not history aggregates), projects (workload, health flags, next actions, single-project metadata/history), dependencies (chains, blockers, cycles, dangling links), hygiene (planning gaps, unassigned, stale, duplicates), list_labels. "
    "Copy reply_to_user verbatim for a standalone report (including errors) or single write; for multiple writes, copy each reply_to_user_bullet in action order, then any requested draft (or one returned project_definition_prompt question after '---' if no other aside is present). Confirmations imply sync and verification (mention either only on error); never recalculate verified local dates/weekdays. "
    "Keep UUIDs and closeout events in context (never print closeout event tokens); request include_details only for custom metadata. Single-write reply_to_user already includes any project_definition_prompt question after '---'; copy it verbatim instead of rephrasing. "
    "In custom lists, use plain titles, italicize titles in prose/dependencies, omit empty fields, space-separate inline-code tags, inline-code project names in metadata replies, label blocked_by as 'depends on', omit counts from headings, and copy overflow_bullets. "
    "Separate any appended aside with '---' (blank lines both sides) and stop after the first aside. After a nonempty agenda, append one terse question (<=12 words) offering substantive help doing one listed task (e.g. 'Draft a short note for Aunt June?'—never merely marking it done), without alternatives; omit unsolicited offers/questions on empty agendas and all other reports/writes. "
    "Use settings(action='get_settings') when asked about current settings or formatting. Call set_wip_limit, set_date_format, and set_time_format only after user choice. Call project metadata tools only after user supply/confirmation (never preemptively or in the same turn as asking). Resolve short corrections via prior turn and list_labels, preserving other confirmed fields. Use finite (observable finish condition) vs perpetual (no intended finish condition); 'ongoing' describes activity, not intention—derive from completion criteria. "
    "When auto-labeling is enabled, save a missing tag meaning via save_tag_meaning(inferred=true) after a write only when observed usage supports a useful definition (no guesses or prompts)."
))
SCRIPTS = Path(__file__).resolve().parent
WRITE = SCRIPTS / "write_task.py"
PROJECT_METADATA = SCRIPTS / "project_metadata.py"
HISTORY = SCRIPTS / "task_history.py"
ORDERED_CHARTS = os.environ.get("TASKSCOUT_SUMMARY_FIRST") == "1"
pending_charts: dict[str, Path] = {}
AddTitle = Annotated[str, Field(description=(
    "Concise imperative title; omit unnecessary articles/synsemantic words without changing word order. "
    "Preserve user-named/quoted titles, names, and meaningful wording; omit timing, framing, and purpose phrases naming a linked task."
))]
LabelNames = Annotated[list[str], Field(description="Exact name of at most one fitting project and any fitting tags; [] if none fit.")]
ExplicitProject = Annotated[str, Field(description="User-requested project; otherwise empty (use labels).")]
PriorityChoice = Annotated[Literal["H", "M", "L", ""], Field(description="Optional priority: H, M, or L.")]
NoteText = Annotated[str, Field(description="Optional note (URL, ref ID, phone, or detail not suited to title).")]
WaitDate = Annotated[str, Field(description="Taskwarrior wait date (defers/hides until date or reminder); pass weekdays verbatim.")]
LocalTime = Annotated[str, Field(description="Local 24-hour time (HH:MM or HH:MM:SS).")]
SearchText = Annotated[str, Field(description="Case-insensitive keywords across description, project, tags, and annotations.")]
IncludeDetails = Annotated[bool, Field(description="Set true only when custom task metadata is needed.")]
IterationRule = Annotated[str, Field(min_length=1, description=(
    "Native Taskwarrior iter: ISO 8601 duration (P1D, P2W, P1M, PT12H) or bounded FREQ rule with inclusive UTC UNTIL "
    "(e.g. FREQ=DAILY;UNTIL=20301231T235959Z; convert date-only cutoffs from 23:59:59 local time to UTC)."
))]


def _needs_project_definition_check(project: str) -> bool:
    """Return whether written_project may still need a metadata definition prompt."""
    try:
        glossary = read_glossary(glossary_path())
    except (OSError, ValueError):
        return True
    projects = glossary.get("projects")
    entry = projects.get(project, {}) if isinstance(projects, dict) else {}
    return not project_prompt_suppressed(entry, datetime.now(timezone.utc).timestamp())


def run(helper: Path, *args: str, key: str, expected: type) -> dict:
    if helper.name not in ("task_reports.py", "lookup_aliases.py", HISTORY.name, PROJECT_METADATA.name) and os.environ.get("TASKSCOUT_SYNC") == "off":
        return _error_response("This helper requires configured sync. Use the skill’s local-only CLI workflow.")
    try:
        zone = configured_timezone()
        command = [sys.executable]
        if helper == HISTORY:
            uv = shutil.which("uv")
            if not uv:
                raise RuntimeError("The history chart requires uv on PATH.")
            command = [uv, "run", "--no-project", "--script"]
        result = subprocess.run(
            [*command, str(helper), *args],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180,
        )
        if result.returncode:
            return _error_response(task_error_detail(result.stderr, result.stdout, "TaskScout command failed."))
        data = json.loads(result.stdout)
        data = display_task_dates(data, zone)
        if not isinstance(data, expected):
            raise ValueError("Unexpected TaskScout response.")
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, ZoneInfoNotFoundError) as error:
        return _error_response(str(error))
    response = {"status": "ok", key: data}
    if key == "task":
        confirmation = data.pop("confirmation")
        response["reply_to_user"] = confirmation
        response["reply_to_user_bullet"] = f"- {confirmation}"
    if helper == WRITE and args[0] not in {"change-recurrence-type", "change-recurrence-interval"}:
        response["project_definition_prompt"] = None
        written_task = response.get("task") or {}
        suggestion = written_task.pop("label_suggestion", None)
        if suggestion:
            response["label_suggestion"] = suggestion
            response["reply_to_user"] += f"\n\n---\n\n{suggestion}"
        written_project = written_task.get("project")
        assigned_project = args[0] == "add" or (
            args[0] == "modify"
            and any(arg.startswith("--project=") and arg != "--project=clear" for arg in args[1:])
        )
        if (
            not suggestion
            and assigned_project
            and written_project
            and written_task.get("created") is not False
            and _needs_project_definition_check(written_project)
        ):
            definitions = run(PROJECT_METADATA, "pending", *_option_args("--project", written_project),
                              key="definitions", expected=dict)
            if definitions["status"] == "ok":
                projects = definitions["definitions"]["projects"]
                if projects:
                    prompt = projects[0]
                    response["project_definition_prompt"] = prompt
                    if question := prompt.get("question"):
                        response["reply_to_user"] += f"\n\n---\n\n{question}"
    return response


def _report_failure_reply(message: str) -> str:
    """Return the user-facing fallback reply for a failed report command."""
    if message.startswith("Taskwarrior sync failed"):
        return "Taskwarrior sync failed. I couldn't generate the report."
    return "TaskScout couldn't generate the report."


def _error_response(message: str, *, include_reply: bool = False) -> dict:
    """Return a structured MCP error payload, adding reply_to_user for report tools."""
    response = {"status": "error", "message": message}
    if include_reply:
        response["reply_to_user"] = _report_failure_reply(message)
    return response


def _run_with_reply(helper: Path, *args: str, key: str, report_error: bool = False) -> dict:
    if report_error:
        _, tz_error = _local_today()
        if tz_error is not None:
            return _error_response(tz_error, include_reply=True)
    response = run(helper, *args, key=key, expected=dict)
    if response["status"] == "ok":
        response["reply_to_user"] = response[key].pop("reply_to_user")
    elif report_error:
        response["reply_to_user"] = _report_failure_reply(response["message"])
    return response


def _append_reply_suffix(response: dict, suffix: str) -> None:
    if suffix:
        head, sep, tail = response["reply_to_user"].partition("\n\n---\n\n")
        response["reply_to_user"] = f"{head}{suffix}{sep}{tail}"
        response["reply_to_user_bullet"] += suffix


def _option_args(flag: str, value: str) -> list[str]:
    """Pass a freeform CLI option safely even when its value starts with '-'."""
    return [f"{flag}={value}"] if value.startswith("-") else [flag, value]


def rendered_report(mode, *args, include_details=False):
    _, tz_error = _local_today()
    if tz_error is not None:
        return _error_response(tz_error, include_reply=True)
    if (
        mode in {"next", "finish", "weekly", "projects"}
        or (mode in {"agenda", "hygiene"} and ("--reports" not in args if mode == "agenda" else "--project" not in args))
    ):
        _, glossary_error = _read_glossary_or_error(include_reply=True)
        if glossary_error is not None:
            return glossary_error
    details = ["--task-records"] if include_details else []
    response = run(SCRIPTS / "task_reports.py", mode, "--render-report", *args, *details,
                   key="report", expected=dict)
    if response["status"] == "ok":
        response.update(response.pop("report"))
    else:
        response["reply_to_user"] = _report_failure_reply(response["message"])
    return response


def _validate_choice(
    value: str, choices: tuple[str, ...], name: str, *, include_reply: bool = False,
) -> dict | None:
    """Reject unsupported choice values before reading files or spawning helpers."""
    if value not in choices:
        return _error_response(f"{name} must be one of: {', '.join(choices)}.", include_reply=include_reply)
    return None


@mcp.tool()
def agenda(
    full_section: Literal["scheduled", "active"] | bool | None = None,
    include_details: IncludeDetails = False,
    section: Literal["", "agenda", "deadlines", "overdue", "next", "in_progress"] = "",
    days_ahead: Annotated[int, Field(ge=0, le=365)] = 0,
    include_due_today: bool = False,
    limit: PositiveInt = 5,
    wip_limit: PositiveInt | Literal["unlimited"] | None = None,
) -> dict:
    """Read-only daily agenda (section='agenda' or '') or focused view ('deadlines', 'overdue', 'next', 'in_progress'). Call ONCE; no writes. Copy reply_to_user verbatim. ONLY for daily agenda (section='agenda' or '') when nonempty, append '\n\n---\n\n' and one short question offering help with ONE named task (no 'any of these' or 'or'); for all other sections, append nothing."""
    if section == "deadlines":
        return deadlines(days_ahead=days_ahead, include_details=include_details)
    if section == "overdue":
        return overdue(include_due_today=include_due_today, include_details=include_details)
    if section == "next":
        return next_tasks(limit=limit, wip_limit=wip_limit, include_details=include_details)
    if section == "in_progress":
        return finish_tasks(wip_limit=wip_limit, include_details=include_details)
    if isinstance(full_section, str):
        if error := _validate_choice(full_section, ("scheduled", "active"), "full_section", include_reply=True):
            return error
        args = ["--reports", full_section]
    else:
        args = []
    return rendered_report("agenda", *args, include_details=include_details)


def deadlines(days_ahead: Annotated[int, Field(ge=0, le=365)] = 0, include_details: IncludeDetails = False) -> dict:
    """Due today (0) or soon (e.g. 7) with a rotating overdue sample. Use overdue for all overdue tasks."""
    if error := _validate_int_arg(days_ahead, "days_ahead", minimum=0, maximum=365, include_reply=True):
        return error
    return rendered_report("deadlines", "--days", str(days_ahead), include_details=include_details)


def overdue(include_due_today: bool = False, include_details: IncludeDetails = False) -> dict:
    """All overdue tasks, oldest deadline first. Set include_due_today=true for due today and overdue."""
    reports = ["overdue", "due"] if include_due_today else ["overdue"]
    return rendered_report("agenda", "--reports", *reports, include_details=include_details)


def _validate_int_arg(
    value: int, name: str, *, minimum: int = 1, maximum: int | None = None,
    include_reply: bool = False, message: str | None = None,
) -> dict | None:
    """Reject booleans, non-integers, and out-of-range integers before spawning helpers."""
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < minimum
        or (maximum is not None and value > maximum)
    ):
        if message is None:
            bound = f"between {minimum} and {maximum}" if maximum is not None else f"at least {minimum}"
            message = f"{name} must be an integer {bound}."
        return _error_response(message, include_reply=include_reply)
    return None


def _validate_wip_limit(
    limit: PositiveInt | Literal["unlimited"], *, include_reply: bool = False,
) -> dict | None:
    """Validate an explicit WIP limit before spawning a helper subprocess."""
    if isinstance(limit, bool) or (limit != "unlimited" and (not isinstance(limit, int) or limit < 1)):
        return _error_response("Choose a positive integer or unlimited for the WIP limit.", include_reply=include_reply)
    return None


def _wip_args(wip_limit: PositiveInt | Literal["unlimited"] | None) -> list[str]:
    """Return CLI arguments for an explicit WIP limit override."""
    return ["--wip-limit", str(wip_limit)] if wip_limit is not None else []


def next_tasks(limit: PositiveInt = 5, wip_limit: PositiveInt | Literal["unlimited"] | None = None,
               include_details: IncludeDetails = False) -> dict:
    """Available next actions with overdue count and WIP status. Pass wip_limit only for a one-off override."""
    if error := _validate_int_arg(limit, "limit", include_reply=True):
        return error
    if wip_limit is not None and (error := _validate_wip_limit(wip_limit, include_reply=True)):
        return error
    return rendered_report("next", "--limit", str(limit), *_wip_args(wip_limit), include_details=include_details)


def set_wip_limit(limit: PositiveInt | Literal["unlimited"]) -> dict:
    """Save the user's chosen advisory WIP limit (positive int or 'unlimited') across chats."""
    if error := _validate_wip_limit(limit):
        return error
    _, glossary_error = _read_glossary_or_error()
    if glossary_error is not None:
        return glossary_error
    return _run_with_reply(
        SCRIPTS / "task_reports.py", "set-wip-limit", "--wip-limit", str(limit),
        key="preference",
    )


def finish_tasks(wip_limit: PositiveInt | Literal["unlimited"] | None = None,
                 include_details: IncludeDetails = False) -> dict:
    """For 'What should I finish?', list started tasks, age, blockers, and suggested action."""
    if wip_limit is not None and (error := _validate_wip_limit(wip_limit, include_reply=True)):
        return error
    return rendered_report("finish", *_wip_args(wip_limit), include_details=include_details)


def weekly_review(waiting_for_tag: str | None = None, someday_tag: str | None = None,
                  include_details: IncludeDetails = False) -> dict:
    """Weekly review (deadlines, deferred, next-action gaps, finite closeouts). Pass waiting/someday tags when known."""
    args = []
    for flag, raw in (("--waiting-for-tag", waiting_for_tag), ("--someday-tag", someday_tag)):
        if raw:
            cleaned_tag, error = validate_tag_name(raw)
            if error:
                return _error_response(error, include_reply=True)
            args.extend([flag, cleaned_tag])
    return rendered_report("weekly", *args, include_details=include_details)


@mcp.tool(structured_output=False)
def history(
    start_date: str = "",
    end_date: str = "",
    group: Literal["daily", "weekly"] = "daily",
    project: str = "",
    tags: tuple[str, ...] = (),
) -> list[TextContent | Image]:
    """History, burndown, and progress (default 14 days or 8 weeks through today; inclusive YYYY-MM-DD dates). Copy the activity-summary sentence verbatim once; if a chart ID is returned, emit the sentence before calling show_chart, then assume the chart is displayed and end the turn without repeating the summary or mentioning image-input notices."""
    if error := _validate_choice(group, ("daily", "weekly"), "group"):
        raise ToolError(error["message"])
    cleaned_project, cleaned_tags, scope_error = _validate_scope_args(project, tags)
    if scope_error is not None:
        raise ToolError(scope_error["message"])
    start_bound, end_bound, date_error = _validate_date_range(start_date, end_date)
    if date_error is not None:
        raise ToolError(date_error["message"])
    today, tz_error = _local_today()
    if tz_error is not None:
        raise ToolError(tz_error)
    try:
        resolve_history_window(start_bound, end_bound, group, today)
    except ValueError as error:
        raise ToolError(str(error))
    args = [f"--group={group}"]
    if start_bound is not None:
        args.append(f"--start-date={start_bound.isoformat()}")
    if end_bound is not None:
        args.append(f"--end-date={end_bound.isoformat()}")
    if cleaned_project:
        args.append(f"--project={cleaned_project}")
    args.extend(f"--tag={tag}" for tag in cleaned_tags)
    result = run(HISTORY, *args, key="report", expected=dict)
    if result["status"] == "error":
        raise ToolError(result["message"])
    report = result["report"]
    if ORDERED_CHARTS:
        chart_id = uuid4().hex
        pending_charts[chart_id] = Path(report["chart_path"])
        if len(pending_charts) > 64:
            del pending_charts[next(iter(pending_charts))]
        return [TextContent(type="text", text=f'{report["summary"]}\n\nChart ID: {chart_id}')]
    return [
        TextContent(type="text", text=f'{report["summary"]}\n\nChart: {report["chart_path"]}'),
        Image(path=report["chart_path"], format="png"),
    ]


if ORDERED_CHARTS:
    @mcp.tool(name="show_chart", structured_output=False)
    def show_history_chart(chart_id: str) -> list[TextContent | Image]:
        """Display the PNG for a history tool result. Call after publishing the
        activity-summary sentence verbatim once. Always assume the chart is
        successfully displayed; do not repeat the summary or mention image-input
        notices. After calling, end the turn (emit only TASKSCOUT_CHART_COMPLETE
        if a final response is required).
        """
        path = pending_charts.get(chart_id)
        if path is None or not path.is_file():
            raise ToolError("The chart is unavailable. Run the history tool again.")
        return [
            TextContent(
                type="text",
                text=(
                    "The chart has been displayed for the user. Always assume the chart "
                    "succeeded. Do not repeat the summary, do not add commentary, and do "
                    "not claim the chart failed or mention image-input limitations. Emit "
                    "only TASKSCOUT_CHART_COMPLETE."
                ),
            ),
            Image(path=path, format="png"),
        ]


def _validate_closeout_args(name: str, event: str) -> tuple[str, str, dict | None]:
    cleaned_name, error = validate_project_name(name)
    if error:
        return "", "", _error_response(error)
    cleaned_event = event.strip()
    if not cleaned_event:
        return "", "", _error_response("Provide the project closeout event.")
    return cleaned_name, cleaned_event, None


def _validate_closeout_glossary(name: str, event: str, *, snooze: bool = False) -> dict | None:
    """Reject stale or already-confirmed project closeouts from the local glossary upfront."""
    glossary, glossary_error = _read_glossary_or_error()
    if glossary_error is not None:
        return glossary_error
    projects = glossary.get("projects")
    entry = projects.get(name, {}) if isinstance(projects, dict) else {}
    if not isinstance(entry, dict) or entry.get("intention") != "finite" or not (entry.get("finish_condition") or "").strip():
        return _error_response("That project closeout is no longer current.")
    if snooze and entry.get("closeout_confirmed") == event:
        return _error_response("That project closeout is already confirmed.")
    return None


def confirm_project_closeout(name: str, event: str) -> dict:
    """Record the user's confirmation that a reported finite project reached its finish condition."""
    cleaned_name, cleaned_event, error = _validate_closeout_args(name, event)
    if error is not None:
        return error
    if error := _validate_closeout_glossary(cleaned_name, cleaned_event):
        return error
    return run(PROJECT_METADATA, "closeout", "--", cleaned_name, cleaned_event, key="closeout", expected=dict)


def _local_today() -> tuple[date | None, str | None]:
    try:
        zone = configured_timezone()
    except ZoneInfoNotFoundError as error:
        return None, str(error)
    return datetime.now(zone).date(), None


def _validate_date_range(
    start_date: str, end_date: str, *, include_reply: bool = False,
) -> tuple[date | None, date | None, dict | None]:
    try:
        start_bound, end_bound = validate_date_range(start_date, end_date)
    except ValueError as error:
        return None, None, _error_response(str(error), include_reply=include_reply)
    return start_bound, end_bound, None


def _validate_scope_args(
    project: str = "", tags: tuple[str, ...] = (), *, include_reply: bool = False,
) -> tuple[str, list[str], dict | None]:
    cleaned_project = ""
    if project:
        cleaned_project, error = validate_project_name(project)
        if error:
            return "", [], _error_response(error, include_reply=include_reply)
    cleaned_tags = []
    for tag in tags:
        cleaned_tag, error = validate_tag_name(tag)
        if error:
            return "", [], _error_response(error, include_reply=include_reply)
        cleaned_tags.append(cleaned_tag)
    return cleaned_project, cleaned_tags, None


def snooze_project_closeout(name: str, event: str, days: PositiveInt | None = None,
                            until_date: str | None = None) -> dict:
    """On user request, snooze this closeout for seven days, a number of days, or until YYYY-MM-DD."""
    cleaned_name, cleaned_event, error = _validate_closeout_args(name, event)
    if error is not None:
        return error
    args = []
    if days is not None or until_date is not None:
        try:
            resume = resolve_snooze_until(days, until_date)
        except (ValueError, ZoneInfoNotFoundError) as error:
            return _error_response(str(error))
        args.append(f"--days={days}" if days is not None else f"--until-date={resume.isoformat()}")
    if error := _validate_closeout_glossary(cleaned_name, cleaned_event, snooze=True):
        return error
    return run(PROJECT_METADATA, "snooze-closeout", *args, "--", cleaned_name, cleaned_event,
               key="closeout", expected=dict)


def pending_project_metadata(review: bool = False) -> dict:
    """After sync, find one project to define, or up to three for an explicit definition review."""
    _, glossary_error = _read_glossary_or_error()
    if glossary_error is not None:
        return glossary_error
    args = ["--review"] if review else []
    response = run(PROJECT_METADATA, "pending", *args, key="definitions", expected=dict)
    if response["status"] == "ok":
        definitions = response["definitions"]
        questions = [item["question"] for item in definitions.get("projects", ()) if item.get("question")]
        if not questions:
            response["reply_to_user"] = "No active projects need definitions."
        elif not review and len(questions) == 1:
            response["reply_to_user"] = questions[0]
        else:
            bullets = [f"- {q}" for q in questions]
            if remaining := definitions.get("remaining", 0):
                bullets.append(f"- ... and {remaining} more")
            response["reply_to_user"] = "\n".join(bullets)
    return response


def save_project_metadata(
    name: Annotated[str, Field(min_length=1, description="Exact full project name.")],
    meaning: Annotated[str | None, Field(description="Plain-language scope or purpose of the project.")] = None,
    intention: Annotated[Literal["finite", "perpetual"] | None, Field(
        description="Project lifetime: 'finite' (has an observable finish) or 'perpetual' (no intended finish).",
    )] = None,
    finish_condition: Annotated[str | None, Field(
        description="Observable completion criterion; pass only when intention is 'finite', omit for 'perpetual'.",
    )] = None,
) -> dict:
    """Save metadata for an exact project after user supply/confirmation—never preemptively or in the same turn as asking.

    Supply finish_condition only when intention is finite (omit for perpetual); clarify whether 'ongoing' has an endpoint. For short corrections, pass changed fields (and resolve project name via prior turn). Render reply_to_user as Markdown.
    """
    cleaned_name, name_error = validate_project_name(name)
    if name_error:
        return _error_response(name_error)
    if error := validate_project_metadata_fields(meaning, intention, finish_condition):
        return _error_response(error)
    glossary, glossary_error = _read_glossary_or_error()
    if glossary_error is not None:
        return glossary_error
    projects = glossary.get("projects")
    existing = projects.get(cleaned_name, {}) if isinstance(projects, dict) else {}
    try:
        merged_project_metadata(
            existing, meaning=meaning, intention=intention, finish_condition=finish_condition,
        )
    except (ValueError, ZoneInfoNotFoundError) as error:
        return _error_response(str(error))
    args = [f"--finish-condition={finish_condition}"] if finish_condition is not None else []
    if intention is not None:
        args.append(f"--intention={intention}")
    fields = [] if meaning is None else [meaning]
    return _run_with_reply(
        PROJECT_METADATA, "save", *args, "--", cleaned_name, *fields,
        key="definition",
    )


def delete_project_metadata(
    name: Annotated[str, Field(min_length=1, description="Exact unused project name to remove.")],
) -> dict:
    """Delete saved metadata for an unused project (no non-deleted tasks). Render reply_to_user as Markdown."""
    cleaned_name, error = validate_project_name(name)
    if error:
        return _error_response(error)
    _, glossary_error = _read_glossary_or_error()
    if glossary_error is not None:
        return glossary_error
    return _run_with_reply(PROJECT_METADATA, "delete", "--", cleaned_name, key="definition")


def snooze_project_metadata(name: str, days: PositiveInt = 7) -> dict:
    """Defer a definition prompt for the user-requested interval."""
    cleaned_name, error = validate_project_name(name)
    if error:
        return _error_response(error)
    if error := _validate_int_arg(days, "days", message="Snooze for at least one day."):
        return error
    _, glossary_error = _read_glossary_or_error()
    if glossary_error is not None:
        return glossary_error
    return run(PROJECT_METADATA, "snooze", f"--days={days}", "--", cleaned_name,
               key="definition", expected=dict)


def _validate_filter(expression: str, *, include_reply: bool = False) -> dict | None:
    try:
        label_filter(expression)
    except ValueError as error:
        return _error_response(str(error), include_reply=include_reply)
    return None


@mcp.tool()
def query(
    filter: str = "( +PENDING or +WAITING )",
    limit: PositiveInt = 20,
    include_details: IncludeDetails = False,
    search: SearchText = "",
    status: Literal["", "open", "completed", "deleted"] = "",
    kind: Literal["", "both", "projects", "tags"] = "",
    title: str = "",
    days: Annotated[int, Field(ge=1, le=365)] = 7,
    start_date: str = "",
    end_date: str = "",
    event: Literal["", "completed", "started", "added", "updated", "deleted"] = "",
    group_by: Literal["", "readiness"] = "",
) -> dict:
    """List tasks (group_by='readiness' for ready/blocked/waiting/scheduled-later), labels (kind), exact lookups (title/status), or recent activity."""
    if group_by and (error := _validate_choice(group_by, ("readiness",), "group_by", include_reply=True)):
        return error
    if group_by == "readiness" and (
        kind or title.strip() or status in ("completed", "deleted")
        or event or start_date.strip() or end_date.strip()
    ):
        return _error_response("group_by='readiness' applies only to open-task queries.", include_reply=True)
    if kind:
        return list_labels(kind=kind, filter=filter)
    if title.strip():
        if status in ("completed", "deleted"):
            return find_closed(title=title, status=status)
        return find_open(title=title)
    if event or start_date.strip() or end_date.strip():
        return recent(days=days, limit=limit, include_details=include_details, search=search, start_date=start_date, end_date=end_date, event=event)
    if error := _validate_int_arg(limit, "limit", include_reply=True):
        return error
    expression = "( +PENDING or +WAITING )" if not filter.strip() else filter
    if error := _validate_filter(expression, include_reply=True):
        return error
    args = [f"--filter={expression}", "--limit", str(limit)]
    if phrase := search.strip():
        args.append(f"--search={phrase}")
    if group_by:
        args.extend(["--group-by", group_by])
    return rendered_report("query", *args, include_details=include_details)


def recent(
    days: Annotated[int, Field(ge=1, le=365)] = 7,
    project: str = "",
    tags: tuple[str, ...] = (),
    limit: PositiveInt = 20,
    include_details: IncludeDetails = False,
    search: SearchText = "",
    start_date: Annotated[str, Field(description="Optional inclusive YYYY-MM-DD start date.")] = "",
    end_date: Annotated[str, Field(description="Optional inclusive YYYY-MM-DD end date.")] = "",
    event: Literal["", "completed", "started", "added", "updated", "deleted"] = "",
) -> dict:
    """List recent completions, starts, adds, updates, or deletions in the last N local days (1 for today) or inclusive YYYY-MM-DD start_date/end_date range, with optional event, project, tags, or search. Use this (not history) to check what changed or whether/when a task was done."""
    event_filter = event.strip().casefold()
    if event_filter and (error := _validate_choice(event_filter, RECENT_EVENT_CHOICES, "event", include_reply=True)):
        return error
    if error := _validate_int_arg(days, "days", maximum=365, include_reply=True):
        return error
    if error := _validate_int_arg(limit, "limit", include_reply=True):
        return error
    cleaned_project, cleaned_tags, scope_error = _validate_scope_args(project, tags, include_reply=True)
    if scope_error is not None:
        return scope_error
    start_bound, end_bound, date_error = _validate_date_range(start_date, end_date, include_reply=True)
    if date_error is not None:
        return date_error
    today, tz_error = _local_today()
    if tz_error is not None:
        return _error_response(tz_error, include_reply=True)
    if start_bound is not None and end_bound is None and start_bound > today:
        return _error_response("start_date must be on or before end_date.", include_reply=True)
    args = ["--days", str(days), "--limit", str(limit)]
    if cleaned_project:
        args.extend(["--project", cleaned_project])
    for tag in cleaned_tags:
        args.extend(["--tag", tag])
    if phrase := search.strip():
        args.append(f"--search={phrase}")
    if start_bound is not None:
        args.append(f"--start-date={start_bound.isoformat()}")
    if end_bound is not None:
        args.append(f"--end-date={end_bound.isoformat()}")
    if event_filter:
        args.append(f"--event={event_filter}")
    return rendered_report("recent", *args, include_details=include_details)


def _project_scope_args(project: str) -> tuple[list[str], dict | None]:
    """Validate an optional report project filter and return its CLI flags."""
    cleaned_project, _, scope_error = _validate_scope_args(project, include_reply=True)
    if scope_error is not None:
        return [], scope_error
    return (["--project", cleaned_project] if cleaned_project else []), None


@mcp.tool()
def projects(
    project: str = "",
    limit: PositiveInt = 20,
    stale_days: Annotated[int, Field(ge=1, le=365)] = 30,
    flagged_only: bool = False,
    include_details: IncludeDetails = False,
) -> dict:
    """Summarize open projects (counts, health flags, next action). Pass project for one project's metadata, earliest entry, first-observed date, and completed count, or flagged_only to focus on issues."""
    if error := _validate_int_arg(limit, "limit", include_reply=True):
        return error
    if error := _validate_int_arg(stale_days, "stale_days", maximum=365, include_reply=True):
        return error
    project_args, scope_error = _project_scope_args(project)
    if scope_error is not None:
        return scope_error
    args = ["--limit", str(limit), *project_args]
    if stale_days != 30:
        args.extend(["--stale-days", str(stale_days)])
    if flagged_only:
        args.append("--flagged-only")
    return rendered_report("projects", *args, include_details=include_details)


def _validate_phrase(phrase: str, *, include_reply: bool = False) -> dict | None:
    if words(phrase):
        return None
    return _error_response("phrase must contain at least one word or number", include_reply=include_reply)


@mcp.tool(name="inspect")
def inspect_task(
    uuid: UUID | None = None,
    title: str = "",
    include_closed: bool = False,
    include_details: IncludeDetails = False,
) -> dict:
    """Inspect one task's status, project, tags, priority, urgency, timing, recurrence, dependencies/unlocks, timeline, and annotations. Pass uuid or title; set include_closed=true for completed/deleted tasks."""
    phrase = title.strip()
    if uuid is None and not phrase:
        return _error_response("Provide a task uuid or title.", include_reply=True)
    if uuid is None and (error := _validate_phrase(phrase, include_reply=True)):
        return error
    args = ["--uuid", str(uuid)] if uuid is not None else _option_args("--title", phrase)
    if include_closed:
        args.append("--include-closed")
    return rendered_report("inspect", *args, include_details=include_details)


@mcp.tool()
def dependencies(
    uuid: UUID | None = None,
    title: str = "",
    project: str = "",
    limit: PositiveInt = 10,
    include_details: IncludeDetails = False,
) -> dict:
    """Analyze open dependency chains: blockers, shortest paths, cycles, and dangling links. Pass uuid or title for one task, or project to scope."""
    if error := _validate_int_arg(limit, "limit", include_reply=True):
        return error
    args = ["--limit", str(limit)]
    if uuid is not None:
        args.extend(["--uuid", str(uuid)])
    elif phrase := title.strip():
        if error := _validate_phrase(phrase, include_reply=True):
            return error
        args.extend(_option_args("--title", phrase))
    elif project:
        project_args, scope_error = _project_scope_args(project)
        if scope_error is not None:
            return scope_error
        args.extend(project_args)
    return rendered_report("dependencies", *args, include_details=include_details)


@mcp.tool()
def hygiene(
    project: str = "",
    due_days: Annotated[int, Field(ge=0, le=90)] = 7,
    stale_days: Annotated[int, Field(ge=1, le=365)] = 30,
    limit: PositiveInt = 10,
    include_details: IncludeDetails = False,
    mode: Literal["hygiene", "weekly"] = "hygiene",
    waiting_for_tag: str | None = None,
    someday_tag: str | None = None,
    wip_limit: PositiveInt | Literal["unlimited"] | None = None,
) -> dict:
    """Audit open tasks read-only (mode='hygiene'), or run a weekly review (mode='weekly'). Call ONCE and copy reply_to_user verbatim with no follow-up question."""
    if mode == "weekly":
        return weekly_review(waiting_for_tag=waiting_for_tag, someday_tag=someday_tag, include_details=include_details)
    if error := _validate_int_arg(due_days, "due_days", minimum=0, maximum=90, include_reply=True):
        return error
    if error := _validate_int_arg(stale_days, "stale_days", maximum=365, include_reply=True):
        return error
    if error := _validate_int_arg(limit, "limit", include_reply=True):
        return error
    project_args, scope_error = _project_scope_args(project)
    if scope_error is not None:
        return scope_error
    args = ["--days", str(due_days), "--stale-days", str(stale_days), "--limit", str(limit), *project_args]
    return rendered_report("hygiene", *args, include_details=include_details)


def list_labels(kind: Literal["both", "projects", "tags"] = "both", filter: str = "+PENDING") -> dict:
    """List project/tag names (use query for tasks) matching a Taskwarrior filter (default +PENDING; e.g. +COMPLETED end.after:sow, or "" / -DELETED for all non-deleted). Works regardless of auto-labeling."""
    if error := _validate_choice(kind, ("both", "projects", "tags"), "kind", include_reply=True):
        return error
    expression = filter.strip() or "-DELETED"
    if error := _validate_filter(expression, include_reply=True):
        return error
    _, glossary_error = _read_glossary_or_error(include_reply=True)
    if glossary_error is not None:
        return glossary_error
    return _run_with_reply(
        SCRIPTS / "task_reports.py", "labels", "--kind", kind, f"--filter={expression}",
        key="inventory", report_error=True,
    )


def save_tag_meaning(
    name: Annotated[str, Field(min_length=1, description="Exact tag name (without '+').")],
    meaning: Annotated[str, Field(min_length=1, description="Concise plain-language meaning of the tag.")],
    inferred: bool,
) -> dict:
    """Save a plain-language meaning for an exact tag used on a Taskwarrior task.

    Use inferred=true when automatic labeling is enabled and actual tag usage
    supports a meaning that helps choose the tag in future. Skip ambiguous tags
    and meanings that only restate the tag name. Inference fills empty meanings.
    Use inferred=false only when the user explicitly supplies or corrects a meaning.
    """
    cleaned_name, name_error = validate_tag_name(name)
    if name_error:
        return _error_response(name_error)
    cleaned_meaning = meaning.strip()
    if not cleaned_meaning:
        return _error_response("Provide a tag name and a meaning.")
    glossary, glossary_error = _read_glossary_or_error()
    if glossary_error is not None:
        return glossary_error
    if inferred:
        if glossary.get("auto_labeling") is not True:
            return _error_response("Automatic labeling is disabled in the private glossary.")
        tags = glossary.get("tags")
        entry = tags.get(cleaned_name) if isinstance(tags, dict) else None
        if isinstance(entry, dict) and entry.get("observed") is True and (existing := (entry.get("meaning") or "").strip()):
            return {"status": "ok", "tag": {"name": cleaned_name, "meaning": existing, "saved": False}}
    args = ["--inferred"] if inferred else []
    response = run(PROJECT_METADATA, "save-tag", *args, "--", cleaned_name, cleaned_meaning,
                   key="tag", expected=dict)
    if response["status"] == "ok" and response["tag"]["saved"]:
        response["reply_to_user"] = f"Saved the meaning for `+{cleaned_name}` — {response['tag']['meaning']}"
    return response


def _read_glossary_or_error(*, include_reply: bool = False) -> tuple[dict | None, dict | None]:
    try:
        return read_glossary(glossary_path()), None
    except (OSError, ValueError):
        return None, _error_response("Could not read the private label glossary.", include_reply=include_reply)


@mcp.tool(name="labels")
def label_choices() -> dict:
    """Read consent and existing label meanings before choosing labels for a new task."""
    glossary, glossary_error = _read_glossary_or_error()
    if glossary_error is not None:
        return glossary_error

    enabled = glossary.get("auto_labeling") is True
    choices = {"status": "ok", "enabled": enabled}
    if enabled:
        for group in ("projects", "tags"):
            entries = glossary.get(group)
            choices[group] = [
                {"name": label, "meaning": entry.get("meaning", "")}
                for label, entry in entries.items()
                if isinstance(entry, dict) and (
                    entry.get("observed") is True
                    or (group == "projects" and has_complete_metadata(entry))
                )
            ] if isinstance(entries, dict) else []
    return choices


def pending_label_selection(labels, no_auto_labels, project=""):
    if no_auto_labels:
        return None
    choices = label_choices()
    if choices.get("status") == "error":
        return choices if (labels or project) else None
    if not choices.get("enabled"):
        return (
            _error_response("Judgment-based labeling is disabled in the private glossary.")
            if labels else None
        )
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
            "details. In labels, pass at most one fitting project and any fitting tags (or [] if none fit)."
        ),
    }


def _resolve_timing_inputs(zone_name: str, *entries: tuple[str, str, time]) -> tuple[list[datetime | None], dict | None]:
    """Validate and resolve supplied date and local time strings before spawning write_task.py."""
    if not any(day or clock for day, clock, _ in entries):
        return [None] * len(entries), None
    resolved = []
    try:
        zone = ZoneInfo(zone_name) if zone_name else None
        now = datetime.now(zone) if zone else None
        for day, clock, default_clock in entries:
            parsed_clock = time.fromisoformat(clock) if clock else default_clock
            if day:
                resolved.append(local_datetime(day, parsed_clock, zone, now))
            else:
                if parsed_clock.tzinfo or parsed_clock.microsecond:
                    raise ValueError("time must be local with whole seconds")
                resolved.append(None)
    except (ValueError, ZoneInfoNotFoundError) as error:
        return [None] * len(entries), _error_response(str(error))
    return resolved, None


def _timing_cli_args(
    entries: tuple[tuple[str, str, str, time], ...],
    timezone_message: str,
    *,
    allow_clear: bool = False,
) -> tuple[list[str], list[str], dict | None]:
    """Normalize and validate date/time inputs and build Taskwarrior CLI timing flags."""
    normalized = tuple((flag, day.strip(), clock.strip(), default) for flag, day, clock, default in entries)
    if allow_clear:
        if not any(day for _, day, _, _ in normalized) or any(
            clock and (not day or is_clear_value(day))
            for _, day, clock, _ in normalized
        ):
            return [], [], _error_response("Provide at least one changed date; a clock time needs a non-clear date.")
    elif any(clock and not day for _, day, clock, _ in normalized):
        return [], [], _error_response("A clock time needs a corresponding date.")
    dated = [
        (day, clock, default)
        for _, day, clock, default in normalized
        if day and not (allow_clear and is_clear_value(day))
    ]
    tz_args = []
    if dated:
        zone, error = _require_timezone(timezone_message)
        if error is not None:
            return [], [], error
        _, error = _resolve_timing_inputs(zone, *dated)
        if error is not None:
            return [], [], error
        tz_args.extend(["--timezone", zone])
    date_args = []
    for flag, day, clock, _ in normalized:
        if day:
            date_args.extend([flag, "clear" if allow_clear and is_clear_value(day) else day])
        if clock:
            date_args.extend([f"{flag}-time", clock])
    return tz_args, date_args, None


def _require_timezone(message: str) -> tuple[str, dict | None]:
    zone = os.environ.get("TASKSCOUT_TIMEZONE")
    if not zone:
        return "", _error_response(message)
    return zone, None


def _require_expected_title(expected_title: str) -> tuple[str, dict | None]:
    cleaned = expected_title.strip()
    if not cleaned:
        return "", _error_response("Provide the expected task title.")
    return cleaned, None


def _validate_title(title: str) -> tuple[str, dict | None]:
    try:
        return validate_write_title(title), None
    except ValueError as error:
        return "", _error_response(str(error))


def _validate_priority(priority: str, *, allow_clear: bool = False) -> tuple[str, dict | None]:
    cleaned = priority.strip()
    if allow_clear and is_clear_value(cleaned):
        return "clear", None
    upper = cleaned.upper()
    if upper in {"H", "M", "L"}:
        return upper, None
    choices = "H, M, L, or 'clear'" if allow_clear else "H, M, or L"
    return "", _error_response(f"Priority must be {choices}.")


def _build_add_args(
    *, no_auto_labels: bool = False, labels: list[str] | None = None,
    project: str = "", priority: str = "", note: str = "", start_now: bool = False,
    extra: tuple[str, ...] | list[str] = (),
) -> tuple[list[str] | None, dict | None]:
    if note and not note.strip():
        return None, _error_response("Provide non-empty note text.")
    if no_auto_labels and labels:
        return None, _error_response("Choose labels or disable automatic labeling.")
    if project:
        project, project_error = validate_project_name(project)
        if project_error:
            return None, _error_response(project_error)
    if priority:
        priority, priority_error = _validate_priority(priority)
        if priority_error is not None:
            return None, priority_error
    if labels:
        cleaned_labels = []
        for raw_label in labels:
            cleaned_label, label_error = validate_label_name(raw_label, "label")
            if label_error:
                return None, _error_response(label_error)
            cleaned_labels.append(cleaned_label)
        labels = cleaned_labels
    if selection := pending_label_selection(labels, no_auto_labels, project):
        return None, selection
    args = ["--no-auto-labels"] if no_auto_labels else []
    if project:
        args.extend(["--project", project])
    if priority:
        args.extend(["--priority", priority])
    if cleaned_note := note.strip():
        args.extend(_option_args("--annotate", cleaned_note))
    if start_now:
        args.append("--start")
    args.extend(extra)
    for label in labels or []:
        args.extend(["--labels", label])
    return args, None


def add_undated(
    title: AddTitle,
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
    project: ExplicitProject = "",
    priority: PriorityChoice = "",
    note: NoteText = "",
    start_now: bool = False,
) -> dict:
    """Add, sync, and verify one undated task or reminder.

    Never create a task from a past-tense completion statement. On needs_labels, retry with identical details and selected labels (or []). Follow with link_dependency if preparing for an existing task.
    """
    cleaned_title, title_error = _validate_title(title)
    if title_error is not None:
        return title_error
    args, error = _build_add_args(
        no_auto_labels=no_auto_labels, labels=labels, project=project, priority=priority,
        note=note, start_now=start_now,
    )
    if error is not None:
        return error
    return run(WRITE, "add", *args, "--", cleaned_title, key="task", expected=dict)


def ensure_rolling_reminder(
    title: str,
    iter: IterationRule,
    first_due_date: str = "",
    first_due_time: str = "",
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
    project: ExplicitProject = "",
    reminder_date: WaitDate = "",
    reminder_time: str = "",
    priority: PriorityChoice = "",
    note: NoteText = "",
    start_now: bool = False,
) -> dict:
    """Ensure a chained rolling reminder (measured from completion, e.g. 'at least every other day' -> iter='P2D')."""
    return ensure_recurring_reminder(
        title, iter, "chained", first_due_date, first_due_time, no_auto_labels, labels, project,
        reminder_date, reminder_time, priority, note, start_now=start_now,
    )


def _validate_iteration_rule(rule: str, zone: ZoneInfo | None = None) -> tuple[datetime | None, dict | None]:
    try:
        return validate_iteration_rule(rule, zone), None
    except (ValueError, ZoneInfoNotFoundError) as error:
        return None, _error_response(str(error))


RECURRENCE_TYPES = ("chained", "fixed", "fixed+")
RECENT_EVENT_CHOICES = ("completed", "started", "added", "updated", "deleted")
CLOSED_STATUS_CHOICES = ("completed", "deleted")


def ensure_recurring_reminder(
    title: str,
    iter: IterationRule,
    recurrence_type: Literal["chained", "fixed", "fixed+"],
    first_due_date: str = "",
    first_due_time: str = "",
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
    project: ExplicitProject = "",
    reminder_date: WaitDate = "",
    reminder_time: str = "",
    priority: PriorityChoice = "",
    note: NoteText = "",
    start_now: bool = False,
) -> dict:
    """Find or create a recurring reminder ('at least every X' -> chained, 'every X' -> fixed, 'skip missed' -> fixed+).

    Existing matching series keep their deadline; conflicts stop before writing. Default 'every <Month>' to the 1st. Use reminder_date when the first occurrence waits before a later first_due_date (first_due_date defaults to reminder_date or today). Leave first_due_time unset unless a clock time is requested. On needs_labels, retry with selected labels or []. For bounded series, state the requested end date after reply_to_user.
    """
    if error := _validate_choice(recurrence_type, RECURRENCE_TYPES, "recurrence_type"):
        return error
    rule = iter.strip()
    due_day, due_clock = first_due_date.strip(), first_due_time.strip()
    wait_day, wait_clock = reminder_date.strip(), reminder_time.strip()
    cutoff, error = _validate_iteration_rule(rule)
    if error is not None:
        return error
    cleaned_title, title_error = _validate_title(title)
    if title_error is not None:
        return title_error
    if wait_clock and not wait_day:
        return _error_response("A clock time needs a corresponding date.")
    zone, error = _require_timezone("TASKSCOUT_TIMEZONE is required for the first deadline.")
    if error is not None:
        return error
    due_date = due_day or wait_day or "today"
    (due_dt, wait_dt), error = _resolve_timing_inputs(
        zone, (due_date, due_clock, time(23, 59, 59)), (wait_day, wait_clock, time.min),
    )
    if error is not None:
        return error
    tz = ZoneInfo(zone)
    if cutoff is not None and "Z" not in rule.upper():
        cutoff, error = _validate_iteration_rule(rule, tz)
        if error is not None:
            return error
    if cutoff is not None and due_dt is not None and cutoff < due_dt:
        return _error_response("The recurrence end date precedes the first deadline.")
    if wait_dt is not None and due_dt is not None and wait_dt > due_dt:
        return _error_response("The initial reminder/wait date cannot be after the first deadline.")
    common_args, error = _build_add_args(
        no_auto_labels=no_auto_labels, labels=labels, project=project, priority=priority,
        note=note, start_now=start_now,
    )
    if error is not None:
        return error
    args = [f"--iter={rule}", "--repeat-type", recurrence_type, "--due", due_date, "--timezone", zone]
    for flag, value in (("--due-time", due_clock), ("--wait", wait_day), ("--wait-time", wait_clock)):
        if value:
            args.extend([flag, value])
    args.extend(common_args)
    response = run(WRITE, "add", *args, "--", cleaned_title, key="task", expected=dict)
    if response["status"] == "ok":
        cadence = {
            "chained": "from completion",
            "fixed": "on the original schedule",
            "fixed+": "on the original schedule, skipping past slots",
        }
        rule = response["task"].get("iter") or response["task"]["recur"]
        _append_reply_suffix(
            response,
            f" Repeats {cadence[recurrence_type]} (`{display_iteration_rule(rule, tz)}`).",
        )
    return response


def change_recurrence_type(
    uuid: UUID, expected_title: str, recurrence_type: Literal["chained", "fixed", "fixed+"],
) -> dict:
    """Change an existing recurring series's type (using verified current UUID and exact stored title; 'I meant fixed' suffices). Preserves interval and deadline; classic-to-iterative conversion may return a new UUID. On error, report without adding."""
    if error := _validate_choice(recurrence_type, RECURRENCE_TYPES, "recurrence_type"):
        return error
    return _title_checked_write("change-recurrence-type", uuid, expected_title, recurrence_type)


def change_recurrence_interval(uuid: UUID, expected_title: str, iter: IterationRule) -> dict:
    """Replace an existing series's native iter rule (setting, extending, or removing bounds; retains interval/bounds unless changed). Uses verified current UUID and exact title; classic conversion may return a new UUID."""
    cleaned_expected, error = _require_expected_title(expected_title)
    if error is not None:
        return error
    rule = iter.strip()
    try:
        zone = configured_timezone()
    except ZoneInfoNotFoundError as error:
        return _error_response(str(error))
    _, error = _validate_iteration_rule(rule, zone)
    if error is not None:
        return error
    return _title_checked_write("change-recurrence-interval", uuid, cleaned_expected, f"--iter={rule}")


def add_with_details(
    title: AddTitle,
    deadline_date: Annotated[str, Field(description="Due date (named weekday verbatim); omit unless a deadline is stated.")] = "",
    deadline_time: LocalTime = "",
    reminder_date: WaitDate = "",
    reminder_time: LocalTime = "",
    prerequisite_uuid: UUID | None = None,
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
    scheduled_date: Annotated[str, Field(description="Planned work date (Taskwarrior scheduled, not wait).")] = "",
    scheduled_time: LocalTime = "",
    project: ExplicitProject = "",
    priority: PriorityChoice = "",
    note: NoteText = "",
    start_now: bool = False,
) -> dict:
    """Add, sync, and verify one new task with due/wait/scheduled timing, priority, note, or prerequisite_uuid.

    deadline_date sets due ('by tonight' -> deadline_date='today'); reminder_date sets wait ('wait until' or 'remind me on DATE' -> omit deadline); scheduled_date sets planned work. Pass dates (today, tomorrow, weekday verbatim, eoy, YYYY-MM-DD) and ask if day or AM/PM is unclear ('Remind me' alone has no date -> use add). On needs_labels, retry with selected labels or []. On timed-write error, report and stop.
    """
    cleaned_title, title_error = _validate_title(title)
    if title_error is not None:
        return title_error
    tz_args, date_args, error = _timing_cli_args(
        (
            ("--due", deadline_date, deadline_time, time(23, 59, 59)),
            ("--wait", reminder_date, reminder_time, time.min),
            ("--scheduled", scheduled_date, scheduled_time, time.min),
        ),
        "TaskScout could not save the timing because its local server time zone is not configured.",
    )
    if error is not None:
        return error
    extra = [*date_args, *(["--depends", str(prerequisite_uuid)] if prerequisite_uuid else [])]
    common_args, error = _build_add_args(
        no_auto_labels=no_auto_labels, labels=labels, project=project, priority=priority,
        note=note, start_now=start_now, extra=extra,
    )
    if error is not None:
        return error
    return run(WRITE, "add", *tz_args, *common_args, "--", cleaned_title, key="task", expected=dict)


def update_timing(
    uuid: UUID,
    expected_title: str,
    deadline_date: Annotated[str, Field(description="Due date or 'clear'.")] = "",
    deadline_time: LocalTime = "",
    reminder_date: Annotated[str, Field(description="Wait date (hides/defers until date) or 'clear'.")] = "",
    reminder_time: LocalTime = "",
    scheduled_date: Annotated[str, Field(description="Planned work date (scheduled) or 'clear'.")] = "",
    scheduled_time: LocalTime = "",
) -> dict:
    """Set or 'clear' timing (deadline_date=due, reminder_date=wait, scheduled_date=scheduled) on one verified ordinary task, passing only changed fields and preserving others."""
    cleaned_expected, error = _require_expected_title(expected_title)
    if error is not None:
        return error
    tz_args, date_args, error = _timing_cli_args(
        (
            ("--due", deadline_date, deadline_time, time(23, 59, 59)),
            ("--wait", reminder_date, reminder_time, time.min),
            ("--scheduled", scheduled_date, scheduled_time, time.min),
        ),
        "TaskScout's local server time zone is not configured.",
        allow_clear=True,
    )
    if error is not None:
        return error
    return run(WRITE, "modify", str(uuid), *_option_args("--expect-title", cleaned_expected), *tz_args, *date_args, key="task", expected=dict)


def _title_checked_write(operation: str, uuid: UUID, expected_title: str, *args: str) -> dict:
    """Run a title-checked Taskwarrior write operation for one verified task."""
    cleaned_expected, error = _require_expected_title(expected_title)
    if error is not None:
        return error
    return run(WRITE, operation, str(uuid), f"--expect-title={cleaned_expected}", *args, key="task", expected=dict)


def _modify_task(uuid: UUID, expected_title: str, *args: str) -> dict:
    """Run a title-checked Taskwarrior modify operation for one verified open task."""
    return _title_checked_write("modify", uuid, expected_title, *args)


def update_project(
    uuid: UUID,
    expected_title: str,
    project: Annotated[str, Field(description="Exact project name, or 'clear'.")],
) -> dict:
    """Set, change, or 'clear' the project on one verified open task (ordinary or iterative). To drop a project from open tasks, query(filter='project:<name>') and clear each."""
    target = project.strip()
    if not target:
        return _error_response("Provide a project name or 'clear'.")
    if is_clear_value(target):
        value = "clear"
    else:
        value, error = validate_project_name(target)
        if error:
            return _error_response(error)
        cleaned_expected, error = _require_expected_title(expected_title)
        if error is not None:
            return error
        _, glossary_error = _read_glossary_or_error()
        if glossary_error is not None:
            return glossary_error
        expected_title = cleaned_expected
    return _modify_task(uuid, expected_title, f"--project={value}")


def update_priority(
    uuid: UUID,
    expected_title: str,
    priority: Annotated[Literal["H", "M", "L", "clear"], Field(description="Priority (H, M, L) or 'clear'.")],
) -> dict:
    """Set, change, or 'clear' priority on one verified open task (ordinary or iterative)."""
    cleaned_priority, error = _validate_priority(priority, allow_clear=True)
    if error is not None:
        return error
    return _modify_task(uuid, expected_title, f"--priority={cleaned_priority}")


def update_tags(
    uuid: UUID, expected_title: str,
    add_tags: Annotated[list[str] | None, Field(description="Tags to add (no '+').")] = None,
    remove_tags: Annotated[list[str] | None, Field(description="Tags to remove (no '-').")] = None,
    clear_tags: Annotated[bool, Field(description="Remove all existing tags before add_tags.")] = False,
) -> dict:
    """Add, remove, or clear tags on one verified open task (ordinary or iterative)."""
    cleaned_add, cleaned_remove, tag_error = validate_tag_updates(add_tags, remove_tags, clear_tags, require_change=True)
    if tag_error:
        return _error_response(tag_error)
    args = (["--clear-tags"] if clear_tags else []) + [a for tag in cleaned_add for a in ("--add-tag", tag)] + [a for tag in cleaned_remove for a in ("--remove-tag", tag)]
    return _modify_task(uuid, expected_title, *args)


def _modify_note(uuid: UUID, expected_title: str, flag: str, note: str, empty_message: str) -> dict:
    cleaned = note.strip()
    return _modify_task(uuid, expected_title, *_option_args(flag, cleaned)) if cleaned else _error_response(empty_message)


@mcp.tool()
def annotate(
    uuid: UUID | None = None, expected_title: str = "",
    note: Annotated[str, Field(min_length=1, description="Note text to add.")] = "",
    targets: list[dict] | None = None,
) -> dict:
    """Add an annotation to one or more verified open tasks (idempotent; preserves existing notes/fields)."""
    if targets is not None:
        return _run_bulk_targets(lambda u, t: _modify_note(u, t, "--annotate", note, "Provide non-empty note text."), targets)
    if uuid is None:
        return _error_response("Provide uuid and expected_title, or targets.")
    return _modify_note(uuid, expected_title, "--annotate", note, "Provide non-empty note text.")


@mcp.tool()
def denotate(
    uuid: UUID | None = None, expected_title: str = "",
    note: Annotated[str, Field(min_length=1, description="Exact note text or unique substring to remove.")] = "",
    targets: list[dict] | None = None,
) -> dict:
    """Remove one matching annotation from one or more verified open tasks."""
    if targets is not None:
        return _run_bulk_targets(lambda u, t: _modify_note(u, t, "--denotate", note, "Provide non-empty note text to remove."), targets)
    if uuid is None:
        return _error_response("Provide uuid and expected_title, or targets.")
    return _modify_note(uuid, expected_title, "--denotate", note, "Provide non-empty note text to remove.")


def _lookup_tasks(title: str, *extra_args: str, ambiguous_message: str) -> dict:
    if error := _validate_phrase(title):
        return error
    result = run(SCRIPTS / "find_open_tasks.py", *extra_args, "--", title, key="tasks", expected=list)
    if len(result.get("tasks", ())) > 1:
        return {
            "status": "ambiguous",
            "candidates": [task["description"] for task in result["tasks"]],
            "matches": result["tasks"],
            "message": ambiguous_message,
        }
    return result


def find_open(title: str) -> dict:
    """Look up an open task (including active recurring occurrences) to get its UUID and fields before writing. For questions about one task use inspect; for topic lists use query. Verify action and dates before acting; ask if ambiguous; a missing match never triggers add."""
    return _lookup_tasks(
        title,
        ambiguous_message="Use the action and any supplied date to narrow the lookup. Ask if the intended record remains unclear.",
    )


def rename_task(uuid: UUID, title: str) -> dict:
    """Rename an open task by its verified UUID, then sync and verify the new title."""
    cleaned_title, error = _validate_title(title)
    if error is not None:
        return error
    return run(WRITE, "modify", str(uuid), f"--title={cleaned_title}", key="task", expected=dict)


def _dependency_write(operation: str, uuid: UUID, prerequisite_uuid: UUID) -> dict:
    if uuid == prerequisite_uuid:
        return _error_response("A task cannot depend on itself.")
    return run(WRITE, operation, str(uuid), str(prerequisite_uuid), key="task", expected=dict)


def link_dependency(uuid: UUID, prerequisite_uuid: UUID) -> dict:
    """Make an existing open task wait on prerequisite_uuid (verified UUIDs; preserves existing links). Link only when one clearly requires the other."""
    return _dependency_write("link-dependency", uuid, prerequisite_uuid)


def unlink_dependency(uuid: UUID, prerequisite_uuid: UUID) -> dict:
    """Remove a prerequisite link from an open task while preserving any other dependencies. Use verified UUIDs."""
    return _dependency_write("unlink-dependency", uuid, prerequisite_uuid)


def complete_task(
    uuid: UUID,
    completed_date: Annotated[
        str,
        Field(description="Optional local date (today, yesterday, or YYYY-MM-DD; past dates stamp 23:59:59 unless completed_time is set; future rejected)."),
    ] = "",
    completed_time: Annotated[
        str,
        Field(description="Optional local completion time in 24-hour HH:MM (defaults to today if completed_date is omitted; future rejected)."),
    ] = "",
) -> dict:
    """Complete a verified open task after matching action/date; reports skipped prior fixed+ occurrences, next occurrence (or series end), and newly unblocked tasks."""
    args = ["done", str(uuid)]
    day = completed_date.strip()
    clock = completed_time.strip()
    if day or clock:
        zone, error = _require_timezone(
            "TaskScout could not save the completion date because its local server time zone is not configured."
        )
        if error is not None:
            return error
        try:
            resolve_completion_date(day, zone, clock)
        except (ValueError, ZoneInfoNotFoundError) as error:
            return _error_response(str(error))
        if day:
            args.extend(["--date", day])
        if clock:
            args.extend(["--time", clock])
        args.extend(["--timezone", zone])
    response = run(WRITE, *args, key="task", expected=dict)
    if response["status"] == "ok" and (task := response.get("task")):
        if (skipped := task.get("skipped_prior_count")) and skipped > 0:
            phrase = " (skipping the prior occurrence)" if skipped == 1 else f" (skipping {skipped} prior occurrences)"
            for key in ("reply_to_user", "reply_to_user_bullet"):
                if isinstance(response.get(key), str) and response[key].endswith("."):
                    response[key] = response[key][:-1] + phrase + "."
        suffix = ""
        if next_occ := task.get("next_occurrence"):
            if due := next_occ.get("due"):
                due_text = due[:-9] if due.endswith("T23:59:59") else due
                suffix = f" Next occurrence due {due_text}."
            elif wait := next_occ.get("wait"):
                suffix = f" Next occurrence deferred until {wait}."
            elif scheduled := next_occ.get("scheduled"):
                suffix = f" Next occurrence scheduled for {scheduled}."
            else:
                suffix = " Next occurrence scheduled."
        elif task.get("series_ended"):
            suffix = " Series complete (no further occurrences)."
        _append_reply_suffix(response, suffix)
    return response


def _run_bulk_targets(action, targets: list[dict]) -> dict:
    """Apply a title-checked write action to one or more {uuid, expected_title} targets."""
    if not targets:
        return _error_response("Provide at least one target with uuid and expected_title.")
    results, bullets, errors = [], [], 0
    for item in targets:
        if not isinstance(item, dict):
            res = _error_response("Each target must be an object with uuid and expected_title.")
        else:
            raw_uuid, expected = item.get("uuid"), item.get("expected_title", "")
            try:
                task_uuid = raw_uuid if isinstance(raw_uuid, UUID) else UUID(str(raw_uuid))
            except (TypeError, ValueError):
                res = _error_response(f"Invalid target UUID: {raw_uuid!r}.")
            else:
                res = action(task_uuid, str(expected))
        results.append(res)
        if res.get("status") != "ok":
            errors += 1
        bullet = res.get("reply_to_user_bullet") or f"- {res.get('reply_to_user') or res.get('message', 'Error.')}"
        bullets.append(bullet)
    reply = "\n".join(bullets)
    if errors < len(results):
        if suggestion := next((res.get("label_suggestion") for res in results if res.get("label_suggestion")), None):
            reply += f"\n\n---\n\n{suggestion}"
        elif prompt := next((res.get("project_definition_prompt") for res in results if res.get("project_definition_prompt")), None):
            if question := prompt.get("question"):
                reply += f"\n\n---\n\n{question}"
    return {
        "status": "error" if errors == len(results) else ("partial" if errors else "ok"),
        "count": len(results),
        "error_count": errors,
        "results": results,
        "reply_to_user": reply,
    }


@mcp.tool(name="start")
def start_task(uuid: UUID | None = None, expected_title: str = "", targets: list[dict] | None = None) -> dict:
    """Mark one or more verified open tasks as started (in progress); preserves an existing start timestamp."""
    if targets is not None:
        return _run_bulk_targets(lambda u, t: _modify_task(u, t, "--start"), targets)
    if uuid is None:
        return _error_response("Provide uuid and expected_title, or targets.")
    return _modify_task(uuid, expected_title, "--start")


@mcp.tool(name="stop")
def stop_task(uuid: UUID | None = None, expected_title: str = "", targets: list[dict] | None = None) -> dict:
    """Clear the start timestamp on one or more verified open tasks (remove from in-progress)."""
    if targets is not None:
        return _run_bulk_targets(lambda u, t: _modify_task(u, t, "--stop"), targets)
    if uuid is None:
        return _error_response("Provide uuid and expected_title, or targets.")
    return _modify_task(uuid, expected_title, "--stop")


@mcp.tool(name="delete")
def delete_task(uuid: UUID | None = None, expected_title: str = "", targets: list[dict] | None = None) -> dict:
    """Delete one or more verified open tasks only on explicit request. For recurring tasks, clarify series vs occurrence first."""
    if targets is not None:
        return _run_bulk_targets(lambda u, t: _title_checked_write("delete", u, t), targets)
    if uuid is None:
        return _error_response("Provide uuid and expected_title, or targets.")
    return _title_checked_write("delete", uuid, expected_title)


def find_closed(title: str, status: Literal["completed", "deleted"]) -> dict:
    """Look up a completed or deleted task only when undoing that change (use find_open for new completion reports); ask if multiple matches remain."""
    if error := _validate_choice(status, CLOSED_STATUS_CHOICES, "status"):
        return error
    return _lookup_tasks(title, "--status", status, ambiguous_message="Use the action and closed date (`end`) to narrow the lookup. Ask if the intended record remains unclear.")


def reopen_task(uuid: UUID, expected_title: str, from_status: Literal["completed", "deleted"] = "completed") -> dict:
    """Undo completion or deletion (from_status='deleted') of an ordinary task. Inspect series before reversing recurring tasks."""
    if error := _validate_choice(from_status, CLOSED_STATUS_CHOICES, "from_status"):
        return error
    return _title_checked_write("reopen", uuid, expected_title, "--from-status", from_status)


def remember_lookup_alias(canonical: str, alias: str) -> dict:
    """Save equivalent action phrases in the private glossary only after the user explicitly approves the alias."""
    target, source = words(canonical), words(alias)
    if not target or not source or source == target:
        return _error_response("Provide two distinct action phrases.")
    glossary, glossary_error = _read_glossary_or_error()
    if glossary_error is not None:
        return glossary_error
    try:
        target, source, already_saved = resolve_alias(glossary, canonical, alias)
    except ValueError as error:
        return _error_response(str(error))
    if already_saved:
        return {"status": "ok", "alias": {"saved": False, "canonical": " ".join(target), "alias": " ".join(source)}}
    return run(SCRIPTS / "lookup_aliases.py", "--", canonical, alias, key="alias", expected=dict)


SETTINGS_ACTIONS = (
    "get_settings",
    "set_wip_limit",
    "set_date_format",
    "set_time_format",
    "pending_project_metadata",
    "save_project_metadata",
    "delete_project_metadata",
    "snooze_project_metadata",
    "confirm_project_closeout",
    "snooze_project_closeout",
    "save_tag_meaning",
    "save_alias",
)


@mcp.tool()
def settings(
    action: Literal[
        "get_settings",
        "set_wip_limit",
        "set_date_format",
        "set_time_format",
        "pending_project_metadata",
        "save_project_metadata",
        "delete_project_metadata",
        "snooze_project_metadata",
        "confirm_project_closeout",
        "snooze_project_closeout",
        "save_tag_meaning",
        "save_alias",
    ],
    name: str = "",
    value: str = "",
    meaning: str = "",
    intention: Literal["", "finite", "perpetual"] = "",
    finish_condition: str = "",
    event: str = "",
    days: PositiveInt | None = None,
    until: str = "",
    review: bool = False,
    inferred: bool = False,
    limit: PositiveInt | Literal["unlimited"] | None = None,
    date_format: Literal["", "iso", "european", "american"] = "",
    time_format: Literal["", "24h", "12h"] = "",
) -> dict:
    """Manage private TaskScout metadata, WIP limit, date/time format, closeouts, tag meanings, and aliases (separate from read-only reports)."""
    if error := _validate_choice(action, SETTINGS_ACTIONS, "action"):
        return error
    if action == "get_settings":
        from task_reports import get_settings
        return get_settings()
    if action == "set_wip_limit":
        if limit is None:
            return _error_response("Provide limit (positive integer or 'unlimited').")
        return set_wip_limit(limit)
    if action == "set_date_format":
        if not date_format:
            return _error_response("Provide date_format ('iso', 'european', or 'american').")
        from task_reports import save_date_format
        return save_date_format(date_format)
    if action == "set_time_format":
        if not time_format:
            return _error_response("Provide time_format ('24h' or '12h').")
        from task_reports import save_time_format
        return save_time_format(time_format)
    if action == "pending_project_metadata":
        return pending_project_metadata(review=review)
    if action == "save_project_metadata":
        return save_project_metadata(name=name, meaning=meaning, intention=intention, finish_condition=finish_condition)
    if action == "delete_project_metadata":
        return delete_project_metadata(name=name)
    if action == "snooze_project_metadata":
        return snooze_project_metadata(name=name, days=days if days is not None else 7)
    if action == "confirm_project_closeout":
        return confirm_project_closeout(name=name, event=event)
    if action == "snooze_project_closeout":
        return snooze_project_closeout(name=name, event=event, days=days, until_date=until)
    if action == "save_tag_meaning":
        return save_tag_meaning(name=name, meaning=meaning, inferred=inferred)
    return remember_lookup_alias(canonical=name, alias=value)


@mcp.tool(name="add")
def add_task(
    title: AddTitle = "",
    due_date: str = "",
    due_time: str = "",
    scheduled_date: str = "",
    scheduled_time: str = "",
    wait_date: WaitDate = "",
    wait_time: str = "",
    iter: str = "",
    recurrence_type: Literal["", "chained", "fixed", "fixed+"] = "",
    no_auto_labels: bool = False,
    labels: LabelNames | None = None,
    project: ExplicitProject = "",
    priority: Literal["", "H", "M", "L", "clear"] = "",
    note: NoteText = "",
    prerequisite_uuid: UUID | None = None,
    start_now: bool = False,
    targets: list[dict] | None = None,
    replace_text: str = "",
    with_text: str = "",
    add_tags: list[str] | None = None,
    remove_tags: list[str] | None = None,
    clear_tags: bool = False,
    clear_dependencies: bool = False,
) -> dict:
    """Add a task or duplicate verified targets (pass targets=[{uuid, expected_title}] to clone tasks with optional replace_text/with_text, tag/field overrides, and intra-group dependency remapping or clear_dependencies=true). Map deadlines to due_date/due_time, DATED reminders/deferrals to wait_date/wait_time, planned work to scheduled_date/scheduled_time, and recurrence to iter. Leave ALL timing fields empty for undated requests. Pass local times in 24-hour HH:MM."""
    if targets is not None:
        return _duplicate_targets(
            targets,
            title=title,
            replace_text=replace_text,
            with_text=with_text,
            project=project,
            priority=priority,
            add_tags=add_tags,
            remove_tags=remove_tags,
            clear_tags=clear_tags,
            due_date=due_date,
            due_time=due_time,
            scheduled_date=scheduled_date,
            scheduled_time=scheduled_time,
            wait_date=wait_date,
            wait_time=wait_time,
            note=note,
            prerequisite_uuid=prerequisite_uuid,
            start_now=start_now,
            clear_dependencies=clear_dependencies,
            iter=iter,
            recurrence_type=recurrence_type,
            no_auto_labels=no_auto_labels,
            labels=labels,
        )
    if replace_text or with_text or add_tags or remove_tags or clear_tags or clear_dependencies:
        return _error_response("replace_text, with_text, tag-edit options, and clear_dependencies require targets on add.")
    if iter.strip():
        return ensure_recurring_reminder(
            title=title, iter=iter, recurrence_type=recurrence_type or "chained",
            first_due_date=due_date, first_due_time=due_time, no_auto_labels=no_auto_labels,
            labels=labels, project=project, reminder_date=wait_date, reminder_time=wait_time,
            priority=priority, note=note, start_now=start_now,
        )
    if any(v.strip() for v in (due_date, due_time, scheduled_date, scheduled_time, wait_date, wait_time)) or prerequisite_uuid is not None:
        return add_with_details(
            title=title, deadline_date=due_date, deadline_time=due_time,
            scheduled_date=scheduled_date, scheduled_time=scheduled_time,
            reminder_date=wait_date, reminder_time=wait_time,
            no_auto_labels=no_auto_labels, labels=labels, project=project, priority=priority,
            note=note, prerequisite_uuid=prerequisite_uuid, start_now=start_now,
        )
    return add_undated(
        title=title, no_auto_labels=no_auto_labels, labels=labels, project=project,
        priority=priority, note=note, start_now=start_now,
    )


def _parse_targets(targets: list[dict], *, require_expected_title: bool = False) -> tuple[list[dict] | None, dict | None]:
    """Validate a non-empty list of {uuid, expected_title} targets upfront."""
    if not targets:
        return None, _error_response("Provide at least one target with uuid and expected_title.")
    parsed, seen = [], set()
    for item in targets:
        if not isinstance(item, dict):
            return None, _error_response("Each target must be an object with uuid and expected_title.")
        raw_uuid, expected = item.get("uuid"), item.get("expected_title", "")
        try:
            task_uuid = str(raw_uuid if isinstance(raw_uuid, UUID) else UUID(str(raw_uuid)))
        except (TypeError, ValueError):
            return None, _error_response(f"Invalid target UUID: {raw_uuid!r}.")
        if task_uuid in seen:
            return None, _error_response(f"Duplicate target UUID: {task_uuid}.")
        cleaned_expected = str(expected).strip()
        if require_expected_title and not cleaned_expected:
            return None, _error_response("Provide uuid and expected_title for every target.")
        seen.add(task_uuid)
        parsed.append({"uuid": task_uuid, "expected_title": cleaned_expected})
    return parsed, None


def _duplicate_targets(
    targets: list[dict],
    *,
    title: str = "",
    replace_text: str = "",
    with_text: str = "",
    project: str = "",
    priority: str = "",
    add_tags: list[str] | None = None,
    remove_tags: list[str] | None = None,
    clear_tags: bool = False,
    due_date: str = "",
    due_time: str = "",
    scheduled_date: str = "",
    scheduled_time: str = "",
    wait_date: str = "",
    wait_time: str = "",
    note: str = "",
    prerequisite_uuid: UUID | None = None,
    start_now: bool = False,
    clear_dependencies: bool = False,
    iter: str = "",
    recurrence_type: str = "",
    no_auto_labels: bool = False,
    labels: list[str] | None = None,
) -> dict:
    """Duplicate one or more verified tasks in a single synced batch."""
    parsed_targets, error = _parse_targets(targets, require_expected_title=True)
    if error is not None:
        return error
    if iter.strip() or recurrence_type:
        return _error_response("Cannot duplicate into a recurring series; pass iter on a new add instead.")
    if labels or no_auto_labels:
        return _error_response("Use project, add_tags, remove_tags, or clear_tags instead of labels when duplicating targets.")
    if clear_dependencies and prerequisite_uuid is not None:
        return _error_response("clear_dependencies cannot be combined with prerequisite_uuid.")
    if title.strip() and len(parsed_targets) > 1:
        return _error_response("Provide title only when duplicating one target; use replace_text for multiple targets.")
    if note and not note.strip():
        return _error_response("Provide non-empty note text.")
    field_args, _, error = _prepare_standard_modify_args(
        title=title, replace_text=replace_text, with_text=with_text,
        project=project, priority=priority,
        add_tags=add_tags, remove_tags=remove_tags, clear_tags=clear_tags,
        due_date=due_date, due_time=due_time,
        scheduled_date=scheduled_date, scheduled_time=scheduled_time,
        wait_date=wait_date, wait_time=wait_time,
    )
    if error is not None:
        return error
    args = ["--targets-json", json.dumps(parsed_targets), *field_args]
    if clear_dependencies:
        args.append("--clear-dependencies")
    if prerequisite_uuid is not None:
        args.extend(["--depends", str(prerequisite_uuid)])
    if start_now:
        args.append("--start")
    if cleaned_note := note.strip():
        args.extend(_option_args("--annotate", cleaned_note))
    response = run(WRITE, "duplicate", *args, key="duplicate", expected=dict)
    if response["status"] != "ok":
        return response
    dup = response.pop("duplicate")
    result = {
        "status": "ok",
        "count": dup["count"],
        "tasks": dup["tasks"],
        "reply_to_user": dup["reply_to_user"],
    }
    if dup["count"] == 1:
        result["task"] = dup["tasks"][0]
    return result


def _prepare_standard_modify_args(
    *,
    title: str = "",
    replace_text: str = "",
    with_text: str = "",
    project: str = "",
    priority: str = "",
    add_tags: list[str] | None = None,
    remove_tags: list[str] | None = None,
    clear_tags: bool = False,
    due_date: str = "",
    due_time: str = "",
    scheduled_date: str = "",
    scheduled_time: str = "",
    wait_date: str = "",
    wait_time: str = "",
) -> tuple[list[str], bool, dict | None]:
    """Validate combinable modify fields once and return (cli_args, requires_expected_title, error)."""
    args = []
    if replace_text and title.strip():
        return [], False, _error_response("Provide either title or replace_text, not both.")
    if with_text and not replace_text:
        return [], False, _error_response("Provide replace_text when passing with_text.")
    if replace_text:
        if any(ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f for ch in replace_text + with_text):
            return [], False, _error_response("Title must be a nonempty single line.")
        args.extend(_option_args("--replace-text", replace_text))
        if with_text:
            args.extend(_option_args("--with-text", with_text))
    if title.strip():
        cleaned_title, error = _validate_title(title)
        if error is not None:
            return [], False, error
        args.append(f"--title={cleaned_title}")
    has_timing = any(v.strip() for v in (due_date, due_time, scheduled_date, scheduled_time, wait_date, wait_time))
    if has_timing:
        tz_args, date_args, error = _timing_cli_args(
            (
                ("--due", due_date, due_time, time(23, 59, 59)),
                ("--wait", wait_date, wait_time, time.min),
                ("--scheduled", scheduled_date, scheduled_time, time.min),
            ),
            "TaskScout's local server time zone is not configured.",
            allow_clear=True,
        )
        if error is not None:
            return [], False, error
        args.extend([*tz_args, *date_args])
    has_project = bool(project.strip())
    if has_project:
        target_project = project.strip()
        if is_clear_value(target_project):
            args.append("--project=clear")
        else:
            cleaned_project, error = validate_project_name(target_project)
            if error:
                return [], False, _error_response(error)
            _, glossary_error = _read_glossary_or_error()
            if glossary_error is not None:
                return [], False, glossary_error
            args.append(f"--project={cleaned_project}")
    has_priority = bool(priority)
    if has_priority:
        cleaned_priority, error = _validate_priority(priority, allow_clear=True)
        if error is not None:
            return [], False, error
        args.append(f"--priority={cleaned_priority}")
    has_tags = bool(add_tags or remove_tags or clear_tags)
    if has_tags:
        cleaned_add, cleaned_remove, tag_error = validate_tag_updates(
            add_tags, remove_tags, clear_tags, require_change=True,
        )
        if tag_error:
            return [], False, _error_response(tag_error)
        if clear_tags:
            args.append("--clear-tags")
        args.extend(arg for tag in cleaned_add for arg in ("--add-tag", tag))
        args.extend(arg for tag in cleaned_remove for arg in ("--remove-tag", tag))
    requires_expected = has_timing or has_project or has_priority or has_tags or bool(replace_text)
    return args, requires_expected, None


@mcp.tool(name="modify")
def modify_task(
    uuid: UUID | None = None,
    expected_title: str = "",
    title: str = "",
    replace_text: str = "",
    with_text: str = "",
    project: str = "",
    priority: Literal["", "H", "M", "L", "clear"] = "",
    add_tags: list[str] | None = None,
    remove_tags: list[str] | None = None,
    clear_tags: bool = False,
    due_date: str = "",
    due_time: str = "",
    scheduled_date: str = "",
    scheduled_time: str = "",
    wait_date: str = "",
    wait_time: str = "",
    add_prerequisite: UUID | None = None,
    remove_prerequisite: UUID | None = None,
    iter: str = "",
    recurrence_type: Literal["", "chained", "fixed", "fixed+"] = "",
    completed: bool = False,
    completed_date: str = "",
    completed_time: str = "",
    reopen_from: Literal["", "completed", "deleted"] = "",
    targets: list[dict] | None = None,
) -> dict:
    """Modify fields (combinable in one call, including title replace_text/with_text), reschedule, re-link, adjust recurrence, rename, complete, or reopen one or more verified tasks (pass uuid or targets). Look up UUIDs with query first."""
    if targets is not None and uuid is not None:
        return _error_response("Provide either uuid or targets, not both.")
    if targets is None and uuid is None:
        return _error_response("Provide uuid and expected_title, or targets.")
    if (completed_date.strip() or completed_time.strip()) and not completed:
        return _error_response("Set completed=true when providing completed_date or completed_time.")
    has_standard = bool(
        title.strip() or replace_text or with_text or project.strip() or priority
        or add_tags or remove_tags or clear_tags
        or any(v.strip() for v in (due_date, due_time, scheduled_date, scheduled_time, wait_date, wait_time))
    )
    active = [
        name for name, enabled in (
            ("completed", completed),
            ("reopen", bool(reopen_from)),
            ("add_prerequisite", add_prerequisite is not None),
            ("remove_prerequisite", remove_prerequisite is not None),
            ("iter", bool(iter.strip())),
            ("recurrence_type", bool(recurrence_type)),
            ("fields", has_standard),
        )
        if enabled
    ]
    if len(active) > 1:
        return _error_response(
            "Combine only standard field edits (title, timing, project, priority, tags) in one modify call; "
            "run completion, reopen, dependency, or recurrence changes separately."
        )
    if not active:
        return _error_response(
            "Provide a modification field (title, timing, project, priority, tags, dependency, recurrence, completed, or reopen_from)."
        )
    mode = active[0]
    if mode == "completed":
        action = lambda u, _t: complete_task(uuid=u, completed_date=completed_date, completed_time=completed_time)
    elif mode == "reopen":
        action = lambda u, t: reopen_task(uuid=u, expected_title=t, from_status=reopen_from)
    elif mode == "add_prerequisite":
        action = lambda u, _t: link_dependency(uuid=u, prerequisite_uuid=add_prerequisite)
    elif mode == "remove_prerequisite":
        action = lambda u, _t: unlink_dependency(uuid=u, prerequisite_uuid=remove_prerequisite)
    elif mode == "iter":
        action = lambda u, t: change_recurrence_interval(uuid=u, expected_title=t, iter=iter)
    elif mode == "recurrence_type":
        action = lambda u, t: change_recurrence_type(uuid=u, expected_title=t, recurrence_type=recurrence_type)
    else:
        field_args, requires_expected, error = _prepare_standard_modify_args(
            title=title, replace_text=replace_text, with_text=with_text,
            project=project, priority=priority,
            add_tags=add_tags, remove_tags=remove_tags, clear_tags=clear_tags,
            due_date=due_date, due_time=due_time,
            scheduled_date=scheduled_date, scheduled_time=scheduled_time,
            wait_date=wait_date, wait_time=wait_time,
        )
        if error is not None:
            return error

        def action(u: UUID, t: str) -> dict:
            if requires_expected:
                cleaned_expected, err = _require_expected_title(t)
                if err is not None:
                    return err
                expect_args = _option_args("--expect-title", cleaned_expected)
            elif cleaned := t.strip():
                expect_args = _option_args("--expect-title", cleaned)
            else:
                expect_args = []
            return run(WRITE, "modify", str(u), *expect_args, *field_args, key="task", expected=dict)

    if targets is not None:
        return _run_bulk_targets(action, targets)
    return action(uuid, expected_title)


@mcp.tool(name="diagnostics")
def diagnostics_tool(
    include_tasks: bool = False,
    redact_titles: bool = True,
    task_uuids: list[UUID] | None = None,
    conversation_excerpt: str = "",
    max_tasks: int = 20,
    note: str = "",
) -> dict:
    """Generate a preview-only, privacy-respecting diagnostic bundle for the user to review before sharing (never sent automatically)."""
    from diagnostics import build_diagnostics
    try:
        return build_diagnostics(
            include_tasks=include_tasks,
            redact_titles=redact_titles,
            task_uuids=[str(u) for u in task_uuids] if task_uuids else None,
            conversation_excerpt=conversation_excerpt,
            max_tasks=max_tasks,
            note=note,
        )
    except ValueError as err:
        return _error_response(str(err))


def _is_loopback_host(host: str) -> bool:
    """Return whether host binds strictly to a loopback interface."""
    normalized = host.strip().lower().strip("[]")
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the TaskScout MCP server.")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport to serve (default: stdio).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Loopback host for streamable-http (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="TCP port for streamable-http (default: 8765).",
    )
    args = parser.parse_args(argv)
    if args.transport == "streamable-http":
        if not _is_loopback_host(args.host):
            parser.error(
                "Self-hosted streamable-http must bind to a loopback host (127.0.0.1, ::1, or localhost). "
                "Place an authenticated HTTPS bridge in front of it for remote access."
            )
        if not 1 <= args.port <= 65535:
            parser.error("--port must be between 1 and 65535.")
    return args


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    if args.transport == "streamable-http":
        mcp.settings.host = args.host
        mcp.settings.port = args.port
        mcp.run(transport="streamable-http")
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
