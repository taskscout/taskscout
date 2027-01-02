#!/usr/bin/env python3
"""Project synced Taskwarrior reports into compact JSON for chat."""

import argparse
from collections import Counter, deque
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import os
import re
import shutil
import subprocess
from uuid import UUID
from zoneinfo import ZoneInfoNotFoundError

from find_open_tasks import (
    STOPWORDS, accent_folded_words, expanded_terms, fold_text, load_aliases, match_tasks, task_sort_key, term_variants,
)
from lookup_aliases import (
    LABEL_PATTERN, edit_glossary, glossary_path, has_complete_metadata, is_predefined_project, label_filter,
    read_glossary, task_error_detail,
)
from project_metadata import closeout_cycle
from task_dates import (
    RECURRENCE_TYPE_NOTES, configured_timezone, display_iteration_rule, escape_markdown,
    parse_task_timestamp, validate_date_range,
)
from task_runner import run_task_command


REPORTS = {
    "overdue": ("Overdue", ["+PENDING", "-WAITING", "+OVERDUE", "export"]),
    "due": ("Due today", ["+PENDING", "-WAITING", "+TODAY", "export"]),
    "scheduled": ("Scheduled today", ["+PENDING", "-WAITING", "scheduled:today", "export"]),
    "active": ("In progress", ["export", "active"]),
    "next": ("Up next", ["export", "next"]),
}


OPEN_FILTER = "( +PENDING or +WAITING )"
OPEN_STATUSES = frozenset({"pending", "waiting", "iterative"})
CLOSED_STATUSES = frozenset({"completed", "deleted"})
ROTATION_SIZE = 3
AGENDA_NEXT_CAP = 3
AGENDA_MAX_BULLETS = 9
ROTATION_EPOCH = date(1970, 1, 1)
SUGGESTED_WIP_LIMIT = 3


def label(value):
    if not LABEL_PATTERN.fullmatch(value):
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


def _format_example_now():
    from task_dates import configured_timezone
    zone = configured_timezone("TASKSCOUT_TIMEZONE", "TZ")
    return datetime.now(zone) if zone else datetime.now()


def _date_format_label(date_format, now=None):
    from task_dates import format_date
    sample = (now or _format_example_now()).date()
    names = {"iso": "ISO 8601", "european": "European", "american": "American"}
    return f"{names[date_format]} ({format_date(sample, date_format)})"


def _time_format_label(time_format, now=None):
    from task_dates import format_time
    sample = (now or _format_example_now()).replace(second=0, microsecond=0)
    names = {"24h": "24-hour", "12h": "12-hour"}
    return f"{names[time_format]} ({format_time(sample, time_format)})"


def save_date_format(date_format):
    if date_format not in ("iso", "european", "american"):
        raise ValueError("Choose date_format from 'iso', 'european', or 'american'.")
    with edit_glossary() as glossary:
        glossary["date_format"] = date_format
    return {"date_format": date_format, "reply_to_user": f"Date format: {_date_format_label(date_format)}."}


def save_time_format(time_format):
    if time_format not in ("24h", "12h"):
        raise ValueError("Choose time_format from '24h' or '12h'.")
    with edit_glossary() as glossary:
        glossary["time_format"] = time_format
    return {"time_format": time_format, "reply_to_user": f"Time format: {_time_format_label(time_format)}."}


def get_settings():
    from task_dates import configured_date_format, configured_time_format
    date_format = configured_date_format()
    time_format = configured_time_format()
    wip_limit = configured_wip_choice(None)
    tz = os.environ.get("TASKSCOUT_TIMEZONE", "")
    now = _format_example_now()
    wip_label = "not set" if wip_limit is None else str(wip_limit)
    lines = [
        f"- Date format: {_date_format_label(date_format, now)}",
        f"- Time format: {_time_format_label(time_format, now)}",
        f"- WIP limit: {wip_label}",
    ]
    if tz:
        lines.append(f"- Time zone: {tz}")
    return {
        "date_format": date_format,
        "time_format": time_format,
        "wip_limit": wip_limit,
        **({"timezone": tz} if tz else {}),
        "reply_to_user": "\n".join(lines),
    }


def wip_limit_prompt(count):
    return {
        "count": count,
        "suggested_limit": SUGGESTED_WIP_LIMIT,
        "question": f"{count} {'task' if count == 1 else 'tasks'} in progress — cap active tasks at {SUGGESTED_WIP_LIMIT}?",
    }


def run_task(executable, *args):
    env = os.environ.copy()
    if zone := env.get("TASKSCOUT_TIMEZONE"):
        env["TZ"] = zone
    result = run_task_command(executable, args, env=env, timeout=45)
    if result.returncode:
        detail = task_error_detail(result.stderr, result.stdout, "")
        raise RuntimeError(f"Taskwarrior {args[-1]} failed ({result.returncode})." + (f" {detail}" if detail else ""))
    return result.stdout


def task_filters(args):
    filters = []
    if args.project:
        filters.append(f"project:{args.project}")
    filters.extend(f"+{tag}" for tag in args.tag)

    return filters


def _scoped_project(filters):
    """Return the scoped project name from Taskwarrior filter tokens, if any."""
    return next((f.split(":", 1)[1] for f in filters if f.startswith("project:")), "")


def sync_before_report(executable, no_sync):
    if not no_sync and os.environ.get("TASKSCOUT_SYNC", os.environ.get("TASKWARRIOR_SKILL_SYNC")) != "off":
        try:
            run_task(executable, "sync")
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(f"Taskwarrior sync failed: {error}") from error


def export_rows(executable, filters, *command):
    return json.loads(run_task(executable, "rc.json.array=on", *filters, *command))


def _export_by_field(executable, field, values, *extra_filters):
    """Export Taskwarrior records matching any value of a field in bounded batches."""
    if field == "uuid":
        ordered = sorted({str(UUID(value)) for value in values})
    elif field == "project.is":
        ordered = sorted(set(values))
        for value in ordered:
            if not isinstance(value, str) or not LABEL_PATTERN.fullmatch(value):
                raise ValueError(f"Invalid project filter value: {value!r}.")
    else:
        raise ValueError(f"Unsupported batch filter field: {field!r}.")
    if not ordered:
        return []
    rows = []
    for i in range(0, len(ordered), 50):
        or_tokens = []
        for j, value in enumerate(ordered[i:i + 50]):
            if j:
                or_tokens.append("or")
            or_tokens.append(f"{field}:{value}")
        rows.extend(export_rows(executable, [*extra_filters, "(", *or_tokens, ")"], "export"))
    return rows


def export_by_uuids(executable, uuids, *extra_filters):
    """Export Taskwarrior records for a sequence of UUIDs in bounded batches."""
    return _export_by_field(executable, "uuid", uuids, "rc.context=none", *extra_filters)


def inline_code(value):
    ticks = max((len(match) for match in re.findall(r"`+", value)), default=0)
    fence = "`" * (ticks + 1)
    padding = " " if ticks else ""
    return f"{fence}{padding}{value}{padding}{fence}"


def _project_meta(entry):
    """Normalize a project glossary entry into (meaning, intention, finish_condition)."""
    if not isinstance(entry, dict):
        return None, None, None
    meaning = " ".join((entry.get("meaning") or "").split()) or None
    intention = entry.get("intention")
    if intention not in ("finite", "perpetual"):
        return meaning, None, None
    finish = (" ".join((entry.get("finish_condition") or "").split()) or None) if intention == "finite" else None
    return meaning, intention, finish


def label_inventory(executable, kind, expression, filters=None):
    if not expression.strip():
        expression = "-DELETED"
    filters = label_filter(expression) if filters is None else filters
    pending = filters == ["+PENDING"]
    include_predefined = filters in (["+PENDING"], ["-DELETED"])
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
        names = set(counts[group])
        if include_predefined and group == "projects":
            names.update(name for name, entry in entries.items() if is_predefined_project(entry))
        labels = []
        bullets = []
        for name in sorted(names, key=lambda name: (name.casefold(), name)):
            entry = entries.get(name)
            count = counts[group][name]
            data = {"name": name, "count": count}
            fields = [f"{count} {count_label}"]
            meaning, intention, finish = _project_meta(entry)
            if group != "projects":
                intention, finish = None, None
            if intention:
                data["intention"] = intention
                fields.append(intention)
            if meaning:
                data["meaning"] = meaning
                fields.append(escape_markdown(meaning))
            if finish:
                data["finish_condition"] = finish
                fields.append(f"done when: {escape_markdown(finish)}")
            labels.append(data)
            display_name = f"+{name}" if group == "tags" else name
            bullets.append(f"- {inline_code(display_name)} — " + " · ".join(fields))
        inventory[group] = labels
        sections.append(f"**{group.title()}**\n\n" + ("\n".join(bullets) or f"No matching {group}."))
    return {"filter": expression, **inventory, "reply_to_user": "\n\n".join(sections)}


def overdue_rows(executable, filters):
    rows = export_rows(executable, filters, *REPORTS["overdue"][1])
    return sorted(rows, key=lambda row: (row["due"], *task_sort_key(row)))


def is_waiting(row, now=None):
    """Return True when a task has waiting status or an unexpired wait timestamp."""
    if row.get("status") == "waiting":
        return True
    if wait := row.get("wait"):
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        return parse_task_timestamp(wait) > current
    return False


def rotating_overdue(rows, today, size=ROTATION_SIZE):
    """Pick one batch from a stable UUID shuffle using the local day as the index."""
    ordered = sorted(rows, key=lambda row: sha256(row["uuid"].encode("ascii")).digest())
    if not ordered or not size:
        return []
    batches = (len(ordered) + size - 1) // size
    start = ((today - ROTATION_EPOCH).days % batches) * size
    return ordered[start:start + size]


def _closed_sort_key(row):
    return (row.get("end") or row.get("modified") or "", row["uuid"])


def task_details(row, zone, dependencies, include_uuid=False, *, include_recurrence=False, include_meta=False, now=None):
    details = {"description": row["description"]}
    closed = row.get("status") in CLOSED_STATUSES
    if include_uuid:
        details["uuid"] = row["uuid"]
        details.update({field: row[field] for field in ("status", "project", "tags", "depends", "priority") if field in row})
        if include_meta and row.get("status") in OPEN_STATUSES and is_waiting(row, now):
            details["waiting"] = True
    else:
        if closed:
            details["status"] = row["status"]
        elif include_meta and row.get("status") in OPEN_STATUSES and is_waiting(row, now):
            details["status"] = "waiting"
        if include_meta:
            details.update({field: row[field] for field in ("project", "tags", "priority") if field in row})
    fields = ("due", "wait", "scheduled", "start") if include_uuid else ("due", "wait", "scheduled")
    if closed:
        fields = (*fields, "end")
    for field in fields:
        if value := row.get(field):
            details[field] = parse_task_timestamp(value, zone).isoformat()
    if include_recurrence:
        if iter_rule := row.get("iter"):
            details["iter"] = display_iteration_rule(iter_rule, zone)
        for field in ("iter_type", "recur"):
            if value := row.get(field):
                details[field] = value
    blockers = [dependencies[uuid] for uuid in row.get("depends", ()) if uuid in dependencies]
    if blockers:
        details["blocked_by"] = blockers
        if include_uuid:
            details["blocked_by_refs"] = [
                {"uuid": uuid, "description": dependencies[uuid]}
                for uuid in row.get("depends", ()) if uuid in dependencies
            ]
    return details


def _seed_open_titles(open_titles_cache, rows):
    """Record already-exported open task titles in an incremental dependency cache."""
    if open_titles_cache is None or open_titles_cache.get("complete"):
        return
    cached = open_titles_cache.setdefault("titles", {})
    checked = open_titles_cache.setdefault("checked", set())
    for row in rows:
        uid = row["uuid"]
        cached[uid] = row["description"]
        checked.add(uid)


