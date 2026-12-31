#!/usr/bin/env python3
"""Add and verify a dated reminder through the synced Taskwarrior CLI."""

import argparse
from datetime import time
import json
import os
import re
import subprocess
import sys
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lookup_aliases import validate_project_name, validate_tag_name
from task_dates import DAY_HELP, confirmation, local_datetime, task_timestamp

from task_runner import run_task_command
from task_titles import validate_write_title


def task(env, *args):
    result = run_task_command(
        "task",
        ("rc.json.array=on", "rc.context=none", "rc.color=off", *args),
        env=env, stdout=subprocess.PIPE, timeout=30,
    )
    if result.returncode:
        print(result.stdout, end="", file=sys.stderr)
        raise RuntimeError(f"Taskwarrior exited with status {result.returncode}.")
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("title")
    parser.add_argument("date", help=DAY_HELP)
    parser.add_argument("--timezone", required=True, help="IANA time zone, such as Europe/London")
    parser.add_argument("--time", type=time.fromisoformat)
    parser.add_argument("--project")
    parser.add_argument("--tag", action="append", default=[])
    args = parser.parse_args()
    clock = args.time or time.min
    if clock.tzinfo or clock.microsecond:
        parser.error("--time must be a local time with whole seconds")
    args.title = validate_write_title(args.title)
    try:
        zone = ZoneInfo(args.timezone)
    except (ValueError, ZoneInfoNotFoundError):
        parser.error("unknown IANA time zone")
    local = local_datetime(args.date, clock, zone)
    expected_wait = task_timestamp(local)
    env = {**os.environ, "TZ": zone.key}
    fields = [f"wait:{expected_wait}"]
    if args.project is not None:
        cleaned_project, project_error = validate_project_name(args.project)
        if project_error:
            parser.error(project_error)
        args.project = cleaned_project
        fields.append(f"project:{cleaned_project}")
    cleaned_tags = []
    for tag in args.tag:
        cleaned_tag, tag_error = validate_tag_name(tag)
        if tag_error:
            parser.error(tag_error)
        cleaned_tags.append(cleaned_tag)
        fields.append(f"+{cleaned_tag}")
    args.tag = cleaned_tags

    print(task(env, "sync"), end="", file=sys.stderr)
    try:
        output = task(env, "rc.verbose=new-uuid,footnote", "add", *fields, "--", args.title)
    finally:
        print(task(env, "sync"), end="", file=sys.stderr)

    print(output, end="", file=sys.stderr)
    created = re.search(r"^Created task ([0-9a-f-]{36})\.$", output, re.MULTILINE)
    if created is None:
        raise RuntimeError("Could not identify the created task after sync. Search before retrying.")
    uuid = str(UUID(created[1]))
    records = json.loads(task(env, uuid, "export"))
    if len(records) != 1:
        raise RuntimeError(f"Could not verify reminder {uuid} after sync.")
    record = records[0]
    if (
        record["description"] != args.title
        or record.get("wait") != expected_wait
        or record.get("due")
        or record.get("project") != args.project
        or set(record.get("tags", [])) != set(args.tag)
    ):
        raise RuntimeError(f"Reminder {uuid} differs from the requested fields.")
    timing = {"wait_local": local.isoformat()}
    labels = []
    if project := record.get("project"):
        labels.append(f"project: `{project}`")
    if tags := record.get("tags"):
        labels.append("tags: " + " ".join(f"`+{tag}`" for tag in tags))
    print(json.dumps({
        "uuid": uuid, "description": record["description"],
        "wait": record["wait"], **timing,
        "confirmation": confirmation("Added", record["description"], timing, labels=labels,
                                     date_only=("wait_local",) if args.time is None else ()),
        "project": record.get("project"), "tags": record.get("tags", []),
    }))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
