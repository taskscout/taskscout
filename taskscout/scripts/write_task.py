#!/usr/bin/env python3
"""Write an ordinary Taskwarrior task, sync, and verify its stored fields."""

import argparse
from collections import Counter
from datetime import datetime, time, timedelta
from contextlib import ExitStack, contextmanager
import fcntl
import json
import os
import re
import subprocess
import sys
from uuid import UUID, uuid5
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lookup_aliases import (
    LABEL_PATTERN, alias_key, alias_map, defined_projects, glossary_path, is_clear_value,
    read_glossary, task_error_detail, validate_project_name, validate_tag_updates, words,
)
from task_dates import (
    DAY_HELP, configured_timezone, confirmation, display_iteration_rule, escape_markdown,
    local_datetime, parse_task_timestamp, resolve_completion_date, task_timestamp,
    task_title_in_prose, validate_iteration_rule, verified_timing,
)
from task_titles import validate_write_title

TASK = "task"
OPEN = {"pending", "waiting", "iterative"}


def _task_detail(result, fallback="Taskwarrior command failed."):
    """Extract clean Taskwarrior error text without config-override chatter."""
    return task_error_detail(result.stderr, result.stdout, fallback)


def task(*args, capture=False, input_data=None):
    result = subprocess.run(
        [TASK, "rc.json.array=on", "rc.context=none", "rc.color=off", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        input=input_data,
        timeout=30,
    )
    return result


def run_checked(*args, fallback="Taskwarrior command failed."):
    result = task(*args, capture=True)
    if result.returncode:
        raise ValueError(_task_detail(result, fallback))
    return result


def export(*filters):
    result = run_checked(*filters, "export", fallback="Taskwarrior export failed.")
    return json.loads(result.stdout)


def _uuid_or_filter(uuids):
    """Return Taskwarrior OR-filter tokens matching any of the supplied UUIDs."""
    tokens = [token for uid in uuids for token in ("or", f"uuid:{uid}")][1:]
    return ["(", *tokens, ")"]


def record(task_uuid):
    matches = export(task_uuid)
    if len(matches) != 1:
        raise ValueError(f"Expected one task for UUID {task_uuid}.")
    return matches[0]


def _sync_after_writes(write_error=None):
    """Run Taskwarrior sync and surface any write and/or sync failure."""
    sync_result = task("sync", capture=True)
    if sync_result.returncode:
        sync_error = _task_detail(sync_result, "Taskwarrior sync failed.")
        raise ValueError(f"{write_error}\n{sync_error}" if write_error else sync_error)


@contextmanager
def _batched_sync(enabled):
    """Defer Taskwarrior sync until a multi-step local write sequence finishes."""
    if not enabled:
        yield
        return
    write_error = None
    try:
        yield
    except Exception as error:
        write_error = str(error)
        raise
    finally:
        _sync_after_writes(write_error)


def write(*args, input_data=None, sync=True):
    write_error = None
    try:
        result = task("rc.confirmation=off", "rc.verbose=new-uuid,footnote", *args, capture=True, input_data=input_data)
        if result.returncode:
            write_error = _task_detail(result)
    finally:
        if sync:
            _sync_after_writes(write_error)
    if write_error:
        raise ValueError(write_error)
    return result


def initial_iteration_wait(due, interval, zone):
    """Seed the wait using the next native fixed slot's wall-clock spacing."""
    # Bounds limit the series, not the spacing between its occurrences.
    rule = ";".join(part for part in interval.split(";")
                    if not re.match(r"(?:UNTIL|COUNT)=", part, flags=re.IGNORECASE))
    if "=" not in rule:
        rule = re.sub(r"\s+(?:until .+|\w+ times?)$", "", rule, flags=re.IGNORECASE)
    with TemporaryDirectory(prefix="taskscout-interval-") as directory:
        root = Path(directory)
        data = root / "data"
        data.mkdir()
        rc = root / "taskrc"
        rc.write_text(f"data.location={data}\nhooks=off\nconfirmation=off\n")
        env = dict(os.environ, TASKRC=str(rc), TASKDATA=str(data))
        if zone:
            env["TZ"] = zone.key

        def probe(*args):
            return subprocess.run([TASK, "rc.json.array=on", "rc.context=none", "rc.color=off", *args],
                                  env=env, capture_output=True, text=True, check=True, timeout=30).stdout

        probe("add", f"due:{due}", f"iter:{rule}", "iter_type:fixed", "--", "Interval probe")
        first, = json.loads(probe("export"))
        probe(first["uuid"], "done")
        successors = json.loads(probe("status:iterative", "export"))
    if len(successors) != 1:
        raise ValueError("Could not determine the native recurrence interval for the initial wait date.")
    first_due = parse_task_timestamp(due, zone)
    next_due = parse_task_timestamp(successors[0]["due"], zone)
    spacing = next_due.replace(tzinfo=None) - first_due.replace(tzinfo=None)
    initial = first_due.replace(tzinfo=None) - spacing + timedelta(seconds=1)
    return task_timestamp(initial.replace(tzinfo=zone) if zone else initial.astimezone())


def fields(row, expected):
    for key, value in expected.items():
        actual = row.get(key)
        if key in {"depends", "tags"}:
            if set(actual or ()) != set(value):
                return False
        elif value == "":
            if actual not in (None, ""):
                return False
        elif actual != value:
            return False
    return True


def _preserved_fields(before, exclude):
    """Return the subset of task fields that should remain unchanged after a write."""
    return {key: value for key, value in before.items() if key not in exclude}


def _verify_preserved(before, row, *exclude):
    """Verify that fields outside expected mutation scope survived sync intact."""
    preserved = _preserved_fields(before, {"id", "urgency", "modified", *exclude})
    return fields(row, preserved)


def legacy_day_count(interval):
    """Recognize the day intervals written by older TaskScout versions."""
    if interval in {"daily", "weekly", "biweekly", "fortnight"}:
        return {"daily": 1, "weekly": 7, "biweekly": 14, "fortnight": 14}[interval]
    if match := re.fullmatch(r"P([1-9][0-9]*)D|([1-9][0-9]*)d", interval or ""):
        return int(match[1] or match[2])
    if match := re.fullmatch(r"P([1-9][0-9]*)W", interval or ""):
        return 7 * int(match[1])
    return None


def matching_interval(stored, requested):
    if stored == requested:
        return True
    count = legacy_day_count(stored)
    return count is not None and count == legacy_day_count(requested)


def validate_iteration_change(before, interval):
    """Check interval syntax and anchor order before modifying an iterative task in Taskwarrior 3.6."""
    cutoff = validate_iteration_rule(interval, configured_timezone("TASKSCOUT_TIMEZONE", "TZ"))
    if cutoff is not None:
        anchor = next((before[key] for key in ("due", "scheduled", "wait") if before.get(key)), None)
        if anchor and cutoff < parse_task_timestamp(anchor):
            raise ValueError("The recurrence end date precedes the current occurrence.")


def classic_to_iterative(before, recurrence_type, *, interval=None):
    template_uuid = before.get("parent", before["uuid"])
    replacement_uuid = str(uuid5(UUID(template_uuid), "taskscout-iterative-replacement"))
    rows = export(
        "(", "+PENDING", "or", "+WAITING", "or", f"uuid:{template_uuid}", "or", f"uuid:{replacement_uuid}", ")",
    )
    template = next((row for row in rows if row["uuid"] == template_uuid), None)
    if not template or template["status"] not in {"recurring", "deleted"} or template.get("rtype", "periodic") != "periodic":
        raise ValueError("The selected task does not belong to a classic fixed series.")
    explicit_interval = interval is not None
    if interval is None:
        if template.get("until"):
            raise ValueError("The classic series has an end date. Supply an explicit bounded iter rule with change-recurrence-interval before changing its type.")
        interval = template["recur"]
    children = [row for row in rows if row.get("parent") == template_uuid and row["status"] in OPEN]
    replacements = [row for row in rows if row["uuid"] == replacement_uuid]
    retired = {template_uuid, *(row["uuid"] for row in children)}
    if any(retired.intersection(row.get("depends", ())) for row in rows if row["status"] in OPEN):
        raise ValueError("This series has open dependents. Resolve their task links before converting it.")

    expected = {"status": "iterative", "iter": interval, "iter_type": recurrence_type}
    if replacements:
        replacement = replacements[0]
        if replacement["description"] != before["description"] or not fields(replacement, expected):
            raise ValueError("The existing replacement differs from the requested conversion.")
    else:
        if not children or template["status"] != "recurring":
            raise ValueError("Could not identify the current occurrence of the classic series.")
        current = min(children, key=lambda row: row["due"])
        if explicit_interval:
            validate_iteration_change(current, interval)
        # Generated future occurrences can carry edits of their own. Avoid dropping them.
        occurrence_fields = {"uuid", "id", "urgency", "entry", "modified", "due", "wait",
                             "scheduled", "imask", "status"}
        current_details = {key: value for key, value in current.items() if key not in occurrence_fields}
        if any({key: value for key, value in row.items() if key not in occurrence_fields} != current_details
               for row in children):
            raise ValueError("Open occurrences have different task details. Inspect them before converting.")
        recurrence_fields = {"id", "urgency", "modified", "recur", "rtype", "parent", "imask", "mask"}
        clone = {key: value for key, value in current.items() if key not in recurrence_fields}
        # Classic until bounds the series. In iterative recurrence, until expires an individual task.
        if template.get("until") and current.get("until") == template["until"]:
            clone.pop("until", None)
        if "wait" not in clone and clone.get("due"):
            zone = configured_timezone("TASKSCOUT_TIMEZONE", "TZ")
            clone["wait"] = initial_iteration_wait(clone["due"], interval, zone)
        clone.update(expected, uuid=replacement_uuid, iter_count=1)
        write("rc.recurrence.confirmation=0", "import", "-", input_data=json.dumps([clone])).check_returncode()
        replacement = record(replacement_uuid)
        if not fields(replacement, clone) or replacement.get("recur") or replacement.get("parent"):
            raise ValueError("Could not verify the replacement. The classic series was kept.")

    if template["status"] == "recurring":
        write("rc.recurrence.confirmation=0", template_uuid, "delete").check_returncode()
        if record(template_uuid)["status"] != "deleted":
            raise ValueError("The replacement exists, but the classic template could not be retired.")
    for child in export("parent:" + template_uuid):
        if child["status"] in OPEN:
            write("rc.recurrence.confirmation=0", child["uuid"], "delete").check_returncode()
    if any(row["status"] in OPEN for row in export("parent:" + template_uuid)):
        raise ValueError("The replacement exists, but some classic occurrences are still open.")
    return record(replacement_uuid)


def selected_labels(rows, requested, glossary=None):
    """Split judge-selected labels into existing/defined projects, observed tags, and unseen names."""
    invalid = [tag for tag in requested if not LABEL_PATTERN.fullmatch(tag)]
    if invalid:
        raise ValueError("Invalid label name(s): " + ", ".join(invalid) + ".")
    projects_known = {
        row.get("project") for row in rows if row.get("status") != "deleted"
    } - {None, ""}
    if glossary:
        projects_known |= defined_projects(glossary)
    tags_known = {tag for row in rows if row.get("status") != "deleted" for tag in row.get("tags", ())}
    projects, tags, unseen = [], [], []
    for name in sorted(set(requested)):
        if name in projects_known:
            projects.append(name)
        elif name in tags_known:
            tags.append(name)
        else:
            unseen.append(name)
    return projects, tags, unseen


def _require_known_project(name, glossary, rows=None):
    if not name or not glossary or glossary.get("auto_labeling") is not True or name in defined_projects(glossary):
        return
    source = export("project.is:" + name, "-DELETED") if rows is None else rows
    if any(row.get("project") == name and row.get("status") != "deleted" for row in source):
        return
    raise ValueError(
        f"Project {name!r} is not used by any non-deleted task or defined in metadata yet. "
        "Ask the user for its meaning and intention (finite with finish condition, or perpetual), "
        "call save_project_metadata for that exact full project name, and retry."
    )


def task_notes(row):
    return [item.get("description", "") for item in row.get("annotations", ()) if isinstance(item, dict)]


def _resolve_denotate_note(before_notes, denotate_note):
    """Return the unique annotation text matching denotate_note, or raise ValueError."""
    exact = [text for text in before_notes if text == denotate_note]
    if exact:
        return exact[0]
    matches = [text for text in before_notes if denotate_note.casefold() in text.casefold()]
    if not matches:
        raise ValueError("No matching annotation found on this task.")
    if len(set(matches)) > 1:
        raise ValueError("Multiple annotations match; pass a more specific phrase.")
    return matches[0]


def _find_iterative_successor(prior_iterative, description):
    """Return the newly spawned iterative occurrence matching a completed task, if any."""
    return next(
        (
            item for item in export("status:iterative")
            if item["uuid"] not in prior_iterative and item["description"] == description
        ),
        None,
    )


def print_verified(
    row, action, zone=None, *, date_only=(), explicit_due_time=False,
    show_project=False, show_priority=False, show_tags=False, extra_labels=(),
):
    timing = verified_timing(row, zone)
    effective_date_only = set(date_only)
    if (
        not explicit_due_time
        and (due_local := timing.get("due_local"))
        and datetime.fromisoformat(due_local).time() == time(23, 59, 59)
    ):
        effective_date_only.add("due_local")
    labels = list(extra_labels)
    include_present = action in {"Added", "Found existing task"}
    for show, key, formatter in (
        (show_project, "project", lambda value: f"`{value}`"),
        (show_tags, "tags", lambda tags: " ".join(f"`+{tag}`" for tag in tags)),
        (show_priority, "priority", str),
    ):
        if value := row.get(key):
            if include_present or show:
                labels.append(f"{key}: {formatter(value)}")
        elif show:
            labels.append(f"{key}: cleared")
    message = confirmation(action, row["description"], timing, date_only=effective_date_only, labels=labels)
    if row.get("unblocked"):
        unblocked = ", ".join(task_title_in_prose(title) for title in row["unblocked"])
        message += f" Newly unblocked {unblocked}."
    print(json.dumps({
        **row,
        **timing,
        "confirmation": message,
    }, ensure_ascii=False))


def _print_existing_match(row, action, zone, *, annotate_note=None, date_only=(), explicit_due_time=False):
    extra = [f"note: {escape_markdown(annotate_note)}"] if annotate_note is not None else ()
    print_verified(
        {**row, "created": False}, action, zone,
        date_only=date_only, explicit_due_time=explicit_due_time, extra_labels=extra,
    )


def _print_row_confirmation(row, message):
    """Print verified task fields with a custom Markdown confirmation sentence."""
    print(json.dumps({**row, "confirmation": message}, ensure_ascii=False))


def main(stack):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    add = commands.add_parser("add")
    add.add_argument("title")
    interval_options = add.add_mutually_exclusive_group()
    interval_options.add_argument("--iter", help="Native Taskwarrior iteration rule (prefer ISO 8601 durations)")
    interval_options.add_argument("--repeat-days", type=int, help="Legacy recurrence interval in days")
    add.add_argument("--repeat-type", choices=("chained", "fixed", "fixed+"), default="chained")
    add.add_argument("--no-auto-labels", action="store_true", help="skip judgment-based labeling for this task")
    add.add_argument("--labels", action="append", default=[], metavar="LABEL",
                     help="judgment-selected project name or tag, repeatable")
    add.add_argument("--depends", type=UUID, action="append", default=[], help="verified prerequisite UUID")
    update = commands.add_parser("modify")
    update.add_argument("uuid", type=UUID)
    update.add_argument("--title")
    update.add_argument("--expect-title")
    update.add_argument("--add-tag", action="append", default=[], metavar="TAG",
                        help="tag name to add (without '+'), repeatable")
    update.add_argument("--remove-tag", action="append", default=[], metavar="TAG",
                        help="tag name to remove (without '-'), repeatable")
    update.add_argument("--clear-tags", action="store_true",
                        help="remove all existing tags before applying any --add-tag")
    update.add_argument("--stop", action="store_true",
                        help="clear start time on a started task")
    update.add_argument("--denotate", help="annotation text or unique substring to remove from the task")
    for command in (add, update):
        for field in ("due", "wait", "scheduled"):
            command.add_argument(f"--{field}", help=DAY_HELP)
            command.add_argument(f"--{field}-time", type=time.fromisoformat)
        command.add_argument("--timezone", help="IANA time zone, required with date fields")
        command.add_argument("--project")
        command.add_argument("--priority", help="Taskwarrior priority (H, M, L, or clear on modify)")
        command.add_argument("--start", action="store_true")
        command.add_argument("--annotate", help="annotation text to add to the task")
    correction = commands.add_parser("change-recurrence-type")
    correction.add_argument("uuid", type=UUID)
    correction.add_argument("recurrence_type", choices=("chained", "fixed", "fixed+"))
    correction.add_argument("--expect-title", required=True)
    interval_change = commands.add_parser("change-recurrence-interval")
    interval_change.add_argument("uuid", type=UUID)
    interval_change.add_argument("--iter", required=True)
    interval_change.add_argument("--expect-title", required=True)
    link = commands.add_parser("link-dependency")
    link.add_argument("uuid", type=UUID)
    link.add_argument("prerequisite_uuid", type=UUID)
    unlink = commands.add_parser("unlink-dependency")
    unlink.add_argument("uuid", type=UUID)
    unlink.add_argument("prerequisite_uuid", type=UUID)
    complete = commands.add_parser("done")
    complete.add_argument("uuid", type=UUID)
    complete.add_argument("--date", help="Completion date (today, yesterday, or YYYY-MM-DD)")
    complete.add_argument("--timezone", help="IANA time zone, required with --date")
    reopen = commands.add_parser("reopen")
    reopen.add_argument("uuid", type=UUID)
    reopen.add_argument("--expect-title", required=True)
    reopen.add_argument("--from-status", choices=("completed", "deleted"), default="completed")
    remove = commands.add_parser("delete")
    remove.add_argument("uuid", type=UUID)
    remove.add_argument("--expect-title", required=True)
    args = parser.parse_args()

    expected = {}
    date_only = set()
    if args.operation in ("add", "modify"):
        if args.title is not None:
            args.title = validate_write_title(args.title)
            expected["description"] = args.title
        if args.project is not None:
            cleaned_project = args.project.strip()
            if args.operation == "modify" and is_clear_value(cleaned_project, allow_empty=True):
                expected["project"] = ""
            else:
                cleaned_project, project_error = validate_project_name(args.project)
                if project_error:
                    parser.error("invalid project")
                expected["project"] = cleaned_project
        if args.priority is not None:
            cleaned_priority = args.priority.strip()
            if args.operation == "modify" and is_clear_value(cleaned_priority, allow_empty=True):
                expected["priority"] = ""
            elif cleaned_priority.upper() in {"H", "M", "L"}:
                expected["priority"] = cleaned_priority.upper()
            else:
                parser.error("invalid priority")
    add_tags = []
    remove_tags = []
    has_tag_change = False
    annotate_note = None
    denotate_note = None
    if args.operation in ("add", "modify") and args.annotate is not None:
        annotate_note = args.annotate.strip()
        if not annotate_note:
            parser.error("--annotate requires non-empty text")
    if args.operation == "modify":
        add_tags, remove_tags, tag_error = validate_tag_updates(
            args.add_tag, args.remove_tag, args.clear_tags,
        )
        if tag_error:
            parser.error(tag_error)
        has_tag_change = bool(add_tags or remove_tags or args.clear_tags)
        if args.denotate is not None:
            denotate_note = args.denotate.strip()
            if not denotate_note:
                parser.error("--denotate requires non-empty text")
        if annotate_note is not None and denotate_note is not None:
            parser.error("--annotate cannot be combined with --denotate")
    has_annotation_change = annotate_note is not None or denotate_note is not None

    zone = None
    backdated_day = None
    backdated_end = None
    if args.operation == "done" and args.date:
        zone, backdated_day, backdated_end = resolve_completion_date(args.date, args.timezone)
    if args.operation in ("add", "modify"):
        date_fields = (
            ("due", args.due, args.due_time, time(23, 59, 59)),
            ("wait", args.wait, args.wait_time, time.min),
            ("scheduled", args.scheduled, args.scheduled_time, time.min),
        )
        if args.timezone:
            zone = ZoneInfo(args.timezone)
        now = datetime.now(zone) if zone else None
        for field, day, clock, default in date_fields:
            clear = args.operation == "modify" and day is not None and is_clear_value(day, allow_empty=True)
            if clock is not None and (not day or clear):
                parser.error(f"--{field}-time requires a non-clear --{field}")
            if clear:
                expected[field] = ""
            elif day:
                if zone is None:
                    parser.error(f"--timezone is required with --{field}")
                if clock is None:
                    date_only.add(f"{field}_local")
                expected[field] = task_timestamp(local_datetime(day, clock or default, zone, now))
        if args.operation == "modify":
            if args.start and args.stop:
                parser.error("--start cannot be combined with --stop")
            if not expected and not args.start and not args.stop and not has_tag_change and not has_annotation_change:
                parser.error("specify a field to change or --start/--stop")
            if any(field in expected for field in ("due", "wait", "scheduled")) and not args.expect_title:
                parser.error("--expect-title is required for timing corrections")
        elif args.depends:
            expected["depends"] = list(dict.fromkeys(map(str, args.depends)))

    cadence = {}
    if args.operation == "add":
        interval = args.iter
        if args.repeat_days is not None:
            if args.repeat_days < 1:
                parser.error("--repeat-days requires a positive interval")
            interval = f"P{args.repeat_days}D"
        if interval is not None:
            interval = interval.strip()
            if not interval or "due" not in expected:
                parser.error("--iter requires a nonempty iteration rule and a first deadline")
            cutoff = validate_iteration_rule(interval, zone)
            if cutoff is not None and cutoff < parse_task_timestamp(expected["due"]):
                raise ValueError("The recurrence end date precedes the first deadline.")
            cadence = {"iter": interval, "iter_type": args.repeat_type}
            expected.update(cadence)
    if args.operation == "change-recurrence-interval":
        args.iter = args.iter.strip()
        validate_iteration_rule(args.iter, configured_timezone("TASKSCOUT_TIMEZONE", "TZ"))
    if cadence or args.operation in {"change-recurrence-type", "change-recurrence-interval"}:
        lock_path = glossary_path().with_suffix(".recurrence.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock = stack.enter_context(lock_path.open("a"))
        fcntl.flock(lock, fcntl.LOCK_EX)

    run_checked("sync", fallback="Taskwarrior sync failed.")
    for uuid in expected.get("depends", ()):
        if record(uuid)["status"] not in OPEN:
            raise ValueError(f"Prerequisite {uuid} is not open.")

    if args.operation == "add":
        if args.labels and args.no_auto_labels:
            raise ValueError("Choose labels or disable automatic labeling.")
        glossary = read_glossary(glossary_path()) if (args.labels or ("project" in expected and not args.no_auto_labels)) else None
        if args.labels and glossary.get("auto_labeling") is not True:
            raise ValueError("Judgment-based labeling is disabled in the private glossary.")
        rows = export("(", "+PENDING", "or", "+WAITING", *(["or", "status:recurring"] if cadence else ()), ")")
        if cadence:
            title_words = words(args.title)
            matches = [
                row for row in rows
                if row["status"] in OPEN | {"recurring"} and words(row["description"]) == title_words
            ]
            if matches:
                matching_series = [
                    row for row in matches
                    if (row["status"] == "recurring" and args.repeat_type == "fixed"
                        and matching_interval(row.get("recur"), interval)
                        and row.get("rtype", "periodic") == "periodic" and not row.get("until"))
                    or (row["status"] == "iterative" and row.get("iter_type") == args.repeat_type
                        and matching_interval(row.get("iter"), interval))
                ]
                if len(matching_series) == 1:
                    series = matching_series[0]
                    occurrences = [
                        row for row in matches
                        if row.get("parent") == series["uuid"] and row["status"] in OPEN
                    ]
                    series_members = {series["uuid"], *(row["uuid"] for row in occurrences)}
                else:
                    series_members = set()
                if all(row["uuid"] in series_members for row in matches):
                    current = min(occurrences, key=lambda row: row.get("due", ""), default=series)
                    if annotate_note is not None and annotate_note not in task_notes(current):
                        raise ValueError("An open task already has this title with different or ambiguous fields. Inspect it before retrying.")
                    _print_existing_match(current, "Found existing recurring reminder", zone, annotate_note=annotate_note)
                    return
                raise ValueError("An active task with this title already exists. Inspect it before changing or adding a series.")
        label_rows = rows
        if args.labels:
            known_open = (
                {row.get("project") for row in rows}
                | {tag for row in rows for tag in row.get("tags", ())}
                | defined_projects(glossary)
            ) - {None, ""}
            unseen_in_open = sorted({name for name in args.labels if LABEL_PATTERN.fullmatch(name)} - known_open)
            if unseen_in_open:
                or_terms = []
                for name in unseen_in_open:
                    if or_terms:
                        or_terms.append("or")
                    or_terms.extend([f"project.is:{name}", "or", f"+{name}"])
                label_rows = [*rows, *export("-DELETED", "(", *or_terms, ")")]
            projects, tags, unseen = selected_labels(label_rows, args.labels, glossary=glossary)
            if unseen:
                raise ValueError(
                    "Label(s) never seen before: " + ", ".join(unseen) + ". "
                    "Pass only observed projects/tags or defined projects in `labels` (or `[]`). "
                    "For a new project, ask the user for its meaning and intention "
                    "(finite with finish condition, or perpetual), call save_project_metadata "
                    "for that exact full name, and retry."
                )
            if "project" in expected:
                if projects and projects != [expected["project"]]:
                    raise ValueError("Multiple projects selected. Choose one project label.")
            elif len(projects) > 1:
                raise ValueError("Multiple projects selected. Choose one project label.")
            elif projects:
                expected["project"] = projects[0]
            if tags:
                expected["tags"] = tags
        if not args.no_auto_labels:
            project_name = expected.get("project")
            project_rows = (
                label_rows
                if (args.labels and project_name in args.labels)
                or any(row.get("project") == project_name for row in rows)
                else None
            )
            _require_known_project(project_name, glossary, rows=project_rows)
        open_tasks = [row for row in rows if row["status"] in OPEN]
        existing = [row for row in open_tasks if row["description"].casefold() == args.title.casefold()]
        aliases = alias_map({})
        if not existing and (key := alias_key(words(args.title), aliases)):
            if any(alias_key(words(row["description"]), aliases) == key for row in open_tasks):
                raise ValueError("A matching registration task is already open. Look up the existing task before adding another.")
        if existing:
            existing_notes = task_notes(existing[0]) if len(existing) == 1 else []
            if (
                len(existing) == 1
                and fields(existing[0], expected)
                and (not args.start or existing[0].get("start"))
                and (annotate_note is None or annotate_note in existing_notes)
            ):
                _print_existing_match(
                    existing[0], "Found existing task", zone,
                    annotate_note=annotate_note, date_only=date_only, explicit_due_time=args.due_time is not None,
                )
                return
            raise ValueError("An open task already has this title with different or ambiguous fields. Inspect it before retrying.")
        if cadence:
            if "wait" not in expected:
                expected["wait"] = initial_iteration_wait(expected["due"], interval, zone)
            elif expected["wait"] > expected["due"]:
                raise ValueError("The initial reminder/wait date cannot be after the first deadline.")
        modifiers = [f"{key}:{expected[key]}" for key in ("project", "due", "wait", "scheduled", "priority") if key in expected]
        modifiers.extend(f"{key}:{value}" for key, value in cadence.items())
        modifiers.extend(f"+{tag}" for tag in expected.get("tags", ()))
        if args.depends:
            modifiers.append("depends:" + ",".join(expected["depends"]))
        extra_writes = bool(args.start) or annotate_note is not None
        with _batched_sync(extra_writes):
            result = write("add", *modifiers, "--", args.title, sync=not extra_writes)
            result.check_returncode()
            match = re.search(r"^Created task ([0-9a-f-]{36})(?: \(recurrence template\))?\.$", result.stdout, re.MULTILINE)
            if not match:
                raise ValueError("Creation could not be verified. Check synced tasks before retrying.")
            task_uuid = str(UUID(match[1]))
            if args.start:
                write(task_uuid, "start", sync=False).check_returncode()
            if annotate_note is not None:
                write(task_uuid, "annotate", "--", annotate_note, sync=False).check_returncode()
        already_annotated = False
        removed_note = None
        expected_notes = Counter([annotate_note]) if annotate_note is not None else None
        row = record(task_uuid)
    else:
        task_uuid = str(args.uuid)
        before = record(task_uuid)
        if getattr(args, "expect_title", None) is not None and before["description"] != args.expect_title.strip():
            raise ValueError("Title does not match the supplied UUID.")
        if args.operation == "modify" and args.expect_title is not None:
            if any(field in expected for field in ("due", "wait", "scheduled")) and (
                    before["status"] == "iterative" or before.get("parent") or before.get("recur")):
                raise ValueError("Use the recurrence workflow for timing changes to recurring tasks.")
            if before.get("parent") or before.get("recur"):
                for condition, field_name in (
                    ("project" in expected, "project"),
                    ("priority" in expected, "priority"),
                    (has_tag_change, "tags"),
                ):
                    if condition:
                        raise ValueError(f"Inspect the classic recurring series before changing its {field_name}.")
        if args.operation in {"change-recurrence-type", "change-recurrence-interval"}:
            change_type = args.operation == "change-recurrence-type"
            classic = before.get("recur") and (before.get("parent") or before["status"] in {"recurring", "deleted"})
            if classic:
                if change_type and args.recurrence_type == "fixed":
                    template = record(before.get("parent", task_uuid))
                    if template["status"] != "recurring" or template.get("rtype", "periodic") != "periodic":
                        raise ValueError("The selected record is not part of an active classic fixed series.")
                    occurrences = [child for child in export("parent:" + template["uuid"])
                                   if child["status"] in OPEN]
                    current = min(occurrences, key=lambda row: row["due"], default=template)
                    print_verified(current, "Found existing fixed reminder", configured_timezone("TASKSCOUT_TIMEZONE", "TZ"))
                    return
                if change_type:
                    row = classic_to_iterative(before, args.recurrence_type)
                else:
                    row = classic_to_iterative(before, "fixed", interval=args.iter)
            else:
                if before["status"] != "iterative" or not before.get("iter"):
                    raise ValueError("The selected task is not an active recurrence.")
                field, value = ("iter_type", args.recurrence_type) if change_type else ("iter", args.iter)
                changes = {field: value}
                if field == "iter" and before.get(field) != value:
                    validate_iteration_change(before, value)
                    if before.get("due"):
                        zone = configured_timezone("TASKSCOUT_TIMEZONE", "TZ")
                        changes["wait"] = initial_iteration_wait(before["due"], value, zone)
                if not fields(before, changes):
                    write(task_uuid, "modify", *(f"{key}:{value}" for key, value in changes.items())).check_returncode()
                    row = record(task_uuid)
                else:
                    row = before
                if not fields(row, changes) or not _verify_preserved(before, row, *changes):
                    raise ValueError("Could not verify the recurrence change and preserved task details.")
            display_rule = display_iteration_rule(args.iter, configured_timezone("TASKSCOUT_TIMEZONE", "TZ")) if not change_type else None
            setting = f"`{args.recurrence_type}` recurrence" if change_type else f"iteration rule `{display_rule}`"
            _print_row_confirmation(row, f'{task_title_in_prose(row["description"])} now uses {setting}.')
            return
        if args.operation in {"link-dependency", "unlink-dependency"}:
            prerequisite_uuid = str(args.prerequisite_uuid)
            if task_uuid == prerequisite_uuid:
                raise ValueError("A task cannot depend on itself.")
            prerequisite = record(prerequisite_uuid)
            linking = args.operation == "link-dependency"
            if before["status"] not in OPEN or (linking and prerequisite["status"] not in OPEN):
                raise ValueError("Both tasks must be open to add a prerequisite." if linking
                                 else "The selected task must be open to remove a prerequisite.")
            existing = set(before.get("depends", ()))
            needs_write = (prerequisite_uuid not in existing) if linking else (prerequisite_uuid in existing)
            if needs_write:
                modifier = f"depends:{'' if linking else '-'}{prerequisite_uuid}"
                write(task_uuid, "modify", modifier).check_returncode()
                row = record(task_uuid)
            else:
                row = before
            deps = set(row.get("depends", ()))
            deps_ok = (
                existing | {prerequisite_uuid} <= deps if linking
                else prerequisite_uuid not in deps and (existing - {prerequisite_uuid}) <= deps
            )
            if not deps_ok or not _verify_preserved(before, row, "depends"):
                raise ValueError(
                    "The prerequisite link could not be verified after sync." if linking
                    else "The prerequisite removal could not be verified after sync."
                )
            relation = "depends on" if linking else "no longer depends on"
            _print_row_confirmation(
                row,
                f'{task_title_in_prose(row["description"])} — {relation}: {task_title_in_prose(prerequisite["description"])}.',
            )
            return
        if args.operation == "done":
            if before["status"] == "completed":
                if backdated_end is None or before.get("end") == backdated_end:
                    labels = [f"completed: {backdated_day.isoformat()}"] if backdated_day else ()
                    print_verified(before, "Already completed", zone, extra_labels=labels)
                    return
                raise ValueError("The selected task is already completed.")
            if before["status"] not in OPEN:
                raise ValueError("The selected task is not open.")
            dependents = [
                row for row in export("+BLOCKED", f"depends.contains:{task_uuid}")
                if task_uuid in row.get("depends", ())
            ]
            is_iterative = before.get("status") == "iterative"
            classic_parent = before.get("parent") if before.get("recur") else None
            chained_backdate = (
                backdated_end is not None
                and is_iterative
                and before.get("iter_type") == "chained"
            )
            prior_iterative = {r["uuid"] for r in export("status:iterative")} if is_iterative else set()
            successor = None
            successor_checked = False
            successor_modified = False
            if backdated_end is None:
                write(task_uuid, "done")
            else:
                with _batched_sync(True):
                    write(task_uuid, "done", sync=False)
                    if chained_backdate:
                        actual_end = parse_task_timestamp(record(task_uuid)["end"])
                        target_end = parse_task_timestamp(backdated_end)
                        delta = target_end - actual_end
                        successor = _find_iterative_successor(prior_iterative, before["description"])
                        successor_checked = True
                        if successor is not None:
                            shifts = [
                                f"{field}:{task_timestamp(parse_task_timestamp(raw) + delta)}"
                                for field in ("due", "wait") if (raw := successor.get(field))
                            ]
                            if shifts:
                                write(successor["uuid"], "modify", *shifts, sync=False)
                                successor_modified = True
                    write(task_uuid, "modify", f"end:{backdated_end}", sync=False)
            row = record(task_uuid)
            if row["status"] != "completed" or (backdated_end is not None and row.get("end") != backdated_end):
                raise ValueError("Completion could not be verified after sync.")
            if is_iterative:
                if successor_modified:
                    successor = record(successor["uuid"])
                elif not successor_checked:
                    successor = _find_iterative_successor(prior_iterative, before["description"])
                if successor is None:
                    row["series_ended"] = True
            elif classic_parent:
                open_children = [
                    item for item in export("parent:" + classic_parent)
                    if item["status"] in OPEN
                ]
                if open_children:
                    successor = min(open_children, key=lambda item: (item.get("due", ""), item["uuid"]))
                elif record(classic_parent).get("status") != "recurring":
                    row["series_ended"] = True
            if successor is not None:
                row["next_occurrence"] = {
                    "uuid": successor["uuid"],
                    **{k: successor[k] for k in ("due", "wait", "scheduled") if successor.get(k)},
                }
            if dependents:
                dep_filter = _uuid_or_filter(dep["uuid"] for dep in dependents)
                still_blocked = {task["uuid"] for task in export("+BLOCKED", *dep_filter)}
                unblocked_ids = [dep["uuid"] for dep in dependents if dep["uuid"] not in still_blocked]
                if unblocked_ids:
                    open_by_uuid = {
                        task["uuid"]: task["description"]
                        for task in export(*_uuid_or_filter(unblocked_ids))
                        if task["status"] in OPEN
                    }
                    row["unblocked"] = [open_by_uuid[uid] for uid in unblocked_ids if uid in open_by_uuid]
                else:
                    row["unblocked"] = []
            else:
                row["unblocked"] = []
            labels = [f"completed: {backdated_day.isoformat()}"] if backdated_day else ()
            print_verified(row, "Completed", zone, extra_labels=labels)
            return
        if args.operation == "reopen":
            if any(key in before for key in ("parent", "recur", "iter", "iter_count")):
                raise ValueError("Inspect the recurrence and its successor before reopening an occurrence.")
            if before["status"] == args.from_status:
                write(task_uuid, "modify", "status:pending", "end:")
            elif before["status"] != "pending":
                raise ValueError(f"Expected {args.from_status} status before reopening.")
            row = record(task_uuid)
            if row["status"] != "pending" or row.get("end"):
                raise ValueError("Reopening could not be verified after sync.")
            zone = configured_timezone("TASKSCOUT_TIMEZONE", "TZ")
            print_verified(row, "Reopened", zone)
            return
        if args.operation == "delete":
            if before["status"] != "deleted":
                if before["status"] not in OPEN:
                    raise ValueError("The selected task is not open.")
                write(task_uuid, "delete")
            row = record(task_uuid)
            if row["status"] != "deleted":
                raise ValueError("Deletion could not be verified.")
            print_verified(row, "Deleted")
            return
        if before["status"] not in OPEN:
            raise ValueError("The selected task is not open.")
        if expected.get("project"):
            project_rows = [before] if before.get("project") == expected["project"] else None
            _require_known_project(expected["project"], read_glossary(glossary_path()), rows=project_rows)
        if has_tag_change:
            current_tags = set(before.get("tags", ()))
            base_tags = set() if args.clear_tags else current_tags
            expected["tags"] = sorted((base_tags - set(remove_tags)) | set(add_tags))
        before_notes = task_notes(before)
        already_annotated = annotate_note is not None and annotate_note in before_notes
        removed_note = _resolve_denotate_note(before_notes, denotate_note) if denotate_note is not None else None
        expected_notes = None
        if annotate_note is not None:
            expected_notes = Counter(before_notes) if already_annotated else Counter([*before_notes, annotate_note])
        elif removed_note is not None:
            expected_notes = Counter(before_notes) - Counter([removed_note])
        commands = []
        if not fields(before, expected):
            modifiers = []
            current_tags = set(before.get("tags", ()))
            for key, value in expected.items():
                if key == "tags":
                    desired_tags = set(value)
                    modifiers.extend(f"-{tag}" for tag in sorted(current_tags - desired_tags))
                    modifiers.extend(f"+{tag}" for tag in sorted(desired_tags - current_tags))
                else:
                    modifiers.append(f"{key}:{value}")
            commands.append((task_uuid, "modify", *modifiers))
        if args.start and not before.get("start"):
            commands.append((task_uuid, "start"))
        if getattr(args, "stop", False) and before.get("start"):
            commands.append((task_uuid, "stop"))
        if annotate_note is not None and not already_annotated:
            commands.append((task_uuid, "annotate", "--", annotate_note))
        if removed_note is not None:
            commands.append((task_uuid, "denotate", "--", removed_note))
        if commands:
            batch_sync = len(commands) > 1
            with _batched_sync(batch_sync):
                for cmd in commands:
                    write(*cmd, sync=not batch_sync).check_returncode()
            row = record(task_uuid)
        else:
            row = before

    if row["status"] not in OPEN or not fields(row, expected):
        raise ValueError(f"Stored fields for {task_uuid} differ from the request. Inspect the record before retrying.")
    if has_annotation_change and Counter(task_notes(row)) != expected_notes:
        raise ValueError(f"Could not verify the requested state of {task_uuid}.")
    preserved_ok = True
    if args.operation == "modify":
        excluded = {"status", *expected}
        if args.start or getattr(args, "stop", False):
            excluded.add("start")
        if has_annotation_change:
            excluded.add("annotations")
        preserved_ok = _verify_preserved(before, row, *excluded)
    if (
        not preserved_ok
        or (args.start and not row.get("start"))
        or (getattr(args, "stop", False) and row.get("start"))
    ):
        raise ValueError(f"Could not verify the requested state of {task_uuid}.")
    if args.operation == "add":
        row["created"] = True
    action = "Added" if args.operation == "add" else "Updated"
    extra_labels = []
    if annotate_note is not None:
        extra_labels.append(f"note: {escape_markdown(annotate_note)}")
    elif removed_note is not None:
        escaped_note = escape_markdown(removed_note)
        if not expected and not has_tag_change and not args.start and not args.stop:
            extra_labels.append(escaped_note)
        else:
            extra_labels.append(f"removed note: {escaped_note}")
    if args.operation == "modify" and not expected and not has_tag_change:
        if args.start:
            action = "Already started" if before.get("start") else "Started"
        elif args.stop:
            action = "Stopped" if before.get("start") else "Already stopped"
        elif annotate_note is not None:
            action = "Already annotated" if already_annotated else "Annotated"
        elif removed_note is not None:
            action = "Removed note from"
    print_verified(row, action, zone, date_only=date_only,
                   explicit_due_time=(args.operation in ("add", "modify") and args.due_time is not None),
                   show_project=(args.operation == "modify" and args.project is not None),
                   show_priority=(args.operation == "modify" and args.priority is not None),
                   show_tags=(args.operation == "modify" and has_tag_change),
                   extra_labels=extra_labels)


if __name__ == "__main__":
    try:
        with ExitStack() as stack:
            main(stack)
    except (OSError, ValueError, ZoneInfoNotFoundError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