def dependency_titles(executable, rows, open_titles_cache=None, known_titles=None):
    needed = {
        dep for row in rows for dep in row.get("depends", ())
        if known_titles is None or dep not in known_titles
    }
    if not needed:
        return known_titles or {}
    if open_titles_cache is not None and open_titles_cache.get("complete"):
        return open_titles_cache["titles"]
    titles = dict(known_titles or {})
    if open_titles_cache is None:
        open_rows = export_by_uuids(executable, needed, OPEN_FILTER)
        titles.update({row["uuid"]: row["description"] for row in open_rows})
        return titles
    cached = open_titles_cache.setdefault("titles", {})
    checked = open_titles_cache.setdefault("checked", set())
    titles.update(cached)
    missing = needed - titles.keys() - checked
    if missing:
        open_rows = export_by_uuids(executable, missing, OPEN_FILTER)
        fetched = {row["uuid"]: row["description"] for row in open_rows}
        cached.update(fetched)
        checked.update(missing)
        titles.update(fetched)
    return titles


def agenda_record(row, zone, dependencies=None):
    return task_details(row, zone, dependencies or {}, include_uuid=True)


def overdue_summary(executable, late, zone, today, include_records=False, compact=False, open_titles_cache=None, known_titles=None):
    cutoff = today - timedelta(days=1)
    recent, older = [], []
    for row in late:
        due_day = parse_task_timestamp(row["due"], zone).date()
        (recent if due_day >= cutoff else older).append(row)
    cap = ROTATION_SIZE + int(compact and len(late) == ROTATION_SIZE + 1)
    recent.sort(key=lambda row: (-parse_task_timestamp(row["due"], zone).timestamp(), *task_sort_key(row)))
    selected = recent[:cap]
    selected.extend(rotating_overdue(older, today, cap - len(selected)))
    dependencies = dependency_titles(executable, selected, open_titles_cache, known_titles=known_titles)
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
         and today <= parse_task_timestamp(row["due"], zone).date() <= end),
        key=lambda row: (row["due"], *task_sort_key(row)),
    )


def deadline_report(executable, filters, zone, today, days, include_records=False):
    window_end = (today + timedelta(days=days + 2)).isoformat()
    rows = export_rows(
        executable, filters, "+PENDING", "-WAITING", "due.any:", f"due.before:{window_end}", "export",
    )
    late = overdue_rows(executable, filters) if rows else []
    upcoming = upcoming_deadlines(rows, late, zone, today, days)
    known_titles = {row["uuid"]: row["description"] for row in rows}
    open_titles_cache = {}
    dependencies = dependency_titles(executable, upcoming, open_titles_cache, known_titles=known_titles)
    report = {
        "Due today": [],
        "Overdue": overdue_summary(
            executable, late, zone, today, include_records,
            open_titles_cache=open_titles_cache, known_titles=known_titles,
        ),
    }
    if days:
        report["Upcoming deadlines"] = []
    for row in upcoming:
        heading = "Due today" if parse_task_timestamp(row["due"], zone).date() == today else "Upcoming deadlines"
        report[heading].append(task_details(row, zone, dependencies, include_records))
    return report


def project_closeouts(executable, filters, zone, today):
    glossary = read_glossary(glossary_path())
    finite = {
        name for name, entry in glossary.get("projects", {}).items()
        if entry.get("intention") == "finite" and entry.get("finish_condition", "").strip()
    }
    if not finite:
        return []
    scoped = _export_by_field(executable, "project.is", finite, "rc.hooks=off", *filters)
    finite.intersection_update(row.get("project") for row in scoped)
    if not finite:
        return []

    # Check the whole exact project, including tasks hidden by tags or context.
    rows = _export_by_field(executable, "project.is", finite, "rc.hooks=off", "rc.context=none")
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
            "last_task_closed": parse_task_timestamp(end, zone).isoformat(),
            "event": event,
        })
    return prompts


def weekly_review(executable, filters, args, zone, today, choice):
    rows = export_rows(executable, filters, OPEN_FILTER, "export")
    now = datetime.now(timezone.utc)
    visible = [row for row in rows if not is_waiting(row, now)]
    late = overdue_rows(executable, filters) if any(row.get("due") for row in visible) else []
    upcoming = upcoming_deadlines(visible, late, zone, today, 7)

    def tagged(row, tag):
        return tag is not None and tag in row.get("tags", ())

    someday = sorted((row for row in rows if tagged(row, args.someday_tag)), key=task_sort_key)
    waiting_for = sorted((row for row in rows if tagged(row, args.waiting_for_tag)), key=task_sort_key)
    excluded = {row["uuid"] for row in someday + waiting_for}
    projects = {row["project"] for row in rows if row.get("project") and not tagged(row, args.someday_tag)}
    has_project_candidate = bool(projects) and any(
        row.get("project") in projects for row in visible if row["uuid"] not in excluded
    )
    ready = export_rows(executable, filters, "+PENDING", "+READY", "export") if has_project_candidate else []
    available_projects = {row.get("project") for row in ready if row["uuid"] not in excluded}
    waiting = sorted(
        (row for row in rows if is_waiting(row, now)),
        key=lambda row: (row.get("wait", ""), *task_sort_key(row)),
    )
    row_titles = {row["uuid"]: row["description"] for row in rows}
    open_titles_cache = None if filters else {"titles": row_titles, "complete": True}
    dependencies = dependency_titles(
        executable, late + upcoming, open_titles_cache, known_titles=row_titles if filters else None,
    )
    report = {
        "Overdue": [task_details(row, zone, dependencies, args.task_records) for row in late],
        "Upcoming deadlines": [
            task_details(row, zone, dependencies, args.task_records)
            for row in upcoming
        ],
        "Waiting for": [task_details(row, zone, {}, args.task_records) for row in waiting_for],
        "Deferred until": [task_details(row, zone, {}, args.task_records) for row in waiting if row["uuid"] not in excluded],
        "Projects without an available next action": sorted(projects - available_projects),
        "Finite projects to close out": project_closeouts(executable, filters, zone, today),
        "Someday/Maybe": [task_details(row, zone, {}, True) if args.task_records else row["description"]
                          for row in someday],
    }
    active_count = sum(bool(row.get("start")) for row in visible)
    if choice is None and not filters and active_count > SUGGESTED_WIP_LIMIT:
        report["wip_limit_prompt"] = wip_limit_prompt(active_count)
    return report


def finish_report(executable, filters, action_filters, rows, zone, now, limit, include_records=False):
    ready_ids = set()
    if rows:
        ready = export_rows(executable, filters, "+ACTIVE", "+READY", *action_filters, "export")
        ready_ids = {row["uuid"] for row in ready}
    dependencies = dependency_titles(
        executable, rows, known_titles={row["uuid"]: row["description"] for row in rows},
    )
    tasks = []
    for row in sorted(rows, key=lambda row: (row["start"], row["uuid"])):
        started = parse_task_timestamp(row["start"], zone)
        details = task_details(row, zone, dependencies, include_records)
        tasks.append({
            **details,
            "started": started.isoformat(),
            "days_in_progress": max(0, (now.astimezone(timezone.utc) - started.astimezone(timezone.utc)).days),
            "can_continue": row["uuid"] in ready_ids,
        })
    candidate = next((task for task in tasks if task["can_continue"]), None)
    action = "finish"
    if candidate is None:
        candidate = next((task for task in tasks if task.get("blocked_by")), None)
        action = "unblock"
    suggested = None
    if candidate is not None:
        suggested = {"action": action, "task": candidate["description"]}
        if action == "unblock":
            suggested["blocked_by"] = candidate["blocked_by"]
        if include_records:
            suggested["uuid"] = candidate["uuid"]
            if action == "unblock":
                suggested["blocked_by_refs"] = candidate["blocked_by_refs"]
    return {
        "count": len(rows), "limit": limit, "at_capacity": limit is not None and len(rows) >= limit,
        "tasks": tasks, "suggested_action": suggested,
    }


RECENT_SECTIONS = ("Completed", "Started", "Added", "Updated", "Deleted")
RECENT_EVENTS = tuple(name.casefold() for name in RECENT_SECTIONS)
RECENT_EVENT_SPECS = {
    "completed": ("Completed", "end"),
    "deleted": ("Deleted", "end"),
    "started": ("Started", "start"),
    "added": ("Added", "entry"),
}


def _in_recent_window(raw, zone, start_day, end_day):
    if not raw:
        return None
    local = parse_task_timestamp(raw, zone)
    day = local.date()
    if day >= start_day and (end_day is None or day <= end_day):
        return local
    return None


def recent_event(row, zone, start_day, end_day=None):
    status = row.get("status")
    if status == "recurring":
        return None
    candidates = (
        [("Completed", "end")] if status == "completed"
        else [("Deleted", "end")] if status == "deleted"
        else [("Started", "start"), ("Added", "entry"), ("Updated", "modified")]
    )
    for heading, field in candidates:
        if local := _in_recent_window(row.get(field), zone, start_day, end_day):
            return heading, field, local
    return None


def _validate_recent_window(today, days, start_date, end_date, event):
    event_filter = (event or "").strip().casefold()
    if event_filter and event_filter not in RECENT_EVENTS:
        raise ValueError(f"event must be one of: {', '.join(RECENT_EVENTS)}.")
    start_bound, end_bound = validate_date_range(start_date, end_date)
    has_range = start_bound is not None or end_bound is not None
    end_day = end_bound or today
    start_day = start_bound or (end_day - timedelta(days=days - 1))
    if start_day > end_day:
        raise ValueError("start_date must be on or before end_date.")
    return event_filter, has_range, start_day, end_day


def recent_report(
    executable, filters, zone, today, days, limit, include_records=False,
    search="", start_date=None, end_date=None, event="",
):
    search_text = search.strip()
    event_filter, has_range, start_day, end_day = _validate_recent_window(
        today, days, start_date, end_date, event,
    )
    effective_days = (end_day - start_day).days + 1 if has_range else days
    prefilter_day = (start_day - timedelta(days=1)).isoformat()
    if event_filter in {"completed", "deleted"}:
        time_filters = [f"status:{event_filter}", f"end.after:{prefilter_day}"]
    elif spec := RECENT_EVENT_SPECS.get(event_filter):
        time_filters = [f"{spec[1]}.after:{prefilter_day}"]
    elif event_filter == "updated":
        time_filters = ["(", "+PENDING", "or", "+WAITING", ")", f"modified.after:{prefilter_day}"]
    else:
        time_filters = [
            "(", f"entry.after:{prefilter_day}", "or", f"modified.after:{prefilter_day}",
            "or", f"start.after:{prefilter_day}", "or", f"end.after:{prefilter_day}", ")",
        ]
    rows = export_rows(executable, ["rc.context=none", *filters], *time_filters, "export")
    known_titles = {row["uuid"]: row["description"] for row in rows if row.get("status") in OPEN_STATUSES}
    rows = filter_rows_by_search(rows, search_text)
    events = []
    window_end = end_day if has_range else None
    for row in rows:
        if event_filter == "updated":
            if row.get("status") in {"recurring", *CLOSED_STATUSES}:
                continue
            if (raw_mod := row.get("modified")) and raw_mod != row.get("entry"):
                if local := _in_recent_window(raw_mod, zone, start_day, window_end):
                    events.append(("Updated", "modified", local, row))
        elif spec := RECENT_EVENT_SPECS.get(event_filter):
            heading, field = spec
            status = row.get("status")
            if status == "recurring" or (event_filter in CLOSED_STATUSES and status != event_filter):
                continue
            if local := _in_recent_window(row.get(field), zone, start_day, window_end):
                events.append((heading, field, local, row))
        elif matched := recent_event(row, zone, start_day, window_end):
            events.append((*matched, row))
    events.sort(key=lambda item: (-item[2].timestamp(), item[3]["description"].casefold(), item[3]["uuid"]))
    selected = events[:limit]
    dependencies = dependency_titles(executable, [row for _, _, _, row in selected], known_titles=known_titles)
    now = datetime.now(timezone.utc)
    grouped = {heading: [] for heading in RECENT_SECTIONS}
    for heading, field, local, row in selected:
        details = task_details(row, zone, dependencies, include_records, include_meta=True, now=now)
        local_iso = local.isoformat()
        if include_records:
            details[field] = local_iso
        details.update(event_label=heading.casefold(), event_field=field, event_time=local_iso)
        grouped[heading].append(details)
    return {
        "days": effective_days, "count": len(events), "sections": grouped,
        **({"start_date": start_day.isoformat(), "end_date": end_day.isoformat()} if has_range else {}),
        **({"event": event_filter} if event_filter else {}),
        **({"search": search_text} if search_text else {}),
    }


