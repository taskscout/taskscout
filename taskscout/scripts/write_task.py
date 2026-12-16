#!/usr/bin/env python3
"""Write an ordinary Taskwarrior task, sync, and verify its stored fields."""

import argparse
from datetime import datetime, time
from contextlib import ExitStack
import fcntl
import json
import re
import subprocess
import sys
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lookup_aliases import alias_key, alias_map, glossary_path, read_glossary, words
from task_dates import (
    DAY_HELP, confirmation, local_datetime, task_timestamp, task_title_in_prose, verified_timing,
)
from task_titles import validate_write_title

TASK = "task"
OPEN = {"pending", "waiting", "iterative"}


def task(*args, capture=False):
    result = subprocess.run(
        [TASK, "rc.json.array=on", "rc.context=none", "rc.color=off", *args],
        stdout=subprocess.PIPE if capture else sys.stderr,
        text=True,
        timeout=30,
    )
    return result


def export(*filters):
    result = task(*filters, "export", capture=True)
    result.check_returncode()
    return json.loads(result.stdout)


def record(task_uuid):
    matches = export(task_uuid)
    if len(matches) != 1:
        raise ValueError(f"Expected one task for UUID {task_uuid}.")
    return matches[0]


def write(*args):
    try:
        result = task("rc.confirmation=off", "rc.verbose=new-uuid,footnote", *args, capture=True)
        print(result.stdout, file=sys.stderr, end="")
    finally:
        task("sync").check_returncode()
    return result


def fields(row, expected):
    for key, value in expected.items():
        actual = row.get(key)
        if key in {"depends", "tags"}:
            if set(actual or ()) != set(value):
                return False
        elif actual != value:
            return False
    return True


def selected_labels(rows, requested):
    """Split judge-selected labels into existing projects, tags, and never-seen names."""
    invalid = [tag for tag in requested if not re.fullmatch(r"[\w][\w.-]*", tag)]
    if invalid:
        raise ValueError("Invalid label name(s): " + ", ".join(invalid) + ".")
    projects_known = {row.get("project") for row in rows} - {None, ""}
    tags_known = {tag for row in rows for tag in row.get("tags", ())}
    projects, tags, unseen = [], [], []
    for name in sorted(set(requested)):
        if name in projects_known:
            projects.append(name)
        elif name in tags_known:
            tags.append(name)
        else:
            unseen.append(name)
    return projects, tags, unseen


def print_verified(row, action, zone=None, *, date_only=()):
    timing = verified_timing(row, zone)
    labels = []
    if action in {"Added and synced", "Found and verified after sync"}:
        if project := row.get("project"):
            labels.append(f"project: `{project}`")
        if tags := row.get("tags"):
            formatted_tags = " ".join(f"`+{tag}`" for tag in tags)
            labels.append(f"tags: {formatted_tags}")
    message = confirmation(action, row["description"], timing, date_only=date_only, labels=labels)
    if row.get("unblocked"):
        unblocked = ", ".join(task_title_in_prose(title) for title in row["unblocked"])
        message += f" Newly unblocked {unblocked}."
    print(json.dumps({
        **row,
        **timing,
        "confirmation": message,
    }, ensure_ascii=False))


