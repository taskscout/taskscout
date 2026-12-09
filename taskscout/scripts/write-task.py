#!/usr/bin/env python3
"""Write an ordinary Taskwarrior task, sync, and verify its stored fields."""

import argparse
import json
import re
import subprocess
import sys
from uuid import UUID

TASK = "task"
OPEN = {"pending", "waiting"}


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
    return all(row.get(k) == value for k, value in expected.items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    add = commands.add_parser("add")
    add.add_argument("title")
    update = commands.add_parser("modify")
    update.add_argument("uuid", type=UUID)
    update.add_argument("--title")
    for command in (add, update):
        command.add_argument("--project")
        command.add_argument("--start", action="store_true")
    remove = commands.add_parser("delete")
    remove.add_argument("uuid", type=UUID)
    remove.add_argument("--expect-title", required=True)
    args = parser.parse_args()

    expected = {}
    if args.operation != "delete":
        if args.title is not None:
            if not args.title.strip() or "\n" in args.title:
                parser.error("title must be a nonempty single line")
            expected["description"] = args.title
        if args.project is not None:
            if not re.fullmatch(r"[\w.-]+", args.project):
                parser.error("invalid project")
            expected["project"] = args.project
        if args.operation == "modify" and not expected and not args.start:
            parser.error("specify a field to change or --start")

    task("sync").check_returncode()
    if "project" in expected and not export("project:" + expected["project"]):
        raise ValueError("Project does not exist. Select an existing project before retrying.")

    if args.operation == "add":
        existing = [
            r for r in export()
            if r["status"] in OPEN and r["description"].casefold() == args.title.casefold()
        ]
        if existing:
            if (
                len(existing) == 1
                and fields(existing[0], expected)
                and (not args.start or existing[0].get("start"))
            ):
                print(json.dumps({**existing[0], "created": False}))
                return
            raise ValueError("An open task already has this title with different or ambiguous fields. Inspect it before retrying.")
        project = [f"project:{args.project}"] if args.project else []
        result = write("add", *project, "--", args.title)
        match = re.search(r"^Created task ([0-9a-f-]{36})\.$", result.stdout, re.MULTILINE)
        if not match:
            raise ValueError("Creation could not be verified. Check synced tasks before retrying.")
        task_uuid = str(UUID(match[1]))
    else:
        task_uuid = str(args.uuid)
        before = record(task_uuid)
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
            print(json.dumps(row))
            return
        if before["status"] not in OPEN:
            raise ValueError("The selected task is not open.")
        if not fields(before, expected):
            write(task_uuid, "modify", *(f"{key}:{value}" for key, value in expected.items()))

    row = record(task_uuid)
    if row["status"] not in OPEN or not fields(row, expected):
        raise ValueError(f"Stored fields for {task_uuid} differ from the request. Inspect the record before retrying.")
    if args.start and not row.get("start"):
        write(task_uuid, "start")
        row = record(task_uuid)
    if row["status"] not in OPEN or not fields(row, expected) or (args.start and not row.get("start")):
        raise ValueError(f"Could not verify the requested state of {task_uuid}.")
    if args.operation == "add":
        row["created"] = True
    print(json.dumps(row))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