STATUS_FILTER_TOKENS = frozenset({
    "+PENDING", "-PENDING", "+WAITING", "-WAITING",
    "+COMPLETED", "-COMPLETED", "+DELETED", "-DELETED",
    "+RECURRING", "-RECURRING", "+PARENT", "-PARENT",
})


def has_status_filter(tokens):
    return any(
        token.upper() in STATUS_FILTER_TOKENS
        or token.partition(":")[0].split(".", 1)[0].casefold() == "status"
        for token in tokens
    )


def filter_rows_by_search(rows, search_text):
    raw_terms = fold_text(search_text).split()
    if not raw_terms or not rows:
        return rows
    aliases = load_aliases()
    search_words = accent_folded_words(search_text)
    has_content = any(word not in STOPWORDS for word in search_words)
    term_checks = []
    for raw in raw_terms:
        subwords = accent_folded_words(raw)
        if subwords and has_content and all(word in STOPWORDS for word in subwords):
            continue
        content = [word for word in subwords if word not in STOPWORDS] or list(subwords)
        term_checks.append((raw, [(word, term_variants(word, aliases)) for word in content]))
    if not term_checks:
        return rows
    filtered = []
    for row in rows:
        notes = (a.get("description") or "" for a in (row.get("annotations") or ()) if isinstance(a, dict))
        haystack = fold_text(" ".join([
            row.get("description") or "", row.get("project") or "", *(row.get("tags") or ()), *notes,
        ]))
        haystack_terms = None
        matched = True
        for raw, word_checks in term_checks:
            if raw in haystack:
                continue
            if not word_checks:
                matched = False
                break
            if haystack_terms is None:
                haystack_terms = expanded_terms(accent_folded_words(haystack), aliases)
            if not all(word in haystack or (variants & haystack_terms) for word, variants in word_checks):
                matched = False
                break
        if matched:
            filtered.append(row)
    return filtered


def _readiness_query_report(
    executable, expression, effective_filters, open_rows, zone, limit, include_records, search_text,
):
    """Group matching open tasks into ready, blocked, waiting, and scheduled-later buckets."""
    now = datetime.now(timezone.utc)
    known_titles = {row["uuid"]: row["description"] for row in open_rows}
    ready_ids = (
        {row["uuid"] for row in export_rows(executable, ["rc.context=none", *effective_filters], "+PENDING", "+READY", "export")}
        if any(not is_waiting(row, now) for row in open_rows)
        else set()
    )
    dependencies = dependency_titles(executable, open_rows, known_titles=known_titles)
    buckets = {"ready": [], "blocked": [], "waiting": [], "scheduled_later": []}
    for row in open_rows:
        if is_waiting(row, now):
            buckets["waiting"].append(row)
        elif row["uuid"] in ready_ids:
            buckets["ready"].append(row)
        elif any(dep in dependencies for dep in row.get("depends", ())):
            buckets["blocked"].append(row)
        elif (scheduled := row.get("scheduled")) and parse_task_timestamp(scheduled) > now:
            buckets["scheduled_later"].append(row)
        else:
            buckets["ready"].append(row)
    buckets["ready"].sort(key=task_sort_key)
    buckets["blocked"].sort(key=task_sort_key)
    buckets["waiting"].sort(key=lambda row: (row.get("wait", ""), *task_sort_key(row)))
    buckets["scheduled_later"].sort(key=lambda row: (row.get("scheduled", ""), *task_sort_key(row)))
    labels = (
        ("ready", "Ready"),
        ("blocked", "Blocked"),
        ("waiting", "Waiting"),
        ("scheduled_later", "Scheduled later"),
    )
    result = {
        "filter": expression,
        "group_by": "readiness",
        "count": len(open_rows),
        "groups": {
            key: {
                "label": heading,
                "count": len(buckets[key]),
                "tasks": [
                    task_details(
                        row, zone, dependencies, include_records,
                        include_recurrence=True, include_meta=True, now=now,
                    )
                    for row in buckets[key][:limit]
                ],
            }
            for key, heading in labels
        },
    }
    if search_text:
        result["search"] = search_text
    return result


def query_report(executable, expression, zone, limit, include_records=False, search="", filters=None, group_by=""):
    if group_by not in ("", "readiness"):
        raise ValueError("group_by must be '' or 'readiness'.")
    search_text = search.strip()
    if not expression.strip():
        expression = OPEN_FILTER
    filters = label_filter(expression) if filters is None else filters
    if group_by == "readiness" and any(
        tok.upper() in {"+COMPLETED", "+DELETED", "+RECURRING"}
        or (tok.partition(":")[0].split(".", 1)[0].casefold() == "status"
            and tok.partition(":")[2].casefold() in {"completed", "deleted", "recurring"})
        for tok in filters
    ):
        raise ValueError("group_by='readiness' applies only to open tasks.")
    effective_filters = (
        filters if (not filters or has_status_filter(filters))
        else ["(", "+PENDING", "or", "+WAITING", ")", "(", *filters, ")"]
    )
    rows = export_rows(executable, ["rc.context=none", *effective_filters], "export")
    known_titles = {row["uuid"]: row["description"] for row in rows if row.get("status") in OPEN_STATUSES}
    rows = filter_rows_by_search(rows, search_text)
    if group_by == "readiness":
        open_rows = [row for row in rows if row.get("status") not in CLOSED_STATUSES]
        return _readiness_query_report(
            executable, expression, effective_filters, open_rows, zone, limit, include_records, search_text,
        )
    open_rows = [row for row in rows if row.get("status") not in CLOSED_STATUSES]
    closed_rows = [row for row in rows if row.get("status") in CLOSED_STATUSES]
    open_rows.sort(key=task_sort_key)
    closed_rows.sort(key=_closed_sort_key, reverse=True)
    rows = [*open_rows, *closed_rows]
    selected = rows[:limit]
    dependencies = dependency_titles(executable, selected, known_titles=known_titles)
    now = datetime.now(timezone.utc)
    result = {
        "filter": expression,
        "count": len(rows),
        "tasks": [task_details(row, zone, dependencies, include_records, include_recurrence=True, include_meta=True, now=now) for row in selected],
    }
    if search_text:
        result["search"] = search_text
    return result


def parse_project_timestamp(value, zone):
    """Parse a Taskwarrior or ISO timestamp into a local ISO string, or None."""
    if not isinstance(value, str) or not (raw := value.strip()):
        return None
    try:
        return parse_task_timestamp(raw, zone).isoformat()
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=zone or timezone.utc)
    return parsed.astimezone(zone).isoformat()


def projects_report(executable, filters, zone, today, limit=20, stale_days=30, include_records=False, flagged_only=False):
    """Summarize open projects with workload counts, next actions, and health flags."""
    scoped_project = _scoped_project(filters)
    if scoped_project:
        all_rows = export_rows(executable, ["rc.context=none", *filters, "-DELETED"], "export")
        open_rows = [row for row in all_rows if row.get("status") in OPEN_STATUSES]
    else:
        all_rows = []
        open_rows = export_rows(executable, ["rc.context=none", *filters], OPEN_FILTER, "export")
    empty = {"count": 0, "total_projects": 0, "flagged_only": flagged_only, "unassigned_count": 0, "projects": []}
    if not open_rows and not scoped_project:
        return empty
    glossary_projects = read_glossary(glossary_path()).get("projects", {})
    if not isinstance(glossary_projects, dict):
        glossary_projects = {}
    if not open_rows and not (scoped_project and (all_rows or isinstance(glossary_projects.get(scoped_project), dict))):
        return empty
    now = datetime.now(timezone.utc)
    waiting_ids = {row["uuid"] for row in open_rows if is_waiting(row, now)}
    non_waiting = [row for row in open_rows if row["uuid"] not in waiting_ids]
    ready_ids = {
        row["uuid"] for row in export_rows(executable, ["rc.context=none", *filters], "+PENDING", "+READY", "export")
    } if non_waiting else set()
    overdue_ids = {
        row["uuid"] for row in export_rows(executable, ["rc.context=none", *filters], *REPORTS["overdue"][1])
    } if any(row.get("due") for row in non_waiting) else set()
    open_titles = {row["uuid"]: row["description"] for row in open_rows}
    if filters:
        blocked_candidates = [row for row in non_waiting if row["uuid"] not in ready_ids]
        open_titles = dependency_titles(executable, blocked_candidates, known_titles=open_titles)
    stale_cutoff = today - timedelta(days=stale_days)
    grouped = {}
    unassigned_count = 0
    for row in open_rows:
        if name := row.get("project"):
            grouped.setdefault(name, []).append(row)
        else:
            unassigned_count += 1
    project_history = {}
    if scoped_project:
        for row in all_rows:
            if name := row.get("project"):
                grouped.setdefault(name, [])
                hist = project_history.setdefault(name, {"entries": [], "completed_count": 0})
                if entry := row.get("entry"):
                    hist["entries"].append(entry)
                if row.get("status") == "completed":
                    hist["completed_count"] += 1
        if not grouped and isinstance(glossary_projects.get(scoped_project), dict):
            grouped[scoped_project] = []
    summaries = []
    for name, rows in grouped.items():
        ready = sorted((row for row in rows if row["uuid"] in ready_ids), key=task_sort_key)
        overdue_count = sum(1 for row in rows if row["uuid"] in overdue_ids)
        waiting_count = sum(1 for row in rows if row["uuid"] in waiting_ids)
        blocked_count = sum(
            1 for row in rows
            if row["uuid"] not in ready_ids
            and row["uuid"] not in waiting_ids
            and any(dep in open_titles for dep in row.get("depends", ()))
        )
        non_waiting_days = [
            parse_task_timestamp(touched, zone).date()
            for row in rows
            if row["uuid"] not in waiting_ids and (touched := row.get("modified") or row.get("entry"))
        ]
        days_stale = None
        if non_waiting_days:
            latest_day = max(non_waiting_days)
            if latest_day <= stale_cutoff:
                days_stale = (today - latest_day).days
        meta_entry = glossary_projects.get(name)
        flags = [
            label for cond, label in (
                (rows and not ready, "no_next_action"),
                (blocked_count, "blocked"),
                (overdue_count, "overdue"),
                (days_stale is not None, "stale"),
                (not has_complete_metadata(meta_entry), "missing_metadata"),
            ) if cond
        ]
        summary = {
            "project": name, "open_count": len(rows), "ready_count": len(ready),
            "overdue_count": overdue_count, "waiting_count": waiting_count,
            "blocked_count": blocked_count, "flags": flags,
            "next_action": task_details(ready[0], zone, open_titles, include_records) if ready else None,
            **{k: v for k, v in zip(("meaning", "intention", "finish_condition"), _project_meta(meta_entry)) if v},
        }
        if isinstance(meta_entry, dict) and (first_obs := parse_project_timestamp(meta_entry.get("first_observed"), zone)):
            summary["first_observed"] = first_obs
        if scoped_project:
            hist = project_history.get(name, {"entries": [], "completed_count": 0})
            summary["completed_count"] = hist["completed_count"]
            if hist["entries"] and (earliest := parse_project_timestamp(min(hist["entries"]), zone)):
                summary["earliest_entry"] = earliest
        if days_stale is not None:
            summary["days_stale"] = days_stale
        summaries.append(summary)
    total_projects = len(summaries)
    if flagged_only:
        summaries = [item for item in summaries if item["flags"]]
    summaries.sort(key=lambda item: (-item["open_count"], -item["overdue_count"], item["project"].casefold(), item["project"]))
    result = {
        "count": len(summaries),
        "total_projects": total_projects,
        "flagged_only": flagged_only,
        "unassigned_count": unassigned_count,
        "projects": summaries[:limit],
    }
    if scoped_project:
        result["scoped_project"] = scoped_project
    return result


