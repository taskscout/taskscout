#!/usr/bin/env python3
"""Project synced Taskwarrior reports into compact JSON for chat."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys


REPORTS = {
    "overdue": ("Overdue", ["+PENDING", "+OVERDUE", "export"]),
    "scheduled": ("Scheduled today", ["+PENDING", "scheduled:today", "export"]),
    "due": ("Due today", ["+PENDING", "+TODAY", "export"]),
    "active": ("In progress", ["export", "active"]),
    "next": ("Up next", ["export", "next"]),
}


DEFAULT_REPORTS = ["scheduled", "due", "active", "next"]


def label(value):
    if not re.fullmatch(r"[\w.-]+", value):
        raise argparse.ArgumentTypeError("expected a project or tag name")
    return value


def run_task(executable, *args):
    result = subprocess.run(
        [executable, *args], capture_output=True, text=True, timeout=45,
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"Taskwarrior {args[-1]} failed ({result.returncode}). {detail}")
    return result.stdout


def task_filters(args):
    filters = []
    if args.project:
        filters.append(f"project:{args.project}")
    filters.extend(f"+{tag}" for tag in args.tag)

    return filters


def sync_before_report(executable, no_sync):
    if not no_sync and os.environ.get("TASKSCOUT_SYNC", os.environ.get("TASKWARRIOR_SKILL_SYNC")) != "off":
        run_task(executable, "sync")


def read_reports(executable, args):
    filters = task_filters(args)
    sync_before_report(executable, args.no_sync)
    agenda = {}
    seen = set()
    selected = set(args.reports) if args.mode == "agenda" else {"next"}
    for report, (heading, command) in REPORTS.items():
        if report not in selected:
            continue
        limit = [f"limit:{args.limit}"] if report == "next" else []
        rows = json.loads(run_task(executable, "rc.json.array=on", *filters, *limit, *command))
        if report == "overdue":
            rows.sort(key=lambda row: (row["due"], row["uuid"]))
        titles = []
        for row in rows:
            if row["uuid"] not in seen:
                titles.append(row["description"])
                seen.add(row["uuid"])
        agenda[heading] = titles
    return agenda["Up next"] if args.mode == "next" else agenda


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("next", "agenda"))
    parser.add_argument("--no-sync", action="store_true", help="use a deliberately local-only database")
    parser.add_argument("--project", type=label)
    parser.add_argument("--tag", type=label, action="append", default=[])
    parser.add_argument("--limit", type=int, default=5, help="maximum size of the next report")
    parser.add_argument("--reports", nargs="+", choices=REPORTS, default=DEFAULT_REPORTS)
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")
    executable = shutil.which("task")
    if not executable:
        parser.exit(1, "Taskwarrior executable 'task' was not found on PATH.\n")
    try:
        result = read_reports(executable, args)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
