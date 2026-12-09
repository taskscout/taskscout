#!/usr/bin/env python3
"""Add and verify a dated reminder through the synced Taskwarrior CLI."""

import argparse
from datetime import date, datetime, time, timedelta, timezone
import json
import os
import re
import subprocess
import sys
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def task(env, *args):
    result = subprocess.run(
        ["task", "rc.json.array=on", "rc.context=none", "rc.color=off", *args],
        env=env, stdout=subprocess.PIPE, text=True, timeout=30,
    )
    if result.returncode:
        print(result.stdout, end="", file=sys.stderr)
        raise RuntimeError(f"Taskwarrior exited with status {result.returncode}.")
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("title")
    parser.add_argument("day", help="today, tomorrow, or YYYY-MM-DD in the reminder time zone")
    parser.add_argument("--timezone", required=True, help="IANA time zone, such as Europe/London")
    parser.add_argument("--time", type=time.fromisoformat, default=time.min)
    parser.add_argument("--project")
    parser.add_argument("--tag", action="append", default=[])
    args = parser.parse_args()
    if args.time.tzinfo or args.time.microsecond:
        parser.error("--time must be a local time with whole seconds")
    if not args.title.strip() or "\n" in args.title:
        parser.error("title must be a nonempty single line")
    try:
        zone = ZoneInfo(args.timezone)
    except (ValueError, ZoneInfoNotFoundError):
        parser.error("unknown IANA time zone")
    today = datetime.now(zone).date()
    try:
        day = {
            "today": today, "tomorrow": today + timedelta(days=1),
        }.get(args.day)
        if day is None:
            day = date.fromisoformat(args.day)
    except ValueError:
        parser.error("day must be today, tomorrow, or an ISO date")

    local = datetime.combine(day, args.time, zone)
    expected_wait = local.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    env = {**os.environ, "TZ": zone.key}
    if local.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None):
        parser.error("--time falls in a daylight-saving gap in the reminder time zone")
    fields = [f"wait:{expected_wait}"]
    if args.project:
        fields.append(f"project:{args.project}")
    fields.extend(f"+{tag}" for tag in args.tag)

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
    print(json.dumps({
        "uuid": uuid, "description": record["description"],
        "wait": record["wait"], "wait_local": local.isoformat(),
        "project": record.get("project"), "tags": record.get("tags", []),
    }))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