INSPECT_TIME_FIELDS = ("wait", "scheduled", "due", "until", "entry", "start", "end", "modified")
INSPECT_EXTRA_SKIP = frozenset({
    "id", "uuid", "description", "status", "project", "tags", "depends", "priority",
    "iter", "iter_type", "recur", "parent", "annotations", "urgency", "mask", "imask",
    *INSPECT_TIME_FIELDS,
})


def resolve_task_target(
    executable, open_rows, open_by_uuid, open_titles, zone,
    *, target_uuid=None, title="", include_closed=False, include_records=False, now=None,
):
    phrase = title.strip()
    if target_uuid:
        if row := open_by_uuid.get(target_uuid):
            matches = [row]
        else:
            matches = export_rows(executable, ["rc.context=none", f"uuid:{target_uuid}"], "export")[:1]
    else:
        matches = match_tasks(open_rows, phrase)
        if not matches and include_closed:
            closed_rows = export_rows(
                executable, ["rc.context=none", "(", "status:completed", "or", "status:deleted", ")"], "export",
            )
            closed_rows.sort(key=_closed_sort_key, reverse=True)
            matches = match_tasks(closed_rows, phrase)
    if not matches:
        return None, {"found": False, "task": None}
    if len(matches) > 1:
        return None, {
            "found": False,
            "ambiguous": True,
            "candidates": [row["description"] for row in matches],
            "matches": [
                task_details(
                    row, zone, open_titles, include_records,
                    include_recurrence=True, include_meta=True, now=now,
                )
                for row in matches
            ],
        }
    return matches[0], None


def _attach_active_series_recurrence(executable, row, details, zone):
    """For a completed iterative occurrence missing recurrence fields, attach its active successor's rule."""
    if (
        row.get("status") not in CLOSED_STATUSES
        or not row.get("iter_count")
        or any(row.get(k) for k in ("iter", "iter_type", "recur"))
    ):
        return
    matches = [
        item for item in export_rows(executable, ["rc.context=none", "status:iterative", "export"])
        if item.get("description") == row.get("description")
        and (not row.get("project") or item.get("project") == row.get("project"))
    ]
    if len(matches) != 1:
        return
    active = matches[0]
    if iter_rule := active.get("iter"):
        details["iter"] = display_iteration_rule(iter_rule, zone)
    for field in ("iter_type", "recur"):
        if value := active.get(field):
            details[field] = value
    if any(details.get(k) for k in ("iter", "iter_type", "recur")):
        details["recurrence_source"] = "active_occurrence"
        if note := RECURRENCE_TYPE_NOTES.get(details.get("iter_type", "")):
            details["recurrence_note"] = note


def inspect_details(row, zone, open_by_uuid, unlocks_by_uuid, include_records=False, now=None):
    open_titles = {uuid: item["description"] for uuid, item in open_by_uuid.items()}
    details = task_details(row, zone, open_titles, include_uuid=True, include_recurrence=True)
    if iter_type := details.get("iter_type"):
        if note := RECURRENCE_TYPE_NOTES.get(iter_type):
            details["recurrence_note"] = note
    if row.get("status") not in CLOSED_STATUSES:
        if is_waiting(row, now):
            details["waiting"] = True
        if (urgency := row.get("urgency")) is not None:
            details["urgency"] = round(float(urgency), 2)
    for field in ("until", "entry", "end", "modified"):
        if value := row.get(field):
            details[field] = parse_task_timestamp(value, zone).isoformat()
    if parent := row.get("parent"):
        details["parent"] = parent
    if unlocks_rows := unlocks_by_uuid.get(row["uuid"]):
        details["unlocks"] = [item["description"] for item in unlocks_rows]
        details["unlocks_refs"] = [
            {"uuid": item["uuid"], "description": item["description"]} for item in unlocks_rows
        ]
    if annotations := row.get("annotations"):
        notes = []
        for item in annotations:
            if not isinstance(item, dict):
                continue
            note = {"description": item.get("description", "")}
            if entry := item.get("entry"):
                note["entry"] = parse_task_timestamp(entry, zone).isoformat()
            notes.append(note)
        if notes:
            details["annotations"] = notes
    if include_records:
        for key, value in row.items():
            if key not in INSPECT_EXTRA_SKIP and key not in details:
                details[key] = value
    return details


def _export_open_rows_sorted(executable):
    """Export all open tasks without context filtering, ordered by Taskwarrior urgency."""
    rows = export_rows(executable, ["rc.context=none"], OPEN_FILTER, "export")
    rows.sort(key=task_sort_key)
    return rows


def inspect_report(executable, zone, target_uuid=None, title="", include_closed=False, include_records=False):
    phrase = title.strip()
    if not target_uuid and not phrase:
        raise ValueError("Provide a task uuid or title.")
    now = datetime.now(timezone.utc)
    if target_uuid:
        matches = export_rows(executable, ["rc.context=none", f"uuid:{target_uuid}"], "export")[:1]
        if not matches:
            return {"found": False, "task": None}
        row = matches[0]
        deps = row.get("depends", ())
        prereqs = export_by_uuids(executable, deps, OPEN_FILTER) if deps else []
        open_by_uuid = {item["uuid"]: item for item in prereqs}
        unlocks_by_uuid = {}
        if row.get("status") in OPEN_STATUSES:
            open_by_uuid[row["uuid"]] = row
            dependents = [
                item for item in export_rows(
                    executable, ["rc.context=none", OPEN_FILTER, f"depends.contains:{target_uuid}"], "export",
                )
                if target_uuid in item.get("depends", ())
            ]
            dependents.sort(key=task_sort_key)
            if dependents:
                unlocks_by_uuid[target_uuid] = dependents
        details = inspect_details(row, zone, open_by_uuid, unlocks_by_uuid, include_records, now=now)
        _attach_active_series_recurrence(executable, row, details, zone)
        return {"found": True, "task": details}
    open_rows = _export_open_rows_sorted(executable)
    open_by_uuid = {row["uuid"]: row for row in open_rows}
    open_titles = {uuid: row["description"] for uuid, row in open_by_uuid.items()}
    row, unresolved = resolve_task_target(
        executable, open_rows, open_by_uuid, open_titles, zone,
        target_uuid=target_uuid, title=phrase, include_closed=include_closed,
        include_records=include_records, now=now,
    )
    if unresolved is not None:
        return unresolved
    unlocks_by_uuid = {}
    if row["uuid"] in open_by_uuid:
        # open_rows is already urgency-sorted, so filtered dependents keep task_sort_key order.
        if dependents := [item for item in open_rows if row["uuid"] in item.get("depends", ())]:
            unlocks_by_uuid[row["uuid"]] = dependents
    details = inspect_details(row, zone, open_by_uuid, unlocks_by_uuid, include_records, now=now)
    _attach_active_series_recurrence(executable, row, details, zone)
    return {"found": True, "task": details}


def bfs_reach(starts, adj):
    seen = set()
    queue = deque(starts)
    while queue:
        node = queue.popleft()
        for nxt in adj.get(node, ()):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return seen


def shortest_root_path(target, prereqs):
    parent = {target: None}
    queue = deque([target])
    while queue:
        node = queue.popleft()
        for dep in prereqs.get(node, ()):
            if dep not in parent:
                parent[dep] = node
                if not prereqs.get(dep):
                    path = []
                    cur = dep
                    while cur is not None:
                        path.append(cur)
                        cur = parent[cur]
                    return path
                queue.append(dep)
    return []


def _resolve_dangling(executable, open_by_uuid, external_refs, scope_uuids=None):
    """Resolve external dependency references for tasks in scope_uuids (or all open tasks)."""
    scoped_refs = (
        {dep: tus for dep, task_uuids in external_refs.items()
         if (tus := [tu for tu in task_uuids if tu in scope_uuids])}
        if scope_uuids is not None else external_refs
    )
    if not scoped_refs:
        return []
    dangling = []
    fetched = {row["uuid"]: row for row in export_by_uuids(executable, scoped_refs)}
    for dep, task_uuids in scoped_refs.items():
        ext = fetched.get(dep)
        if ext and ext.get("status") == "completed":
            continue
        reason = ext.get("status", "missing") if ext else "missing"
        ext_desc = ext.get("description", "") if ext else ""
        for tu in task_uuids:
            row = open_by_uuid[tu]
            dangling.append({
                "task_uuid": tu,
                "task_description": row["description"],
                "project": row.get("project", ""),
                "prerequisite_uuid": dep,
                "prerequisite_description": ext_desc,
                "reason": reason,
            })
    dangling.sort(key=lambda d: (d["task_description"].casefold(), d["task_uuid"], d["prerequisite_uuid"]))
    return dangling


def dependency_graph(open_rows):
    open_by_uuid = {row["uuid"]: row for row in open_rows}
    prereqs = {u: [] for u in open_by_uuid}
    unlocks = {u: [] for u in open_by_uuid}
    external_refs = {}
    for row in open_rows:
        uid = row["uuid"]
        for dep in row.get("depends", ()):
            if dep in open_by_uuid:
                if dep not in prereqs[uid]:
                    prereqs[uid].append(dep)
                    unlocks[dep].append(uid)
            else:
                external_refs.setdefault(dep, []).append(uid)
    for deps in unlocks.values():
        deps.sort(key=lambda u: task_sort_key(open_by_uuid[u]))

    color = {}
    seen_cycles = set()
    cycles = []
    for start in sorted(open_by_uuid):
        if color.get(start):
            continue
        stack = [[start, 0]]
        color[start] = 1
        path = [start]
        while stack:
            node, idx = stack[-1]
            nbrs = prereqs[node]
            if idx < len(nbrs):
                stack[-1][1] = idx + 1
                nxt = nbrs[idx]
                state = color.get(nxt, 0)
                if state == 0:
                    color[nxt] = 1
                    path.append(nxt)
                    stack.append([nxt, 0])
                elif state == 1:
                    cyc = path[path.index(nxt):]
                    min_i = min(range(len(cyc)), key=cyc.__getitem__)
                    norm = tuple(cyc[min_i:] + cyc[:min_i])
                    if norm not in seen_cycles:
                        seen_cycles.add(norm)
                        cycles.append([*norm, norm[0]])
            else:
                color[node] = 2
                stack.pop()
                path.pop()
    cycle_nodes = {u for cyc in cycles for u in cyc}
    cycle_blocked = cycle_nodes | bfs_reach(cycle_nodes, unlocks)
    return {
        "open_by_uuid": open_by_uuid,
        "prereqs": prereqs,
        "unlocks": unlocks,
        "external_refs": external_refs,
        "cycles": cycles,
        "cycle_nodes": cycle_nodes,
        "cycle_blocked": cycle_blocked,
    }