def main(stack):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    add = commands.add_parser("add")
    add.add_argument("title")
    add.add_argument("--repeat-days", type=int, help="Recurrence interval in days")
    add.add_argument("--repeat-type", choices=("chained", "fixed", "fixed+"), default="chained")
    add.add_argument("--due", help=DAY_HELP)
    add.add_argument("--due-time", type=time.fromisoformat)
    add.add_argument("--wait", help=DAY_HELP)
    add.add_argument("--wait-time", type=time.fromisoformat)
    add.add_argument("--scheduled", help=DAY_HELP)
    add.add_argument("--scheduled-time", type=time.fromisoformat)
    add.add_argument("--no-auto-labels", action="store_true", help="skip judgment-based labeling for this task")
    add.add_argument("--labels", action="append", default=[], metavar="LABEL",
                     help="judgment-selected project name or tag, repeatable")
    add.add_argument("--timezone", help="IANA time zone, required with --due, --wait, or --scheduled")
    add.add_argument("--depends", type=UUID, action="append", default=[], help="verified prerequisite UUID")
    update = commands.add_parser("modify")
    update.add_argument("uuid", type=UUID)
    update.add_argument("--title")
    for command in (add, update):
        command.add_argument("--project")
        command.add_argument("--start", action="store_true")
    correction = commands.add_parser("change-recurrence-type")
    correction.add_argument("uuid", type=UUID)
    correction.add_argument("recurrence_type", choices=("chained", "fixed", "fixed+"))
    correction.add_argument("--expect-title", required=True)
    link = commands.add_parser("link-dependency")
    link.add_argument("uuid", type=UUID)
    link.add_argument("prerequisite_uuid", type=UUID)
    complete = commands.add_parser("done")
    complete.add_argument("uuid", type=UUID)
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
            validate_write_title(args.title)
            expected["description"] = args.title
        if args.project is not None:
            if not re.fullmatch(r"[\w.-]+", args.project):
                parser.error("invalid project")
            expected["project"] = args.project
        if args.operation == "modify" and not expected and not args.start:
            parser.error("specify a field to change or --start")

    zone = None
    if args.operation == "add":
        date_fields = (
            ("due", args.due, args.due_time, time(23, 59, 59)),
            ("wait", args.wait, args.wait_time, time.min),
            ("scheduled", args.scheduled, args.scheduled_time, time.min),
        )
        if args.timezone:
            zone = ZoneInfo(args.timezone)
        now = datetime.now(zone) if zone else None
        for field, day, clock, default in date_fields:
            if clock is not None and not day:
                parser.error(f"--{field}-time requires --{field}")
            if day:
                if zone is None:
                    parser.error(f"--timezone is required with --{field}")
                if clock is None:
                    date_only.add(f"{field}_local")
                expected[field] = task_timestamp(local_datetime(day, clock or default, zone, now))
        if args.depends:
            expected["depends"] = list(dict.fromkeys(map(str, args.depends)))

    cadence = {}
    if args.operation == "add" and args.repeat_days is not None:
        if args.repeat_days < 1 or "due" not in expected:
            parser.error("--repeat-days requires a positive interval and a first deadline")
        interval = f"{args.repeat_days}d"
        cadence = ({"recur": interval} if args.repeat_type == "fixed"
                   else {"iter": interval, "iter_type": args.repeat_type})
        expected.update(cadence)
    if cadence or args.operation == "change-recurrence-type":
        lock_path = glossary_path().with_suffix(".recurrence.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock = stack.enter_context(lock_path.open("a"))
        fcntl.flock(lock, fcntl.LOCK_EX)

    task("sync").check_returncode()
    for uuid in expected.get("depends", ()):
        if record(uuid)["status"] not in OPEN:
            raise ValueError(f"Prerequisite {uuid} is not open.")
    if "project" in expected and not export("project:" + expected["project"]):
        raise ValueError("Project does not exist. Select an existing project before retrying.")

    if args.operation == "add":
        rows = export()
        if cadence:
            title_words = words(args.title)
            matches = [
                row for row in rows
                if row["status"] in OPEN | {"recurring"} and words(row["description"]) == title_words
            ]
            if matches:
                matching_series = [
                    row for row in matches
                    if (row["status"] == "recurring" and "recur" in cadence
                        and fields(row, cadence) and row.get("rtype", "periodic") == "periodic")
                    or (row["status"] == "iterative"
                        and fields(row, {"iter": interval, "iter_type": args.repeat_type}))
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
                    print_verified({**current, "created": False},
                                   "Existing recurring reminder verified after sync", zone)
                    return
                raise ValueError("An active task with this title already exists. Inspect it before changing or adding a series.")
        if args.labels and args.no_auto_labels:
            raise ValueError("Choose labels or disable automatic labeling.")
        if args.labels:
            glossary = read_glossary(glossary_path())
            if glossary.get("auto_labeling") is not True:
                raise ValueError("Judgment-based labeling is disabled in the private glossary.")
            projects, tags, unseen = selected_labels(rows, args.labels)
            if unseen:
                raise ValueError("Label(s) never seen before: " + ", ".join(unseen) + ".")
            if "project" not in expected:
                if len(projects) > 1:
                    raise ValueError("Multiple projects selected. Choose one project label.")
                if projects:
                    expected["project"] = projects[0]
            if tags:
                expected["tags"] = tags
        open_tasks = [row for row in rows if row["status"] in OPEN]
        existing = [row for row in open_tasks if row["description"].casefold() == args.title.casefold()]
        aliases = alias_map({})
        if not existing and (key := alias_key(words(args.title), aliases)):
            if any(alias_key(words(row["description"]), aliases) == key for row in open_tasks):
                raise ValueError("A matching registration task is already open. Look up the existing task before adding another.")
        if existing:
            if (
                len(existing) == 1
                and fields(existing[0], expected)
                and (not args.start or existing[0].get("start"))
            ):
                print_verified({**existing[0], "created": False}, "Found and verified after sync", zone, date_only=date_only)
                return
            raise ValueError("An open task already has this title with different or ambiguous fields. Inspect it before retrying.")
        modifiers = [f"{key}:{expected[key]}" for key in ("project", "due", "wait", "scheduled") if key in expected]
        modifiers.extend(f"{key}:{value}" for key, value in cadence.items())
        modifiers.extend(f"+{tag}" for tag in expected.get("tags", ()))
        if args.depends:
            modifiers.append("depends:" + ",".join(expected["depends"]))
        result = write("add", *modifiers, "--", args.title)
        match = re.search(r"^Created task ([0-9a-f-]{36})(?: \(recurrence template\))?\.$", result.stdout, re.MULTILINE)
        if not match:
            raise ValueError("Creation could not be verified. Check synced tasks before retrying.")
        task_uuid = str(UUID(match[1]))
    else:
        task_uuid = str(args.uuid)
        before = record(task_uuid)
        if args.operation == "change-recurrence-type":
            if before["description"] != args.expect_title:
                raise ValueError("Title does not match the supplied UUID.")
            if before.get("recur") and (before.get("parent") or before["status"] == "recurring"):
                if args.recurrence_type != "fixed":
                    raise ValueError("Classic recurrence uses a template and generated occurrences. Inspect the series before converting it to iterative recurrence.")
                print_verified(before, "Existing fixed reminder verified after sync")
                return
            if before["status"] != "iterative" or not before.get("iter"):
                raise ValueError("The selected task is not an active iterative occurrence.")
            if before.get("iter_type") != args.recurrence_type:
                write(task_uuid, "modify", f"iter_type:{args.recurrence_type}").check_returncode()
            row = record(task_uuid)
            preserved = ("description", "status", "iter", "iter_count", "due", "wait",
                         "scheduled", "project", "tags", "depends")
            if (row.get("iter_type") != args.recurrence_type
                    or any(row.get(key) != before.get(key) for key in preserved)):
                raise ValueError("Could not verify the type change and preserved task details.")
            print(json.dumps({
                **row,
                "confirmation": (
                    f'{task_title_in_prose(row["description"])} now uses `{args.recurrence_type}` recurrence.'
                ),
            }, ensure_ascii=False))
            return
        if args.operation == "link-dependency":
            prerequisite_uuid = str(args.prerequisite_uuid)
            if task_uuid == prerequisite_uuid:
                raise ValueError("A task cannot depend on itself.")
            prerequisite = record(prerequisite_uuid)
            if before["status"] not in OPEN or prerequisite["status"] not in OPEN:
                raise ValueError("Both tasks must be open to add a prerequisite.")
            existing = set(before.get("depends", ()))
            if prerequisite_uuid not in existing:
                write(task_uuid, "modify", "depends:" + prerequisite_uuid).check_returncode()
            row = record(task_uuid)
            if not existing | {prerequisite_uuid} <= set(row.get("depends", ())):
                raise ValueError("The prerequisite link could not be verified after sync.")
            print(json.dumps({
                **row,
                "confirmation": (
                    f'{task_title_in_prose(row["description"])} — '
                    f'depends on: {task_title_in_prose(prerequisite["description"])}.'
                ),
            }, ensure_ascii=False))
            return
        if args.operation == "done":
            if before["status"] == "completed":
                print_verified(before, "Already completed and verified after sync")
                return
            if before["status"] not in OPEN:
                raise ValueError("The selected task is not open.")
            dependents = [
                row for row in export("+BLOCKED")
                if task_uuid in row.get("depends", ())
            ]
            write(task_uuid, "done")
            row = record(task_uuid)
            if row["status"] != "completed":
                raise ValueError("Completion could not be verified after sync.")
            still_blocked = {task["uuid"] for task in export("+BLOCKED")} if dependents else set()
            row["unblocked"] = [
                current["description"] for dependent in dependents
                if dependent["uuid"] not in still_blocked
                and (current := record(dependent["uuid"]))["status"] in OPEN
            ]
            print_verified(row, "Completed and synced")
            return
        if args.operation == "reopen":
            if before["description"] != args.expect_title:
                raise ValueError("Title does not match the supplied UUID.")
            if any(key in before for key in ("parent", "recur", "iter", "iter_count")):
                raise ValueError("Inspect the recurrence and its successor before reopening an occurrence.")
            if before["status"] == args.from_status:
                write(task_uuid, "modify", "status:pending", "end:")
            elif before["status"] != "pending":
                raise ValueError(f"Expected {args.from_status} status before reopening.")
            row = record(task_uuid)
            if row["status"] != "pending" or row.get("end"):
                raise ValueError("Reopening could not be verified after sync.")
            print_verified(row, "Reopened and synced")
            return
        if args.operation == "delete":
            if before["description"] != args.expect_title:
                raise ValueError("Title does not match the supplied UUID.")
            if before["status"] != "deleted":
                if before["status"] not in OPEN:
                    raise ValueError("The selected task is not open.")
                write(task_uuid, "delete")
            row = record(task_uuid)
            if row["status"] != "deleted":
                raise ValueError("Deletion could not be verified.")
            print_verified(row, "Verified deletion after sync")
            return
        if before["status"] not in OPEN:
            raise ValueError("The selected task is not open.")
        if not fields(before, expected):
            write(task_uuid, "modify", *(f"{key}:{value}" for key, value in expected.items()))

    row = record(task_uuid)
    if "recur" in cadence:
        if row["status"] != "recurring" or not fields(row, expected):
            raise ValueError(f"Could not verify the recurrence template {task_uuid}.")
        occurrences = [
            child for child in export("parent:" + task_uuid)
            if child.get("parent") == task_uuid and child["status"] in OPEN
        ]
        first = next((child for child in occurrences if fields(child, expected)), None)
        if first is None:
            raise ValueError(f"Could not verify the first occurrence of template {task_uuid}.")
        print_verified({**first, "created": True}, "Added and synced", zone, date_only=date_only)
        return
    if row["status"] not in OPEN or not fields(row, expected):
        raise ValueError(f"Stored fields for {task_uuid} differ from the request. Inspect the record before retrying.")
    if args.start and not row.get("start"):
        write(task_uuid, "start")
        row = record(task_uuid)
    if row["status"] not in OPEN or not fields(row, expected) or (args.start and not row.get("start")):
        raise ValueError(f"Could not verify the requested state of {task_uuid}.")
    if args.operation == "add":
        row["created"] = True
    print_verified(row, "Added and synced" if args.operation == "add" else "Updated and synced", zone, date_only=date_only)


if __name__ == "__main__":
    try:
        with ExitStack() as stack:
            main(stack)
    except (OSError, ValueError, ZoneInfoNotFoundError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
