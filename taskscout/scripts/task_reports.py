#!/usr/bin/env python3
"""Project synced Taskwarrior reports into compact JSON for chat."""

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lookup_aliases import glossary_path, read_glossary
from project_metadata import closeout_cycle, edit_glossary
from task_dates import TASK_TIMESTAMP


REPORTS = {
    "overdue": ("Overdue", ["+PENDING", "-WAITING", "+OVERDUE", "export"]),
    "due": ("Due today", ["+PENDING", "-WAITING", "+TODAY", "export"]),
    "scheduled": ("Scheduled today", ["+PENDING", "-WAITING", "scheduled:today", "export"]),
    "active": ("In progress", ["export", "active"]),
    "next": ("Up next", ["export", "next"]),
}


OPEN_FILTER = "( +PENDING or +WAITING )"
ROTATION_SIZE = 3
AGENDA_CAPS = {"scheduled": 3, "active": 4, "next": 3}
ROTATION_EPOCH = date(1970, 1, 1)
SUGGESTED_WIP_LIMIT = 3


def label(value):
    if not re.fullmatch(r"[\w.-]+", value):
        raise argparse.ArgumentTypeError("expected a project or tag name")
    return value


def wip_choice(value):
    if value == "unlimited":
        return value
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError("Choose a positive integer or unlimited for the WIP limit.")
    try:
        limit = int(value)
    except ValueError:
        raise ValueError("Choose a positive integer or unlimited for the WIP limit.") from None
    if limit < 1:
        raise ValueError("Choose a positive integer or unlimited for the WIP limit.")
    return limit


def configured_wip_choice(override):
    if override is not None:
        return override
    glossary = read_glossary(glossary_path())
    value = glossary.get("wip_limit", os.environ.get("TASKSCOUT_WIP_LIMIT"))
    return wip_choice(value) if value is not None else None


def save_wip_choice(choice):
    if choice is None:
        raise ValueError("Specify --wip-limit with a positive integer or unlimited.")
    with edit_glossary() as glossary:
        glossary["wip_limit"] = choice
    confirmation = ("Saved an unlimited work-in-progress preference." if choice == "unlimited"
                    else f"Saved an advisory work-in-progress limit of {choice}.")
    return {"wip_limit": choice, "reply_to_user": confirmation}


def wip_limit_prompt(count):
    return {
        "count": count,
        "suggested_limit": SUGGESTED_WIP_LIMIT,
        "question": (
            f"You have {count} {'task' if count == 1 else 'tasks'} in progress. "
            f"Would you like an advisory limit of {SUGGESTED_WIP_LIMIT}? "
            "You can also choose another number or unlimited."
        ),
    }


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


def label_filter(expression):
    tokens = shlex.split(expression)
    if not tokens:
        raise ValueError("Provide a Taskwarrior filter, such as +PENDING or +COMPLETED end.after:sow.")
    for token in tokens:
        if token in {"(", ")", "and", "or", "xor"}:
            continue
        if re.fullmatch(r"[+-][\w.-]+", token):
            continue
        field = token.partition(":")[0].casefold()
        if (re.fullmatch(r"[a-zA-Z][\w.-]*:[^\r\n]*", token)
                and field not in {"rc", "limit"} and not field.startswith("rc.")):
            continue
        raise ValueError(f"Unsupported filter term {token!r}. Use tags or field:value filters.")
    return tokens


def inline_code(value):
    ticks = max((len(match) for match in re.findall(r"`+", value)), default=0)
    fence = "`" * (ticks + 1)
    padding = " " if ticks else ""
    return f"{fence}{padding}{value}{padding}{fence}"