def dependencies_report(executable, zone, target_uuid=None, title="", project="", limit=10, include_records=False):
    phrase = title.strip()
    open_rows = _export_open_rows_sorted(executable)
    open_by_uuid = {row["uuid"]: row for row in open_rows}
    open_titles = {u: row["description"] for u, row in open_by_uuid.items()}
    ref = lambda u: {"uuid": u, "description": open_titles[u]}

    now = datetime.now(timezone.utc)
    if target_uuid or phrase:
        row, unresolved = resolve_task_target(
            executable, open_rows, open_by_uuid, open_titles, zone,
            target_uuid=target_uuid, title=phrase, include_records=include_records, now=now,
        )
        if unresolved is not None:
            return {"mode": "task", **unresolved}
        u = row["uuid"]
        if u not in open_by_uuid:
            return {"mode": "task", "found": True, "task": {**task_details(row, zone, open_titles, include_uuid=True), "open": False}, "cycles": [], "dangling": []}
        graph = dependency_graph(open_rows)
        prereqs, unlocks = graph["prereqs"], graph["unlocks"]
        all_prereqs = bfs_reach([u], prereqs) - {u}
        root_ids = sorted((r for r in all_prereqs if not prereqs[r]), key=lambda r: task_sort_key(open_by_uuid[r]))
        relevant = {u} | all_prereqs
        details = task_details(row, zone, open_titles, include_uuid=True) if include_records else {
            "uuid": u, "description": row["description"], "status": row["status"], **({"project": row["project"]} if row.get("project") else {}),
        }
        waiting = is_waiting(row, now)
        return {
            "mode": "task", "found": True,
            "task": {
                **details, "open": True, "waiting": waiting,
                "actionable": not prereqs[u] and not waiting and u not in graph["cycle_blocked"],
                "in_cycle": u in graph["cycle_nodes"], "blocked_by_cycle": u in graph["cycle_blocked"],
                "root_prerequisites": [
                    {**ref(r), "status": open_by_uuid[r]["status"], **({"waiting": True} if is_waiting(open_by_uuid[r], now) else {})}
                    for r in root_ids
                ],
                "shortest_path": [ref(n) for n in shortest_root_path(u, prereqs)],
                "direct_prerequisites": [ref(n) for n in prereqs[u]], "total_prerequisites": len(all_prereqs),
                "direct_unlocks": [ref(n) for n in unlocks[u]], "total_unlocks": len(bfs_reach([u], unlocks) - {u}),
            },
            "cycles": [[ref(n) for n in cyc] for cyc in graph["cycles"] if any(n in relevant for n in cyc)],
            "dangling": _resolve_dangling(executable, open_by_uuid, graph["external_refs"], relevant),
        }

    graph = dependency_graph(open_rows)
    prereqs, unlocks = graph["prereqs"], graph["unlocks"]
    scoped = {u for u, row in open_by_uuid.items() if not project or row.get("project") == project}
    blockers = []
    for u in scoped:
        if not unlocks[u]:
            continue
        row = open_by_uuid[u]
        all_unlocks = bfs_reach([u], unlocks) - {u}
        readiness = (
            "in_cycle" if u in graph["cycle_nodes"] else "cycle_blocked" if u in graph["cycle_blocked"]
            else "waiting" if is_waiting(row, now) else "blocked" if prereqs[u] else "ready"
        )
        base = task_details(row, zone, open_titles, include_uuid=True) if include_records else {
            "uuid": u, "description": row["description"], **({"project": row["project"]} if row.get("project") else {}),
        }
        blockers.append({
            **base, "readiness": readiness,
            "direct_unlocks_count": len(unlocks[u]), "transitive_unlocks_count": len(all_unlocks),
            "direct_unlocks": [ref(n) for n in unlocks[u][:3]],
            "_sort": (-len(all_unlocks), -len(unlocks[u]), readiness != "ready", *task_sort_key(row)),
        })
    blockers.sort(key=lambda item: item.pop("_sort"))
    return {
        "mode": "overview", "project": project, "blocker_count": len(blockers), "blockers": blockers[:limit],
        "cycles": [[ref(n) for n in cyc] for cyc in graph["cycles"] if any(n in scoped for n in cyc)],
        "dangling": _resolve_dangling(executable, open_by_uuid, graph["external_refs"], scoped if project else None),
        "cycle_blocked_count": len(scoped & graph["cycle_blocked"]),
    }


HYGIENE_STOPWORDS = frozenset(
    "about add after all also and any are before buy call can change check clean clear complete could create "
    "date day days delete done due each edit email end every find finish fix for from get give have help "
    "into item just keep last later list look make may meet more most move need new next not note notes "
    "now off old one only open order other our out over pay plan put read ready remind reminder remove "
    "renew repair reply report review run save schedule scheduled see send set should some soon start still "
    "stop take task tasks tell than that the their them then there these they this those through time today "
    "tomorrow too try turn under until update use very wait waiting want was week weekly well were what "
    "when where which while who will with work would write year yet you your".split()
)


def _suggestion_tokens(text, *, split_delims=False):
    if not text:
        return set()
    cleaned = re.sub(r"['’]s\b", "", text.casefold())
    tokens = {
        raw for raw in re.findall(r"[^\W_]+", cleaned)
        if len(raw) >= 3 and raw not in HYGIENE_STOPWORDS
    }
    if split_delims:
        for part in re.split(r"[-_.]+", cleaned):
            for raw in re.findall(r"[^\W_]+", part):
                if len(raw) >= 3 and raw not in HYGIENE_STOPWORDS:
                    tokens.add(raw)
        full = cleaned.strip()
        if len(full) >= 3 and full not in HYGIENE_STOPWORDS:
            tokens.add(full)
    return tokens


def _task_suggestion_tokens(row):
    tokens = _suggestion_tokens(row.get("description", ""))
    for tag in row.get("tags", ()):
        tokens |= _suggestion_tokens(tag, split_delims=True)
    return tokens


def build_project_suggestion_index(open_rows, glossary):
    """Build per-project keyword evidence from project names, glossary meanings, and open tasks."""
    glossary_projects = glossary.get("projects", {})
    if not isinstance(glossary_projects, dict):
        glossary_projects = {}
    candidates = {row["project"] for row in open_rows if row.get("project")}
    candidates.update(
        name for name, entry in glossary_projects.items()
        if isinstance(entry, dict) and (entry.get("observed") is True or has_complete_metadata(entry))
    )
    name_tokens = {}
    meta_tokens = {}
    task_tokens = {}
    for proj in candidates:
        name_tokens[proj] = _suggestion_tokens(proj, split_delims=True)
        entry = glossary_projects.get(proj, {})
        if not isinstance(entry, dict):
            entry = {}
        meta_tokens[proj] = (
            _suggestion_tokens(entry.get("meaning", ""))
            | _suggestion_tokens(entry.get("finish_condition", ""))
        )
        task_tokens[proj] = set()
    for row in open_rows:
        proj = row.get("project")
        if not proj:
            continue
        task_tokens[proj].update(_task_suggestion_tokens(row))
    task_doc_freq = Counter()
    for tokens in task_tokens.values():
        task_doc_freq.update(tokens)
    return {
        "candidates": sorted(candidates),
        "name_tokens": name_tokens,
        "meta_tokens": meta_tokens,
        "task_tokens": task_tokens,
        "task_doc_freq": task_doc_freq,
    }


def suggest_project_for_task(row, index):
    """Return read-only project suggestion metadata for an unassigned task, if well supported."""
    if not index["candidates"]:
        return {}
    row_tokens = _task_suggestion_tokens(row)
    if not row_tokens:
        return {}
    ranked = []
    doc_freq = index["task_doc_freq"]
    for proj in index["candidates"]:
        name_hits = sorted(row_tokens & index["name_tokens"][proj])
        seen_hits = set(name_hits)
        meta_hits = sorted((row_tokens & index["meta_tokens"][proj]) - seen_hits)
        seen_hits.update(meta_hits)
        task_only = (row_tokens & index["task_tokens"][proj]) - seen_hits
        unique_hits = sorted(tok for tok in task_only if doc_freq[tok] == 1)
        shared_hits = sorted(tok for tok in task_only if doc_freq[tok] == 2)
        score = 4 * len(name_hits) + 2 * len(meta_hits) + 2 * len(unique_hits) + len(shared_hits)
        if score >= 2:
            reasons = name_hits + meta_hits + unique_hits + shared_hits
            ranked.append((score, proj, reasons))
    if not ranked:
        return {}
    ranked.sort(key=lambda item: (-item[0], item[1]))
    top_score = ranked[0][0]
    tied = [item for item in ranked if item[0] == top_score]
    if len(tied) == 1:
        return {
            "suggested_project": tied[0][1],
            "suggestion_reason": ", ".join(tied[0][2][:3]),
        }
    combined_reasons = []
    for _, _, reasons in tied[:3]:
        for term in reasons:
            if term not in combined_reasons:
                combined_reasons.append(term)
    return {
        "suggested_projects": [item[1] for item in tied[:3]],
        "suggestion_reason": ", ".join(combined_reasons[:3]),
    }


def hygiene_report(executable, filters, zone, today, due_days=7, stale_days=30, limit=10, include_records=False):
    """Audit open tasks for planning gaps, missing projects, staleness, and duplicates."""
    open_rows = export_rows(executable, ["rc.context=none", *filters], OPEN_FILTER, "export")
    now = datetime.now(timezone.utc)
    due_cutoff = today + timedelta(days=due_days)
    stale_cutoff = today - timedelta(days=stale_days)
    scoped_project = _scoped_project(filters)

    def details(row, **extra):
        item = task_details(row, zone, {}, include_records, include_meta=True, now=now)
        if extra:
            item.update(extra)
        return item

    due_unscheduled, scheduled_undated, no_project, stale, by_title = [], [], [], [], {}
    for row in open_rows:
        has_due, has_scheduled = bool(row.get("due")), bool(row.get("scheduled"))
        if has_due and not has_scheduled and parse_task_timestamp(row["due"], zone).date() <= due_cutoff:
            due_unscheduled.append(row)
        if has_scheduled and not has_due:
            scheduled_undated.append(row)
        if not scoped_project and not row.get("project"):
            no_project.append(row)
        if not is_waiting(row, now) and (touched := row.get("modified") or row.get("entry")):
            touched_day = parse_task_timestamp(touched, zone).date()
            if touched_day <= stale_cutoff:
                stale.append((touched, (today - touched_day).days, row))
        by_title.setdefault(" ".join(row["description"].casefold().split()), []).append(row)

    due_unscheduled.sort(key=lambda r: (r["due"], *task_sort_key(r)))
    scheduled_undated.sort(key=lambda r: (r["scheduled"], *task_sort_key(r)))
    no_project.sort(key=task_sort_key)
    stale.sort(key=lambda item: (item[0], item[2]["description"].casefold(), item[2]["uuid"]))
    duplicates = [
        {
            "title": group[0]["description"],
            "count": len(group),
            "tasks": [details(r) for r in sorted(group, key=lambda r: (r.get("entry", ""), r["uuid"]))],
        }
        for group in sorted(
            (g for g in by_title.values() if len(g) >= 2),
            key=lambda g: (-len(g), g[0]["description"].casefold()),
        )
    ]
    proj_index = build_project_suggestion_index(open_rows, read_glossary(glossary_path())) if (not scoped_project and no_project) else None
    return {
        "project": scoped_project, "due_days": due_days, "stale_days": stale_days,
        "counts": {
            "due_unscheduled": len(due_unscheduled), "scheduled_undated": len(scheduled_undated),
            "no_project": len(no_project), "stale": len(stale), "duplicates": len(duplicates),
        },
        "due_unscheduled": [details(r) for r in due_unscheduled[:limit]],
        "scheduled_undated": [details(r) for r in scheduled_undated[:limit]],
        "no_project": [details(r, **(suggest_project_for_task(r, proj_index) if proj_index else {})) for r in no_project[:limit]],
        "stale": [details(r, days_stale=days) for _, days, r in stale[:limit]],
        "duplicates": duplicates[:limit],
    }


