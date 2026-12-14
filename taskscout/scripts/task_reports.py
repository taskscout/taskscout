#!/usr/bin/env python3
"""Project synced Taskwarrior reports into compact JSON for chat."""

import argparse
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import os
import re
import shutil
import subprocess
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lookup_aliases import glossary_path, read_glossary
from project_metadata import edit_glossary
from task_dates import TASK_TIMESTAMP


REPORTS = {
    "overdue": ("Overdue", ["+PENDING", "+OVERDUE", "export"]),
    "due": ("Due today", ["+PENDING", "+TODAY", "export"]),
    "scheduled": ("Scheduled today", ["+PENDING", "scheduled:today", "export"]),
    "active": ("In progress", ["export", "active"]),
    "next": ("Up next", ["export", "next"]),
}


OPEN_FILTER = "( +PENDING or +WAITING )"
ROTATION_SIZE = 3
ROTATION_EPOCH = date(1970, 1, 1)


def label(value):
    if not re.fullmatch(r"[\w.-]+", value):
        raise argparse.ArgumentTypeError("expected a project or tag name")
    return value


def run_task(executable, *args):
    env = os.environ.copy()
    if zone := env.get("TASKSCOUT_TIMEZONE"):
        env["TZ"] = zone
    result = subprocess.run(
        [executable, *args], capture_output=True, text=True, timeout=45, env=env,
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


def export_rows(executable, filters, *command):
    return json.loads(run_task(executable, "rc.json.array=on", *filters, *command))


def overdue_rows(executable, filters):
    rows = export_rows(executable, filters, OPEN_FILTER, "+OVERDUE", "export")
    return sorted(rows, key=lambda row: (row["due"], row["uuid"]))


def local_timestamp(value, zone):
    return datetime.strptime(value, TASK_TIMESTAMP).replace(tzinfo=timezone.utc).astimezone(zone)


def rotating_overdue(rows, today):
    """Pick one batch from a stable UUID shuffle using the local day as the index."""
    ordered = sorted(rows, key=lambda row: sha256(row["uuid"].encode("ascii")).digest())
    if not ordered:
        return []
    batches = (len(ordered) + ROTATION_SIZE - 1) // ROTATION_SIZE
    start = ((today - ROTATION_EPOCH).days % batches) * ROTATION_SIZE
    return ordered[start:start + ROTATION_SIZE]


def task_details(row, zone, dependencies):
    details = {"description": row["description"]}
    for field in ("due", "wait"):
        if value := row.get(field):
            details[field] = local_timestamp(value, zone).isoformat()
    blockers = [dependencies[uuid] for uuid in row.get("depends", ()) if uuid in dependencies]
    if blockers:
        details["blocked_by"] = blockers
    return details


def dependency_titles(executable, rows):
    if not any(row.get("depends") for row in rows):
        return {}
    open_rows = export_rows(executable, ["rc.context=none"], OPEN_FILTER, "export")
    return {row["uuid"]: row["description"] for row in open_rows}


def overdue_summary(executable, late, zone, today):
    cutoff = today - timedelta(days=1)
    recent, older = [], []
    for row in late:
        due_day = local_timestamp(row["due"], zone).date()
        (recent if due_day >= cutoff else older).append(row)
    selected = recent + rotating_overdue(older, today)
    dependencies = dependency_titles(executable, selected)
    return {
        "count": len(late),
        "tasks": [task_details(row, zone, dependencies) for row in selected],
    }


def upcoming_deadlines(rows, late, zone, today, days):
    late_ids = {row["uuid"] for row in late}
    end = today + timedelta(days=days)
    return sorted(
        (row for row in rows if row["uuid"] not in late_ids and row.get("due")
         and today <= local_timestamp(row["due"], zone).date() <= end),
        key=lambda row: (row["due"], row["uuid"]),
    )


def deadline_report(executable, filters, zone, today, days):
    rows = export_rows(executable, filters, OPEN_FILTER, "export")
    late = overdue_rows(executable, filters)
    upcoming = upcoming_deadlines(rows, late, zone, today, days)
    dependencies = dependency_titles(executable, upcoming)
    report = {"Due today": [], "Overdue": overdue_summary(executable, late, zone, today)}
    if days:
        report["Upcoming deadlines"] = []
    for row in upcoming:
        heading = "Due today" if local_timestamp(row["due"], zone).date() == today else "Upcoming deadlines"
        report[heading].append(task_details(row, zone, dependencies))
    return report


def project_closeouts(executable, filters, zone):
    glossary = read_glossary(glossary_path())
    finite = {
        name for name, entry in glossary.get("projects", {}).items()
        if entry.get("intention") == "finite" and entry.get("finish_condition", "").strip()
    }
    if not finite:
        return []
    scoped = export_rows(executable, ["rc.hooks=off", *filters], "export")
    finite.intersection_update(row.get("project") for row in scoped)
    if not finite:
        return []

    # Check the whole exact project, including tasks hidden by tags or context.
    rows = export_rows(executable, ["rc.hooks=off", "rc.context=none"], "export")
    open_projects = set()
    closed_tasks = {}
    for row in rows:
        name = row.get("project")
        if name not in finite:
            continue
        if row["status"] in ("pending", "waiting", "iterative", "recurring"):
            open_projects.add(name)
        elif row["status"] in ("completed", "deleted") and row.get("end"):
            closed_tasks.setdefault(name, []).append((row["end"], row["uuid"]))

    prompts = []
    if closed_tasks.keys() <= open_projects:
        return prompts
    with edit_glossary() as glossary:
        for name in sorted(closed_tasks.keys() - open_projects):
            entry = glossary.get("projects", {}).get(name, {})
            condition = entry.get("finish_condition", "").strip()
            if entry.get("intention") != "finite" or not condition:
                continue
            closed = sorted(closed_tasks[name])
            end, uuid = closed[-1]
            fingerprint = sha256(json.dumps(closed).encode("utf-8")).hexdigest()
            event = f"{end}/{fingerprint}"
            previous = entry.get("closeout_prompted")
            if previous == event:
                continue
            entry["closeout_prompted"] = event
            if previous == f"{end}/{uuid}":
                if entry.get("closeout_confirmed") == previous:
                    entry["closeout_confirmed"] = event
                continue
            prompts.append({
                "project": name,
                "finish_condition": condition,
                "last_task_closed": local_timestamp(end, zone).isoformat(),
                "event": event,
            })
    return prompts


def weekly_review(executable, filters, args, zone, today):
    rows = export_rows(executable, filters, OPEN_FILTER, "export")
    late = overdue_rows(executable, filters)
    upcoming = upcoming_deadlines(rows, late, zone, today, 7)

    def tagged(row, tag):
        return tag is not None and tag in row.get("tags", ())

    someday = [row for row in rows if tagged(row, args.someday_tag)]
    waiting_for = [row for row in rows if tagged(row, args.waiting_for_tag)]
    excluded = {row["uuid"] for row in someday + waiting_for}
    ready = export_rows(executable, filters, "+PENDING", "+READY", "export")
    available_projects = {row.get("project") for row in ready if row["uuid"] not in excluded}
    projects = {row["project"] for row in rows if row.get("project") and not tagged(row, args.someday_tag)}
    waiting = export_rows(executable, filters, "+WAITING", "export")
    dependencies = dependency_titles(executable, late + upcoming)
    return {
        "Overdue": [task_details(row, zone, dependencies) for row in late],
        "Upcoming deadlines": [
            task_details(row, zone, dependencies)
            for row in upcoming
        ],
        "Waiting for": [task_details(row, zone, {}) for row in waiting_for],
        "Deferred until": [task_details(row, zone, {}) for row in waiting if row["uuid"] not in excluded],
        "Projects without an available next action": sorted(projects - available_projects),
        "Finite projects to close out": project_closeouts(executable, filters, zone),
        "Someday/Maybe": [row["description"] for row in someday],
    }


def finish_report(executable, filters, action_filters, rows, zone, now, limit):
    ready_ids = set()
    if rows:
        ready = export_rows(executable, filters, "+ACTIVE", "+READY", *action_filters, "export")
        ready_ids = {row["uuid"] for row in ready}
    dependencies = dependency_titles(executable, rows)
    tasks = []
    for row in sorted(rows, key=lambda row: (row["start"], row["uuid"])):
        started = local_timestamp(row["start"], zone)
        details = task_details(row, zone, dependencies)
        if scheduled := row.get("scheduled"):
            details["scheduled"] = local_timestamp(scheduled, zone).isoformat()
        tasks.append({
            **details,
            "started": started.isoformat(),
            "days_in_progress": max(0, (now.astimezone(timezone.utc) - started.astimezone(timezone.utc)).days),
            "can_continue": row["uuid"] in ready_ids,
        })
    suggested = next(({"action": "finish", "task": task["description"]}
                      for task in tasks if task["can_continue"]), None)
    if suggested is None:
        suggested = next(({"action": "unblock", "task": task["description"],
                           "blocked_by": task["blocked_by"]}
                          for task in tasks if task.get("blocked_by")), None)
    return {
        "count": len(rows), "limit": limit, "at_capacity": limit is not None and len(rows) >= limit,
        "tasks": tasks, "suggested_action": suggested,
    }


def read_reports(executable, args):
    filters = task_filters(args)
    zone_name = os.environ.get("TASKSCOUT_TIMEZONE")
    zone = ZoneInfo(zone_name) if zone_name else None
    now = datetime.now(zone)
    today = now.date()
    sync_before_report(executable, args.no_sync)
    if args.mode == "deadlines":
        return deadline_report(executable, filters, zone, today, args.days)
    if args.mode == "weekly":
        return weekly_review(executable, filters, args, zone, today)
    action_filters = [f"-{tag}" for tag in (args.waiting_for_tag, args.someday_tag) if tag]
    if args.mode == "finish":
        active = export_rows(executable, filters, OPEN_FILTER, "+ACTIVE", "export")
        return finish_report(executable, filters, action_filters, active, zone, now, args.wip_limit)
    if args.mode == "next":
        rows = export_rows(executable, filters, "+READY", *action_filters, f"limit:{args.limit}", "export", "next")
        titles = [row["description"] for row in rows]
        if args.summary:
            report = {"tasks": titles, "overdue_count": len(overdue_rows(executable, filters))}
            if args.wip_limit is not None:
                active = export_rows(executable, filters, OPEN_FILTER, "+ACTIVE", "export")
                wip = {"count": len(active), "limit": args.wip_limit,
                       "at_capacity": len(active) >= args.wip_limit}
                if wip["at_capacity"]:
                    finish = finish_report(executable, filters, action_filters, active, zone, now, args.wip_limit)
                    wip["suggested_action"] = finish["suggested_action"]
                report["work_in_progress"] = wip
            return report
        return titles

    agenda = {}
    seen = set()
    if args.reports is None:
        late = overdue_rows(executable, filters)
        seen.update(row["uuid"] for row in late)
        agenda["Overdue"] = overdue_summary(executable, late, zone, today)
        selected = {"due", "scheduled", "active", "next"}
    else:
        selected = set(args.reports)

    for report, (heading, command) in REPORTS.items():
        if report not in selected:
            continue
        default_next = report == "next" and args.reports is None
        size = args.limit + len(seen) if default_next else args.limit
        limit = [f"limit:{size}"] if report == "next" else []
        ready = ["+READY", *action_filters] if default_next else []
        rows = (overdue_rows(executable, filters) if report == "overdue" else
                export_rows(executable, filters, *ready, *limit, *command))
        titles = []
        for row in rows:
            if row["uuid"] not in seen:
                titles.append(row["description"])
                seen.add(row["uuid"])
        agenda[heading] = titles[:args.limit] if report == "next" else titles
    if args.reports is None:
        return {heading: agenda[heading] for heading in
                ("Due today", "Overdue", "Scheduled today", "In progress", "Up next")}
    return agenda


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("next", "agenda", "weekly", "deadlines", "finish"))
    parser.add_argument("--no-sync", action="store_true", help="use a deliberately local-only database")
    parser.add_argument("--project", type=label)
    parser.add_argument("--tag", type=label, action="append", default=[])
    parser.add_argument("--limit", type=int, default=5, help="maximum size of the next report")
    parser.add_argument("--reports", nargs="+", choices=REPORTS)
    parser.add_argument("--summary", action="store_true", help="include the overdue count with next actions")
    parser.add_argument("--waiting-for-tag", type=label, default=os.environ.get("TASKSCOUT_WAITING_FOR_TAG"),
                        help="existing tag for delegated follow-ups")
    parser.add_argument("--someday-tag", type=label, default=os.environ.get("TASKSCOUT_SOMEDAY_TAG"),
                        help="existing tag for Someday/Maybe")
    parser.add_argument("--days", type=int, choices=range(366), default=0,
                        metavar="0–365", help="days ahead for deadline reports")
    parser.add_argument("--wip-limit", type=int, default=os.environ.get("TASKSCOUT_WIP_LIMIT"),
                        help="optional work-in-progress limit")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")
    if args.wip_limit is not None and args.wip_limit < 1:
        parser.error("--wip-limit must be positive")
    executable = shutil.which("task")
    if not executable:
        parser.exit(1, "Taskwarrior executable 'task' was not found on PATH.\n")
    try:
        result = read_reports(executable, args)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, ZoneInfoNotFoundError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