def label_inventory(executable, kind, expression):
    filters = label_filter(expression)
    pending = filters == ["+PENDING"]
    glossary = read_glossary(glossary_path())
    rows = export_rows(executable, ["rc.context=none", *filters], "export")
    counts = {"projects": Counter(), "tags": Counter()}
    for row in rows:
        if name := row.get("project"):
            counts["projects"][name] += 1
        counts["tags"].update(set(row.get("tags", ())))

    inventory = {}
    sections = [] if pending else [f"Filter: {inline_code(expression)}"]
    count_label = "pending" if pending else "matching"
    for group in ("projects", "tags") if kind == "both" else (kind,):
        entries = glossary.get(group, {})
        if not isinstance(entries, dict):
            entries = {}
        labels = []
        bullets = []
        for name in sorted(counts[group], key=lambda name: (name.casefold(), name)):
            entry = entries.get(name)
            entry = entry if isinstance(entry, dict) else {}
            count = counts[group][name]
            data = {"name": name, "count": count}
            fields = [f"{count} {count_label}"]
            intention = entry.get("intention")
            if group == "projects" and intention in ("finite", "perpetual"):
                data["intention"] = intention
                fields.append(intention)
            metadata_fields = ("meaning", "finish_condition") if data.get("intention") == "finite" else ("meaning",)
            for field in metadata_fields:
                value = entry.get(field)
                if isinstance(value, str) and (value := " ".join(value.split())):
                    data[field] = value
                    escaped = re.sub(r"([\\*_`\[\]~<>&])", r"\\\1", value)
                    fields.append(f"done when: {escaped}" if field == "finish_condition" else escaped)
            labels.append(data)
            display_name = f"+{name}" if group == "tags" else name
            bullets.append(f"- {inline_code(display_name)} — " + " · ".join(fields))
        inventory[group] = labels
        sections.append(f"**{group.title()}**\n\n" + ("\n".join(bullets) or f"No matching {group}."))
    return {"filter": expression, **inventory, "reply_to_user": "\n\n".join(sections)}


def overdue_rows(executable, filters):
    rows = export_rows(executable, filters, *REPORTS["overdue"][1])
    return sorted(rows, key=lambda row: (row["due"], row["uuid"]))


def local_timestamp(value, zone):
    return datetime.strptime(value, TASK_TIMESTAMP).replace(tzinfo=timezone.utc).astimezone(zone)


def rotating_overdue(rows, today, size=ROTATION_SIZE):
    """Pick one batch from a stable UUID shuffle using the local day as the index."""
    ordered = sorted(rows, key=lambda row: sha256(row["uuid"].encode("ascii")).digest())
    if not ordered or not size:
        return []
    batches = (len(ordered) + size - 1) // size
    start = ((today - ROTATION_EPOCH).days % batches) * size
    return ordered[start:start + size]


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


def agenda_record(row, zone, dependencies=None):
    record = {"uuid": row["uuid"], "status": row["status"], **task_details(row, zone, dependencies or {})}
    for field in ("project", "depends"):
        if field in row:
            record[field] = row[field]
    for field in ("scheduled", "start"):
        if row.get(field):
            record[field] = local_timestamp(row[field], zone).isoformat()
    return record