def read_reports(executable, args):
    filters = task_filters(args)
    zone = configured_timezone()
    now = datetime.now(zone)
    today = now.date()
    expression = None
    parsed_filters = None
    if args.mode == "labels":
        expression = ("+PENDING" if args.filter is None else args.filter).strip() or "-DELETED"
        parsed_filters = label_filter(expression)
    elif args.mode == "query":
        expression = OPEN_FILTER if (args.filter is None or not args.filter.strip()) else args.filter
        parsed_filters = label_filter(expression)
    elif args.mode == "recent":
        _validate_recent_window(today, args.days, args.start, args.end, args.event)
    sync_before_report(executable, args.no_sync)
    if args.mode == "labels":
        return label_inventory(executable, args.kind, expression, filters=parsed_filters)
    if args.mode == "query":
        return query_report(
            executable, expression, zone, args.limit, args.task_records, args.search,
            filters=parsed_filters, group_by=args.group_by,
        )
    if args.mode == "inspect":
        return inspect_report(
            executable, zone, target_uuid=args.uuid, title=args.title,
            include_closed=args.include_closed, include_records=args.task_records,
        )
    if args.mode == "dependencies":
        return dependencies_report(
            executable, zone, target_uuid=args.uuid, title=args.title,
            project=args.project or "", limit=args.limit, include_records=args.task_records,
        )
    if args.mode == "recent":
        return recent_report(
            executable, filters, zone, today, args.days, args.limit, args.task_records, args.search,
            start_date=args.start, end_date=args.end, event=args.event,
        )
    if args.mode == "projects":
        return projects_report(
            executable, filters, zone, today, args.limit,
            stale_days=args.stale_days, include_records=args.task_records, flagged_only=args.flagged_only,
        )
    if args.mode == "hygiene":
        return hygiene_report(
            executable, filters, zone, today,
            due_days=args.days, stale_days=args.stale_days, limit=args.limit, include_records=args.task_records,
        )
    if args.mode == "deadlines":
        return deadline_report(executable, filters, zone, today, args.days, args.task_records)
    choice = configured_wip_choice(args.wip_limit) if (
        args.mode in ("weekly", "finish", "next") or (args.mode == "agenda" and args.reports is None)
    ) else None
    wip_limit = choice if isinstance(choice, int) else None
    if args.mode == "weekly":
        return weekly_review(executable, filters, args, zone, today, choice)
    action_filters = [f"-{tag}" for tag in (args.waiting_for_tag, args.someday_tag) if tag]
    if args.mode == "finish":
        active = export_rows(executable, filters, "+PENDING", "-WAITING", "+ACTIVE", "export")
        return finish_report(executable, filters, action_filters, active, zone, now, wip_limit, args.task_records)
    if args.mode == "next":
        rows = export_rows(executable, filters, "+READY", *action_filters, f"limit:{args.limit}", "export", "next")
        titles = [agenda_record(row, zone) if args.task_records else row["description"] for row in rows]
        if args.summary:
            report = {"tasks": titles, "overdue_count": len(overdue_rows(executable, filters))}
            if wip_limit is not None or (choice is None and not filters):
                active = export_rows(executable, filters, "+PENDING", "-WAITING", "+ACTIVE", "export")
                if wip_limit is not None:
                    wip = {"count": len(active), "limit": wip_limit,
                           "at_capacity": len(active) >= wip_limit}
                    if wip["at_capacity"]:
                        finish = finish_report(executable, filters, action_filters, active, zone, now, wip_limit, args.task_records)
                        wip["suggested_action"] = finish["suggested_action"]
                    report["work_in_progress"] = wip
                elif len(active) > SUGGESTED_WIP_LIMIT:
                    report["wip_limit_prompt"] = wip_limit_prompt(len(active))
            return report
        return titles

    agenda = {}
    omitted = {}
    seen = set()
    open_titles_cache = {}
    compact = args.reports is None
    if compact:
        late = overdue_rows(executable, filters)
        _seed_open_titles(open_titles_cache, late)
        seen.update(row["uuid"] for row in late)
        agenda["Overdue"] = overdue_summary(
            executable, late, zone, today, args.task_records, compact=True, open_titles_cache=open_titles_cache,
        )
        if hidden := len(late) - len(agenda["Overdue"]["tasks"]):
            omitted["Overdue"] = hidden
        selected = {"due", "scheduled", "active", "next"}
    else:
        selected = set(args.reports)

    active_count = 0
    for report, (heading, command) in REPORTS.items():
        if report not in selected:
            continue
        default_next = report == "next" and compact
        if report == "next":
            cap = args.limit
            if default_next:
                if wip_limit is not None:
                    cap = min(cap, max(0, wip_limit - active_count) + 2)
                bullets_so_far = (
                    len(agenda["Due today"])
                    + len(agenda["Scheduled today"])
                    + len(agenda["Overdue"]["tasks"])
                    + int(bool(omitted.get("Overdue")))
                    + len(agenda["In progress"])
                )
                cap = min(cap, max(0, AGENDA_MAX_BULLETS - bullets_so_far))
        else:
            cap = None
        if default_next and cap <= 0:
            agenda[heading] = []
            continue
        limit = [f"limit:{0 if default_next else args.limit}"] if report == "next" else []
        ready = ["+READY", *action_filters] if default_next else []
        rows = (overdue_rows(executable, filters) if report == "overdue" else
                export_rows(executable, filters, *ready, *limit, *command))
        if report == "due":
            rows.sort(key=lambda row: (row["due"], *task_sort_key(row)))
        elif report == "scheduled":
            rows.sort(key=lambda row: (row["scheduled"], *task_sort_key(row)))
        elif report == "active":
            active_count = len(rows)
            rows.sort(key=task_sort_key)
        unseen_rows = [row for row in rows if row["uuid"] not in seen]
        if args.task_records and report in ("due", "overdue"):
            _seed_open_titles(open_titles_cache, rows)
            dependencies = dependency_titles(executable, unseen_rows, open_titles_cache)
        else:
            dependencies = {}
        titles = []
        for row in unseen_rows:
            if row["uuid"] not in seen:
                titles.append(agenda_record(row, zone, dependencies) if args.task_records else row["description"])
                seen.add(row["uuid"])
        if cap is not None:
            titles = titles[:cap]
        agenda[heading] = titles
    if compact:
        ordered_agenda = {heading: agenda[heading] for heading in
                          ("Due today", "Scheduled today", "Overdue", "In progress", "Up next")}
        ordered_agenda["omitted"] = omitted
        return ordered_agenda
    return agenda


def markdown_text(value):
    value = escape_markdown(" ".join(value.splitlines())).replace("#", "\\#")
    return re.sub(r"^(\d{1,9})?([-+.)])(?=\s|$)", r"\1\\\2", value)


COMPACT_TASK_KEYS = (
    "uuid", "description", "blocked_by", "blocked_by_refs",
    "suggested_project", "suggested_projects", "suggestion_reason",
)
DEPENDENCY_TASK_KEYS = (
    "uuid", "description", "status", "project", "open", "waiting", "actionable",
    "in_cycle", "blocked_by_cycle", "root_prerequisites", "shortest_path",
    "direct_prerequisites", "total_prerequisites", "direct_unlocks", "total_unlocks",
)
DEPENDENCY_BLOCKER_KEYS = (
    "uuid", "description", "project", "readiness",
    "direct_unlocks_count", "transitive_unlocks_count", "direct_unlocks",
)
INSPECT_COMPACT_KEYS = (
    "uuid", "description", "status", "waiting",
    "iter", "iter_type", "recur", "recurrence_source", "recurrence_note",
    "blocked_by", "blocked_by_refs", "unlocks", "unlocks_refs",
)


def compact_task(row, include_details, keys=COMPACT_TASK_KEYS):
    return row if include_details else {key: row[key] for key in keys if key in row}


def display_date(value, field):
    from task_dates import format_date, format_time
    local = datetime.fromisoformat(value)
    result = format_date(local.date())
    if (field == "due" and (local.hour, local.minute, local.second) == (23, 59, 59)
            or not (local.hour or local.minute or local.second)):
        return result
    return f"{result} at {format_time(local)}"


def _timing_fields(row, fields):
    """Format present Taskwarrior timestamp fields as compact label/date strings."""
    parts = []
    for item in fields:
        field, label_text = item if isinstance(item, tuple) else (item, item)
        if value := row.get(field):
            parts.append(f"{label_text}: {display_date(value, field)}")
    return parts


def _append_more(bullets, hidden):
    """Append a standard overflow bullet when items were omitted."""
    if hidden > 0:
        bullets.append(f"- ... and {hidden} more")


def _meta_fields(row):
    """Format compact project, tag, and priority labels for a task."""
    fields = []
    if project := row.get("project"):
        fields.append(f"project: {inline_code(project)}")
    if tags := row.get("tags"):
        fields.append("tags: " + " ".join(inline_code(f"+{tag}") for tag in tags))
    if priority := row.get("priority"):
        fields.append(f"priority: {priority}")
    return fields


def _format_recurrence(task):
    """Format iterative or classic recurrence metadata for Markdown replies."""
    if iter_rule := task.get("iter"):
        return f"{task['iter_type']} {inline_code(iter_rule)}" if task.get("iter_type") else inline_code(iter_rule)
    if recur := task.get("recur"):
        return inline_code(recur)
    return None


def task_bullet(row, *, dates=False, age=False, meta=False, event=False, stale=False, recur=False):
    fields = []
    status = row.get("status")
    if meta:
        if status == "waiting" or row.get("waiting"):
            fields.append("status: waiting")
        elif status in CLOSED_STATUSES and (not event or row.get("event_field") != "end"):
            fields.append(f"status: {status}")
        fields.extend(_meta_fields(row))
    if recur and (rec_text := _format_recurrence(row)):
        fields.append(f"repeats: {rec_text}")
    if age:
        days = row["days_in_progress"]
        fields.append(f"in progress: {days} {'day' if days == 1 else 'days'}")
    if stale and "days_stale" in row:
        days = row["days_stale"]
        fields.append(f"untouched: {days} {'day' if days == 1 else 'days'}")
    candidates = [suggested] if (suggested := row.get("suggested_project")) else row.get("suggested_projects")
    if candidates:
        joined = " or ".join(inline_code(name) for name in candidates)
        reason = f" ({markdown_text(row['suggestion_reason'])})" if row.get("suggestion_reason") else ""
        fields.append(f"suggested: {joined}{reason}")
    if event and (when := row.get("event_time")):
        fields.append(f"{row['event_label']}: {display_date(when, row['event_field'])}")
    if dates:
        timing_fields = ["wait", "scheduled", "due"]
        if not event and status in CLOSED_STATUSES:
            timing_fields.append(("end", "deleted" if status == "deleted" else "completed"))
        fields.extend(_timing_fields(row, timing_fields))
    if (dates or age) and row.get("blocked_by"):
        fields.append("depends on: " + _format_titles(row["blocked_by"]))
    title = markdown_text(row["description"])
    return f"- {title}" + (" — " + " · ".join(fields) if fields else "")


def section(heading, bullets):
    return f"**{heading}**\n\n" + "\n".join(bullets)


def report_text(sections, empty="No matching tasks.", questions=()):
    text = "\n\n".join(sections) or empty
    if questions:
        text += "\n\n---\n\n" + questions[0]
    return text


def render_sections(report, include_details=False, dates=False):
    sections, records = [], {}
    omitted = dict(report.get("omitted", {}))
    for heading, rows in report.items():
        if heading == "omitted":
            continue
        if isinstance(rows, dict):
            total = rows["count"]
            rows = rows["tasks"]
            if total > len(rows):
                omitted[heading] = total - len(rows)
        records[heading] = [compact_task(row, include_details) for row in rows]
        if not rows:
            if dates:
                message = {"Due today": "No tasks due today.", "Overdue": "No overdue tasks.",
                           "Upcoming deadlines": "No upcoming deadlines."}[heading]
                sections.append(section(heading, [message]))
            continue
        bullets = [task_bullet(row, dates=dates) for row in rows]
        _append_more(bullets, omitted.get(heading, 0))
        sections.append(section(heading, bullets))
    if omitted or "omitted" in report:
        records["omitted"] = omitted
    return sections, records


def render_agenda(report, include_details=False, dates=False):
    """Build the ready-to-display agenda and retain verified references for follow-up."""
    sections, records = render_sections(report, include_details, dates)
    return {"agenda": records, "reply_to_user": report_text(sections)}


def wip_status(report):
    return f"{report['count']} in progress (advisory limit: {report['limit']})."


def recommendation(action):
    if action is None:
        return "No started task is currently available to finish or unblock."
    title = f"*{markdown_text(action['task'])}*"
    if action["action"] == "finish":
        return f"Finish {title} first."
    blockers = ", ".join(f"*{markdown_text(title)}*" for title in action["blocked_by"])
    return f"Unblock {title} by addressing {blockers}."


def render_next(report, include_details=False):
    sections = []
    if (wip := report.get("work_in_progress")) and wip["at_capacity"]:
        sections.extend([wip_status(wip), recommendation(wip["suggested_action"])])
    count = report["overdue_count"]
    sections.append(f"{count} overdue {'task' if count == 1 else 'tasks'}.")
    rows = report["tasks"]
    sections.append(section("Up next", [task_bullet(row) for row in rows]) if rows else "No available next actions.")
    prompt = report.get("wip_limit_prompt")
    return {**report, "tasks": [compact_task(row, include_details) for row in rows],
            "reply_to_user": report_text(sections, questions=[prompt["question"]] if prompt else [])}


def render_finish(report, include_details=False):
    rows = report["tasks"]
    sections = []
    if report["at_capacity"]:
        sections.append(wip_status(report))
    if rows:
        sections.append(recommendation(report["suggested_action"]))
        sections.append(section("In progress", [task_bullet(row, dates=True, age=True) for row in rows]))
    return {"work_in_progress": {**report, "tasks": [compact_task(row, include_details) for row in rows]},
            "reply_to_user": report_text(sections, "No tasks in progress.")}


def render_weekly(report, include_details=False):
    sections, records, questions = [], {}, []
    prompt = report.get("wip_limit_prompt")
    for heading, rows in report.items():
        if heading == "wip_limit_prompt":
            continue
        if heading == "Projects without an available next action":
            records[heading] = rows
            bullets = [f"- {inline_code(name)}" for name in rows]
        elif heading == "Finite projects to close out":
            records[heading] = rows  # Keep the closeout event available for the user's decision.
            bullets = [f"- {inline_code(row['project'])} — done when: {markdown_text(row['finish_condition'])}" for row in rows]
            questions.extend(f"Is {inline_code(row['project'])} finished, or still active?" for row in rows)
        else:
            records[heading] = [compact_task(row, include_details) for row in rows]
            bullets = [task_bullet(row, dates=heading != "Someday/Maybe") for row in rows]
        if bullets:
            sections.append(section(heading, bullets))
    response = {"review": records}
    if prompt:
        response["wip_limit_prompt"] = prompt
        questions.append(prompt["question"])
    response["reply_to_user"] = report_text(sections, "No tasks or projects need review.", questions)
    return response


def render_query(report, include_details=False):
    if report.get("group_by") == "readiness":
        sections, groups = [], {}
        for key, group in report["groups"].items():
            rows = group["tasks"]
            groups[key] = {
                "count": group["count"],
                "tasks": [compact_task(row, include_details) for row in rows],
            }
            if rows:
                bullets = [task_bullet(row, dates=True, meta=True, recur=True) for row in rows]
                _append_more(bullets, group["count"] - len(rows))
                sections.append(section(group["label"], bullets))
        result = {
            "filter": report["filter"],
            "group_by": "readiness",
            "count": report["count"],
            "groups": groups,
            "reply_to_user": report_text(sections, "No matching open tasks."),
        }
        if "search" in report:
            result["search"] = report["search"]
        return result
    rows = report["tasks"]
    bullets = [task_bullet(row, dates=True, meta=True, recur=True) for row in rows]
    _append_more(bullets, report["count"] - len(rows))
    return {
        **report,
        "tasks": [compact_task(row, include_details) for row in rows],
        "reply_to_user": "\n".join(bullets) if bullets else "No matching tasks.",
    }


def render_recent(report, include_details=False):
    sections, records = [], {}
    shown = 0
    for heading, rows in report["sections"].items():
        if not rows:
            continue
        shown += len(rows)
        records[heading] = [compact_task(row, include_details) for row in rows]
        bullets = [task_bullet(row, meta=True, event=True) for row in rows]
        sections.append(section(heading, bullets))
    if (hidden := report["count"] - shown) and sections:
        sections[-1] += f"\n- ... and {hidden} more"
    subject = f"{event_filter} tasks" if (event_filter := report.get("event")) else "task activity"
    if "start_date" in report and "end_date" in report:
        start_d, end_d = report["start_date"], report["end_date"]
        empty = f"No {subject} on {start_d}." if start_d == end_d else f"No {subject} between {start_d} and {end_d}."
    else:
        empty = f"No recent {subject}."
    return {
        "days": report["days"], "count": report["count"], "activity": records,
        "reply_to_user": report_text(sections, empty),
        **{key: report[key] for key in ("start_date", "end_date", "event", "search") if key in report},
    }


def render_projects(report, include_details=False):
    bullets = []
    compact = []
    scoped = bool(report.get("scoped_project"))
    for item in report["projects"]:
        fields = [f"{item['open_count']} open"]
        if item["overdue_count"]:
            fields.append(f"{item['overdue_count']} overdue")
        next_action = item["next_action"]
        if next_action is not None:
            if item["blocked_count"]:
                fields.append(f"{item['blocked_count']} blocked")
            timing = _timing_fields(next_action, ("scheduled", "due"))
            label_text = f"next: *{markdown_text(next_action['description'])}*"
            if timing:
                label_text += f" ({', '.join(timing)})"
            fields.append(label_text)
        elif item["open_count"]:
            reasons = [
                f"{count} {kind}"
                for count, kind in ((item["blocked_count"], "blocked"), (item["waiting_count"], "waiting"))
                if count
            ]
            fields.append("no ready action" + (f" ({', '.join(reasons)})" if reasons else ""))
        flags = set(item.get("flags", ()))
        if "stale" in flags:
            fields.append(f"stale ({item['days_stale']}d)")
        if "missing_metadata" in flags:
            fields.append("missing metadata")
        bullets.append(f"- {inline_code(item['project'])} — " + " · ".join(fields))
        if scoped:
            details = [markdown_text(item["meaning"])] if item.get("meaning") else []
            if intention := item.get("intention"):
                finish = item.get("finish_condition")
                details.append(f"finite (done when: {markdown_text(finish)})" if intention == "finite" and finish else intention)
            for key, prefix in (("earliest_entry", "earliest task: "), ("first_observed", "first observed: ")):
                if raw := item.get(key):
                    details.append(f"{prefix}{display_date(raw, 'entry')}")
            if completed := item.get("completed_count"):
                details.append(f"{completed} completed")
            if details:
                bullets.append("  - " + " · ".join(details))
        compact.append({
            **item,
            "next_action": compact_task(next_action, include_details) if next_action is not None else None,
        })
    _append_more(bullets, report["count"] - len(report["projects"]))
    empty_message = (
        "No flagged projects." if report.get("flagged_only") and report.get("total_projects")
        else "No open projects."
    )
    body = "\n".join(bullets) if bullets else empty_message
    if unassigned := report["unassigned_count"]:
        body += f"\n\nUnassigned (no project): {unassigned} open."
    result = {
        "count": report["count"],
        "unassigned_count": unassigned,
        "projects": compact,
        "reply_to_user": body,
    }
    if report.get("flagged_only"):
        result["flagged_only"] = True
    return result


def render_unresolved_task(report, include_details=False):
    if report.get("ambiguous"):
        matches = report["matches"]
        bullets = [task_bullet(row, dates=True, meta=True, recur=True) for row in matches]
        return {
            "found": False,
            "ambiguous": True,
            "candidates": report["candidates"],
            "matches": [compact_task(row, include_details) for row in matches],
            "reply_to_user": "Multiple tasks match:\n\n" + "\n".join(bullets),
        }
    if not report.get("task"):
        return {"found": False, "task": None, "reply_to_user": "No matching task found."}
    return None


def render_inspect(report, include_details=False):
    if unresolved := render_unresolved_task(report, include_details):
        return unresolved
    task = report["task"]
    lines = [f"**{markdown_text(task['description'])}**", ""]
    status_text = (
        "waiting" if task.get("waiting") and task["status"] == "pending"
        else f"{task['status']} (waiting)" if task.get("waiting") and task["status"] != "waiting"
        else task["status"]
    )
    meta_parts = [f"Status: {status_text}", *_meta_fields(task)]
    if (urgency := task.get("urgency")) is not None and task["status"] not in CLOSED_STATUSES:
        meta_parts.append(f"urgency: {urgency:g}")
    lines.append("- " + " · ".join(meta_parts))
    timing_parts = _timing_fields(task, ("wait", "scheduled", "due", "until"))
    if timing_parts:
        lines.append("- Timing: " + " · ".join(timing_parts))
    if rec_text := _format_recurrence(task):
        rec_extra = []
        if task.get("recurrence_source") == "active_occurrence":
            rec_extra.append("active occurrence")
        if rec_note := task.get("recurrence_note"):
            rec_extra.append(rec_note)
        suffix = f" ({' — '.join(rec_extra)})" if rec_extra else ""
        lines.append(f"- Recurrence: {rec_text}{suffix}")
    if blocked := task.get("blocked_by"):
        lines.append("- Depends on: " + _format_titles(blocked))
    if unlocks := task.get("unlocks"):
        lines.append("- Unlocks: " + _format_titles(unlocks))
    end_label = "deleted" if task["status"] == "deleted" else "completed"
    timeline_parts = _timing_fields(
        task, (("entry", "added"), ("start", "started"), ("end", end_label), ("modified", "updated")),
    )
    if timeline_parts:
        lines.append("- Timeline: " + " · ".join(timeline_parts))
    for note in task.get("annotations", ()):
        when = display_date(note["entry"], "entry") if note.get("entry") else ""
        prefix = f"Note ({when})" if when else "Note"
        lines.append(f"- {prefix}: {markdown_text(note.get('description', ''))}")
    compact = compact_task(task, include_details, INSPECT_COMPACT_KEYS)
    return {"found": True, "task": compact, "reply_to_user": "\n".join(lines)}