def overdue_summary(executable, late, zone, today, include_records=False, compact=False):
    cutoff = today - timedelta(days=1)
    recent, older = [], []
    for row in late:
        due_day = local_timestamp(row["due"], zone).date()
        (recent if due_day >= cutoff else older).append(row)
    cap = ROTATION_SIZE + int(compact and len(late) == ROTATION_SIZE + 1)
    selected = recent[-cap:][::-1]
    selected.extend(rotating_overdue(older, today, cap - len(selected)))
    dependencies = dependency_titles(executable, selected)
    return {
        "count": len(late),
        "tasks": [agenda_record(row, zone, dependencies) if include_records else
                  task_details(row, zone, dependencies) for row in selected],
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
    rows = export_rows(executable, filters, "+PENDING", "-WAITING", "export")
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


def project_closeouts(executable, filters, zone, today):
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
    projects = {}
    for row in rows:
        name = row.get("project")
        if name in finite:
            projects.setdefault(name, []).append(row)

    prompts = []
    for name, tasks in sorted(projects.items()):
        cycle = closeout_cycle(tasks)
        if cycle is None:
            continue
        end, event, legacy_event = cycle
        entry = glossary["projects"][name]
        if entry.get("closeout_confirmed") in (event, legacy_event):
            continue
        snooze = entry.get("closeout_snooze", {})
        if snooze.get("event") == event and snooze.get("until", "") > today.isoformat():
            continue
        prompts.append({
            "project": name,
            "finish_condition": entry["finish_condition"].strip(),
            "last_task_closed": local_timestamp(end, zone).isoformat(),
            "event": event,
        })
    return prompts


def weekly_review(executable, filters, args, zone, today, choice):
    rows = export_rows(executable, filters, OPEN_FILTER, "export")
    late = overdue_rows(executable, filters)
    visible = export_rows(executable, filters, "+PENDING", "-WAITING", "export")
    upcoming = upcoming_deadlines(visible, late, zone, today, 7)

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
    report = {
        "Overdue": [task_details(row, zone, dependencies) for row in late],
        "Upcoming deadlines": [
            task_details(row, zone, dependencies)
            for row in upcoming
        ],
        "Waiting for": [task_details(row, zone, {}) for row in waiting_for],
        "Deferred until": [task_details(row, zone, {}) for row in waiting if row["uuid"] not in excluded],
        "Projects without an available next action": sorted(projects - available_projects),
        "Finite projects to close out": project_closeouts(executable, filters, zone, today),
        "Someday/Maybe": [row["description"] for row in someday],
    }
    active_count = sum(bool(row.get("start")) for row in visible)
    if choice is None and not filters and active_count > SUGGESTED_WIP_LIMIT:
        report["wip_limit_prompt"] = wip_limit_prompt(active_count)
    return report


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
    if args.mode == "labels":
        return label_inventory(executable, args.kind, args.filter)
    if args.mode == "deadlines":
        return deadline_report(executable, filters, zone, today, args.days)
    choice = configured_wip_choice(args.wip_limit) if args.mode in ("weekly", "finish", "next") else None
    wip_limit = choice if isinstance(choice, int) else None
    if args.mode == "weekly":
        return weekly_review(executable, filters, args, zone, today, choice)
    action_filters = [f"-{tag}" for tag in (args.waiting_for_tag, args.someday_tag) if tag]
    if args.mode == "finish":
        active = export_rows(executable, filters, "+PENDING", "-WAITING", "+ACTIVE", "export")
        return finish_report(executable, filters, action_filters, active, zone, now, wip_limit)
    if args.mode == "next":
        rows = export_rows(executable, filters, "+READY", *action_filters, f"limit:{args.limit}", "export", "next")
        titles = [row["description"] for row in rows]
        if args.summary:
            report = {"tasks": titles, "overdue_count": len(overdue_rows(executable, filters))}
            if wip_limit is not None or (choice is None and not filters):
                active = export_rows(executable, filters, "+PENDING", "-WAITING", "+ACTIVE", "export")
                if wip_limit is not None:
                    wip = {"count": len(active), "limit": wip_limit,
                           "at_capacity": len(active) >= wip_limit}
                    if wip["at_capacity"]:
                        finish = finish_report(executable, filters, action_filters, active, zone, now, wip_limit)
                        wip["suggested_action"] = finish["suggested_action"]
                    report["work_in_progress"] = wip
                elif len(active) > SUGGESTED_WIP_LIMIT:
                    report["wip_limit_prompt"] = wip_limit_prompt(len(active))
            return report
        return titles

    agenda = {}
    omitted = {}
    seen = set()
    compact = args.reports is None
    if compact:
        late = overdue_rows(executable, filters)
        seen.update(row["uuid"] for row in late)
        agenda["Overdue"] = overdue_summary(executable, late, zone, today, args.task_records, compact=True)
        if hidden := len(late) - len(agenda["Overdue"]["tasks"]):
            omitted["Overdue"] = hidden
        selected = {"due", "scheduled", "active", "next"}
    else:
        selected = set(args.reports)

    for report, (heading, command) in REPORTS.items():
        if report not in selected:
            continue
        default_next = report == "next" and compact
        limit = [f"limit:{0 if default_next else args.limit}"] if report == "next" else []
        ready = ["+READY", *action_filters] if default_next else []
        rows = (overdue_rows(executable, filters) if report == "overdue" else
                export_rows(executable, filters, *ready, *limit, *command))
        if compact and report == "active":
            rows.sort(key=lambda row: (row["start"], row["uuid"]))
        titles = []
        for row in rows:
            if row["uuid"] not in seen:
                titles.append(agenda_record(row, zone) if args.task_records else row["description"])
                seen.add(row["uuid"])
        cap = args.limit if report == "next" else AGENDA_CAPS.get(report) if compact else None
        if cap is not None:
            hidden = len(titles) - cap
            if compact and not default_next and hidden > 1:
                omitted[heading] = hidden
            if not compact or hidden > 1:
                titles = titles[:cap]
        agenda[heading] = titles
    if compact:
        ordered_agenda = {heading: agenda[heading] for heading in
                          ("Due today", "Overdue", "Scheduled today", "In progress", "Up next")}
        ordered_agenda["omitted"] = omitted
        return ordered_agenda
    return agenda


def render_agenda(report, include_details=False):
    """Build the ready-to-display agenda and retain verified references for follow-up."""
    sections = []
    records = {}
    omitted = report.get("omitted", {})
    for heading, rows in report.items():
        if heading == "omitted":
            continue
        if isinstance(rows, dict):
            rows = rows["tasks"]
        records[heading] = rows if include_details else [
            {key: row[key] for key in ("uuid", "description", "blocked_by") if key in row}
            for row in rows
        ]
        if not rows:
            continue
        bullets = []
        for row in rows:
            title = " ".join(row["description"].splitlines())
            title = re.sub(r"([\\*_`\[\]~<>&#])", r"\\\1", title)
            title = re.sub(r"^(\d{1,9})?([-+.)])(?=\s|$)", r"\1\\\2", title)
            bullets.append(f"- {title}")
        if count := omitted.get(heading):
            bullets.append(f"- ... and {count} more")
        sections.append(f"**{heading}**\n\n" + "\n".join(bullets))
    if "omitted" in report:
        records["omitted"] = omitted
    return {"agenda": records, "reply_to_user": "\n\n".join(sections) or "No matching tasks."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("next", "agenda", "weekly", "deadlines", "finish", "labels", "set-wip-limit"))
    parser.add_argument("--filter", default="+PENDING", help="Taskwarrior filter for the labels report")
    parser.add_argument("--kind", choices=("both", "projects", "tags"), default="both",
                        help="which labels to list in the labels report")
    parser.add_argument("--no-sync", action="store_true", help="use a deliberately local-only database")
    parser.add_argument("--project", type=label)
    parser.add_argument("--tag", type=label, action="append", default=[])
    parser.add_argument("--limit", type=int, help="maximum number of next actions to show")
    parser.add_argument("--reports", nargs="+", choices=REPORTS)
    parser.add_argument("--task-records", action="store_true", help="include UUIDs and task details in agenda sections")
    parser.add_argument("--render-agenda", action="store_true", help="include ready-to-display agenda Markdown and task references")
    parser.add_argument("--summary", action="store_true", help="include the overdue count with next actions")
    parser.add_argument("--waiting-for-tag", type=label, default=os.environ.get("TASKSCOUT_WAITING_FOR_TAG"),
                        help="existing tag for delegated follow-ups")
    parser.add_argument("--someday-tag", type=label, default=os.environ.get("TASKSCOUT_SOMEDAY_TAG"),
                        help="existing tag for Someday/Maybe")
    parser.add_argument("--days", type=int, choices=range(366), default=0,
                        metavar="0–365", help="days ahead for deadline reports")
    parser.add_argument("--wip-limit", type=wip_choice,
                        help="positive work-in-progress limit or unlimited")
    args = parser.parse_args()
    if args.render_agenda and args.mode != "agenda":
        parser.error("--render-agenda requires agenda")
    include_details = args.task_records
    if args.render_agenda:
        args.task_records = True
    if args.limit is None:
        args.limit = AGENDA_CAPS["next"] if args.mode == "agenda" and args.reports is None else 5
    if args.limit < 1:
        parser.error("--limit must be positive")
    if args.mode == "set-wip-limit":
        try:
            result = save_wip_choice(args.wip_limit)
        except (OSError, ValueError) as error:
            parser.exit(1, f"{error}\n")
        print(json.dumps(result, ensure_ascii=False))
        return
    executable = shutil.which("task")
    if not executable:
        parser.exit(1, "Taskwarrior executable 'task' was not found on PATH.\n")
    try:
        result = read_reports(executable, args)
        if args.render_agenda:
            result = render_agenda(result, include_details=include_details)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, ZoneInfoNotFoundError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