def _format_titles(items):
    """Format task titles or task dicts as comma-separated italicized Markdown."""
    return ", ".join(
        f"*{markdown_text(item['description'] if isinstance(item, dict) else item)}*"
        for item in items
    )


def _format_cycle(nodes):
    return " → ".join(f"*{markdown_text(node['description'])}*" for node in nodes)


def _dangling_target(item):
    if desc := item["prerequisite_description"]:
        return f"*{markdown_text(desc)}*"
    return inline_code(item["prerequisite_uuid"])


def render_dependencies(report, include_details=False):
    if report.get("mode") == "task":
        if unresolved := render_unresolved_task(report, include_details):
            return unresolved
        task = report["task"]
        lines = [f"**{markdown_text(task['description'])}**", ""]
        if not task.get("open", True):
            lines.append(f"- Status: {task['status']} (no open dependency chain).")
            return {"found": True, "task": compact_task(task, include_details), "reply_to_user": "\n".join(lines)}
        state = (
            "in dependency cycle" if task["in_cycle"]
            else "blocked by dependency cycle" if task["blocked_by_cycle"]
            else "ready" if task["actionable"]
            else "waiting" if task.get("waiting") or task["status"] == "waiting"
            else "blocked"
        )
        meta = [f"Status: {state}"]
        if project := task.get("project"):
            meta.append(f"project: {inline_code(project)}")
        lines.append("- " + " · ".join(meta))
        if roots := task["root_prerequisites"]:
            root_labels = [
                f"*{markdown_text(r['description'])}*"
                + (" (waiting)" if r.get("waiting") or r["status"] == "waiting" else "")
                for r in roots
            ]
            lines.append("- Start with: " + ", ".join(root_labels))
        if path := task["shortest_path"]:
            lines.append("- Shortest prerequisite path: " + _format_cycle(path))
        if direct := task["direct_prerequisites"]:
            lines.append(f"- Direct prerequisites ({len(direct)}): " + _format_titles(direct))
        if task["total_prerequisites"] > len(task["direct_prerequisites"]):
            lines.append(f"- Total open prerequisites: {task['total_prerequisites']}")
        if unlocks := task["direct_unlocks"]:
            suffix = f", ... and {len(unlocks) - 5} more" if len(unlocks) > 5 else ""
            lines.append(f"- Unlocks ({task['total_unlocks']} total, {len(unlocks)} direct): " + _format_titles(unlocks[:5]) + suffix)
        for cyc in report.get("cycles", ()):
            lines.append(f"- Cycle: {_format_cycle(cyc)}")
        lines.extend(
            f"- Dangling link on *{markdown_text(item['task_description'])}*: {_dangling_target(item)} ({item['reason']})"
            for item in report.get("dangling", ())
        )
        if len(lines) == 3 and not report.get("cycles") and not report.get("dangling"):
            lines.append("- No open prerequisites, dependents, cycles, or dangling links.")
        return {
            "found": True,
            "task": compact_task(task, include_details, DEPENDENCY_TASK_KEYS),
            "cycles": report.get("cycles", []),
            "dangling": report.get("dangling", []),
            "reply_to_user": "\n".join(lines),
        }

    sections = []
    if blockers := report["blockers"]:
        bullets = []
        for item in blockers:
            note = {"ready": "ready", "waiting": "waiting", "blocked": "blocked",
                    "in_cycle": "in cycle", "cycle_blocked": "blocked by cycle"}[item["readiness"]]
            context = f"{inline_code(project)}, {note}" if (project := item.get("project")) else note
            head = f"*{markdown_text(item['description'])}* ({context})"
            children = ", ".join(f"*{markdown_text(c['description'])}*" for c in item["direct_unlocks"])
            if item["direct_unlocks_count"] > len(item["direct_unlocks"]):
                children += f", +{item['direct_unlocks_count'] - len(item['direct_unlocks'])} more"
            bullets.append(
                f"- {head} — unlocks {item['transitive_unlocks_count']} total ({item['direct_unlocks_count']} direct): {children}"
            )
        _append_more(bullets, report["blocker_count"] - len(blockers))
        sections.append(section("Biggest blockers", bullets))
    if cycles := report["cycles"]:
        cyc_bullets = [f"- {_format_cycle(cyc)}" for cyc in cycles]
        if blocked_count := report["cycle_blocked_count"]:
            cyc_bullets.append(f"- {blocked_count} open {'task cannot' if blocked_count == 1 else 'tasks cannot'} become actionable until cycles are broken")
        sections.append(section("Dependency cycles", cyc_bullets))
    if dangling := report["dangling"]:
        sections.append(section("Dangling links", [
            f"- *{markdown_text(item['task_description'])}* — {_dangling_target(item)} ({item['reason']})"
            for item in dangling
        ]))
    scope_note = f" in {inline_code(report['project'])}" if report.get("project") else ""
    empty = f"No open dependencies, cycles, or dangling links{scope_note}."
    return {
        "project": report.get("project", ""),
        "blocker_count": report["blocker_count"],
        "blockers": [compact_task(item, include_details, DEPENDENCY_BLOCKER_KEYS) for item in report["blockers"]],
        "cycles": report["cycles"],
        "dangling": report["dangling"],
        "cycle_blocked_count": report["cycle_blocked_count"],
        "reply_to_user": report_text(sections, empty),
    }


def render_hygiene(report, include_details=False):
    """Render the open-task hygiene audit into concise Markdown."""
    sections = []
    counts = report["counts"]
    compact_report = {
        "project": report["project"],
        "due_days": report["due_days"],
        "stale_days": report["stale_days"],
        "counts": counts,
    }
    specs = (
        ("due_unscheduled", "Due soon without scheduled work", False),
        ("scheduled_undated", "Scheduled without a deadline", False),
        ("no_project", "Unassigned (no project)", False),
        ("stale", f"Stale ({report['stale_days']}+ days untouched)", True),
    )
    for key, heading, is_stale in specs:
        items = report[key]
        compact_report[key] = [compact_task(row, include_details) for row in items]
        if items:
            bullets = [task_bullet(row, dates=True, meta=True, stale=is_stale) for row in items]
            _append_more(bullets, counts[key] - len(items))
            sections.append(section(heading, bullets))
    dups = report["duplicates"]
    compact_report["duplicates"] = [
        {"title": g["title"], "count": g["count"], "tasks": [compact_task(t, include_details) for t in g["tasks"]]}
        for g in dups
    ]
    if dups:
        dup_bullets = [f"- *{markdown_text(g['title'])}* ({g['count']} open)" for g in dups]
        _append_more(dup_bullets, counts["duplicates"] - len(dups))
        sections.append(section("Possible duplicates", dup_bullets))
    scope_note = f" in {inline_code(report['project'])}" if report["project"] else ""
    compact_report["reply_to_user"] = report_text(sections, f"No hygiene issues found{scope_note}.")
    return compact_report


REPORT_RENDERERS = {
    "next": render_next,
    "finish": render_finish,
    "weekly": render_weekly,
    "query": render_query,
    "recent": render_recent,
    "projects": render_projects,
    "inspect": render_inspect,
    "dependencies": render_dependencies,
    "hygiene": render_hygiene,
}


def render_report(mode, report, include_details, selected_reports=None):
    if mode == "agenda":
        dates = bool(selected_reports and "overdue" in selected_reports
                     and set(selected_reports) <= {"due", "overdue"})
        result = render_agenda(report, include_details, dates)
        if dates:
            result["reports"] = result.pop("agenda")
        return result
    if mode == "deadlines":
        sections, records = render_sections(report, include_details, dates=True)
        return {"reports": records, "reply_to_user": report_text(sections)}
    renderer = REPORT_RENDERERS.get(mode)
    return renderer(report, include_details) if renderer is not None else report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("next", "agenda", "weekly", "deadlines", "finish", "labels", "query", "recent", "projects", "inspect", "dependencies", "hygiene", "set-wip-limit"))
    parser.add_argument("--filter", default=None, help="Taskwarrior filter for labels or query")
    parser.add_argument("--group-by", choices=("readiness",), default="", help="group query results by readiness")
    parser.add_argument("--search", default="", help="case-insensitive text search across description, project, tags, and annotations")
    parser.add_argument("--uuid", default=None, help="task UUID for inspect")
    parser.add_argument("--title", default="", help="task title or phrase for inspect")
    parser.add_argument("--include-closed", action="store_true", help="also search completed/deleted tasks in inspect")
    parser.add_argument("--kind", choices=("both", "projects", "tags"), default="both", help="which labels to list in the labels report")
    parser.add_argument("--no-sync", action="store_true", help="use a deliberately local-only database")
    parser.add_argument("--project", type=label)
    parser.add_argument("--tag", type=label, action="append", default=[])
    parser.add_argument("--limit", type=int, help="maximum number of next actions to show")
    parser.add_argument("--reports", nargs="+", choices=REPORTS)
    parser.add_argument("--task-records", action="store_true", help="include UUIDs and task details in reports")
    parser.add_argument("--render-report", "--render-agenda", action="store_true", help="include ready-to-display Markdown and task references")
    parser.add_argument("--summary", action="store_true", help="include the overdue count with next actions")
    parser.add_argument("--waiting-for-tag", type=label, default=os.environ.get("TASKSCOUT_WAITING_FOR_TAG"), help="existing tag for delegated follow-ups")
    parser.add_argument("--someday-tag", type=label, default=os.environ.get("TASKSCOUT_SOMEDAY_TAG"), help="existing tag for Someday/Maybe")
    parser.add_argument("--days", type=int, choices=range(366), default=None, metavar="0–365", help="days ahead for deadline/hygiene reports or back for recent activity")
    parser.add_argument("--start-date", "--start", dest="start", type=date.fromisoformat, help="inclusive YYYY-MM-DD start date for recent activity")
    parser.add_argument("--end-date", "--end", dest="end", type=date.fromisoformat, help="inclusive YYYY-MM-DD end date for recent activity")
    parser.add_argument("--event", choices=RECENT_EVENTS, default="", help="filter recent activity to one event type")
    parser.add_argument("--stale-days", type=int, default=30, help="untouched days threshold for hygiene and projects")
    parser.add_argument("--flagged-only", action="store_true", help="include only projects with health flags in projects")
    parser.add_argument("--wip-limit", type=wip_choice, help="positive work-in-progress limit or unlimited")
    args = parser.parse_args()
    include_details = args.task_records
    if args.render_report:
        args.task_records = True
        if args.mode == "next":
            args.summary = True
    if args.days is None:
        args.days = 7 if args.mode in {"recent", "hygiene"} else 0
    if args.mode == "recent" and args.days < 1:
        parser.error("--days must be at least 1 for recent")
    if args.mode != "recent" and (args.start is not None or args.end is not None or args.event):
        parser.error("--start-date, --end-date, and --event are only supported with recent")
    if args.group_by and args.mode != "query":
        parser.error("--group-by is only supported with query")
    if args.stale_days < 1:
        parser.error("--stale-days must be at least 1")
    if args.limit is None:
        args.limit = (
            AGENDA_NEXT_CAP if args.mode == "agenda" and args.reports is None
            else 20 if args.mode in {"query", "recent", "projects"}
            else 10 if args.mode in {"dependencies", "hygiene"}
            else 5
        )
    if args.limit < 1:
        parser.error("--limit must be positive")
    if args.mode in {"inspect", "dependencies"}:
        if args.uuid is not None:
            try:
                args.uuid = str(UUID(args.uuid))
            except ValueError:
                parser.error("--uuid must be a valid UUID")
        elif args.mode == "inspect" and not args.title.strip():
            parser.error("inspect requires --uuid or --title")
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
        if args.render_report:
            result = render_report(args.mode, result, include_details, args.reports)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, ZoneInfoNotFoundError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
