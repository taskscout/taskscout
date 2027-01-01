#!/usr/bin/env python3
"""Find active projects that need definitions and save confirmed metadata."""

import argparse
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import re
import subprocess
from zoneinfo import ZoneInfoNotFoundError

from lookup_aliases import (
    edit_glossary, glossary_path, project_prompt_suppressed, read_glossary, task_error_detail,
    validate_project_metadata_fields, validate_project_name, validate_tag_name,
)
from task_dates import configured_timezone, resolve_snooze_until
from task_runner import run_task_command


OPEN_STATUSES = {"pending", "waiting", "iterative", "recurring"}


def task_rows(*filters):
    result = run_task_command(
        "task",
        ("rc.hooks=off", "rc.context=none", "rc.json.array=on", *filters, "export"),
        timeout=30,
    )
    if result.returncode:
        raise ValueError(task_error_detail(result.stderr, result.stdout, "Taskwarrior export failed."))
    return json.loads(result.stdout)


def project_definition_question(name, meaning="", intention=None, finish_condition=""):
    """Build a concise user-facing question for whichever metadata fields are missing."""
    has_meaning = isinstance(meaning, str) and bool(meaning.strip())
    has_finish = isinstance(finish_condition, str) and bool(finish_condition.strip())
    if intention == "perpetual" or (intention == "finite" and has_finish):
        return f"What’s the `{name}` project for?"
    if intention == "finite":
        if has_meaning:
            return f"At what point will you consider the `{name}` project done?"
        return f"What’s the `{name}` project for — and at what point will you consider it done?"
    if has_meaning:
        return f"Is the `{name}` project perpetual, or at what point will you consider it done?"
    return f"What’s the `{name}` project for — and is it perpetual, or at what point will you consider it done?"


def pending(review=False, project=None):
    if project is not None:
        project, project_error = validate_project_name(project)
        if project_error:
            raise ValueError(project_error)
    limit = 3 if review else 1
    projects = read_glossary(glossary_path()).get("projects", {})
    now = datetime.now(timezone.utc).timestamp()
    if project:
        entry = projects.get(project, {})
        if project_prompt_suppressed(entry, now):
            return {"projects": [], "remaining": 0}
    rows = task_rows("project.is:" + project, "-DELETED") if project else task_rows("-DELETED", "project.any:")
    first_entries = {}
    for row in rows:
        name = row.get("project")
        if name and (not project or name == project) and row.get("entry"):
            entry_time = row["entry"]
            first_entries[name] = min(first_entries.get(name, entry_time), entry_time)
    candidates = {}
    for row in rows:
        name = row.get("project")
        if not name or (project and name != project) or row["status"] not in OPEN_STATUSES:
            continue
        entry = projects.get(name, {})
        if project_prompt_suppressed(entry, now):
            continue
        intention = entry.get("intention")
        if name not in candidates:
            meaning = entry.get("meaning", "")
            finish_condition = entry.get("finish_condition", "")
            candidates[name] = {
                "name": name,
                "meaning": meaning,
                "intention": intention,
                "finish_condition": finish_condition,
                "question": project_definition_question(name, meaning, intention, finish_condition),
                "examples": [],
            }
        examples = candidates[name]["examples"]
        if len(examples) < 3 and row["description"] not in examples:
            examples.append(row["description"])
    def recency(name):
        entry = projects.get(name, {})
        return entry.get("first_observed") or first_entries.get(name, "")

    ordered = sorted(candidates)
    ordered.sort(key=recency, reverse=True)
    return {
        "projects": [candidates[name] for name in ordered[:limit]],
        "remaining": max(0, len(ordered) - limit),
    }


def resolve_finish_condition(condition, today=None):
    ambiguous_year_end = re.fullmatch(
        r"(?:by |at )?(?:eoy|(?:the )?end of (?:the |this )?(?:calendar )?year(?: \(eoy\))?)\.?",
        condition,
        flags=re.IGNORECASE,
    )
    if not ambiguous_year_end:
        return condition
    if today is None:
        today = datetime.now(configured_timezone()).date()
    from task_dates import format_date
    return f"End of day on {format_date(date(today.year, 12, 31))}"


def _has_non_deleted_project_task(name):
    """Return whether any non-deleted Taskwarrior task currently belongs to project name."""
    return any(
        row.get("project") == name and row.get("status") != "deleted"
        for row in task_rows("project.is:" + name, "-DELETED")
    )


def merged_project_metadata(entry, *, meaning=None, intention=None, finish_condition=None):
    """Merge and validate supplied project metadata fields against an existing entry."""
    entry = entry if isinstance(entry, dict) else {}
    resolved_meaning = entry.get("meaning", "") if meaning is None else meaning.strip()
    previous_intention = entry.get("intention")
    if finish_condition is not None:
        resolved_finish = resolve_finish_condition(finish_condition.strip())
    elif intention is None or intention == previous_intention:
        resolved_finish = entry.get("finish_condition", "")
    else:
        resolved_finish = ""
    resolved_intention = previous_intention if intention is None else intention
    if not resolved_meaning or resolved_intention not in ("finite", "perpetual"):
        raise ValueError("Provide a purpose and a finite or perpetual intention.")
    if (resolved_intention == "finite") != bool(resolved_finish):
        raise ValueError("Supply a finish condition only for a finite project.")
    return resolved_meaning, resolved_intention, resolved_finish


def update(name, *, meaning=None, intention=None, finish_condition=None, snooze_days=None):
    name, name_error = validate_project_name(name)
    if name_error:
        raise ValueError(name_error)
    if snooze_days is not None and snooze_days < 1:
        raise ValueError("Snooze for at least one day.")
    if snooze_days is None:
        if error := validate_project_metadata_fields(meaning, intention, finish_condition):
            raise ValueError(error)
        projects = read_glossary(glossary_path()).get("projects")
        existing = projects.get(name, {}) if isinstance(projects, dict) else {}
        merged_project_metadata(
            existing, meaning=meaning, intention=intention, finish_condition=finish_condition,
        )
    has_task = _has_non_deleted_project_task(name)
    if snooze_days is not None and not has_task:
        raise ValueError(f"No task uses project {name!r}. Look up the exact existing project name.")

    with edit_glossary() as glossary:
        entry = glossary.setdefault("projects", {}).setdefault(name, {})
        if has_task:
            entry["observed"] = True
        else:
            entry.pop("observed", None)
        if snooze_days is None:
            meaning, intention, finish_condition = merged_project_metadata(
                entry, meaning=meaning, intention=intention, finish_condition=finish_condition,
            )
            entry.update(meaning=meaning, intention=intention)
            entry.pop("prompt_after", None)
            entry.pop("finish_condition", None)
            if finish_condition:
                entry["finish_condition"] = finish_condition
        else:
            entry["prompt_after"] = (datetime.now(timezone.utc) + timedelta(days=snooze_days)).timestamp()
    return {"name": name, **entry}


def delete(name):
    name, name_error = validate_project_name(name)
    if name_error:
        raise ValueError(name_error)
    if _has_non_deleted_project_task(name):
        raise ValueError(f"Project {name!r} still has non-deleted tasks. Clear or move them first.")
    with edit_glossary() as glossary:
        projects = glossary.get("projects")
        if not isinstance(projects, dict) or name not in projects:
            raise ValueError(f"No saved metadata for project {name!r}.")
        del projects[name]
    return {"name": name, "deleted": True, "reply_to_user": f"Deleted saved metadata for `{name}`."}


def save_tag_meaning(name, meaning, *, inferred=False):
    cleaned_name, name_error = validate_tag_name(name)
    meaning = meaning.strip()
    if name_error:
        raise ValueError(name_error)
    if not meaning:
        raise ValueError("Provide a tag name and a meaning.")
    if inferred and read_glossary(glossary_path()).get("auto_labeling") is not True:
        raise ValueError("Automatic labeling is disabled in the private glossary.")
    if not any(
        row.get("status") != "deleted" and cleaned_name in row.get("tags", ())
        for row in task_rows(f"+{cleaned_name}", "-DELETED")
    ):
        raise ValueError(f"No task uses tag {cleaned_name!r}. Look up the exact existing tag name.")
    with edit_glossary() as glossary:
        if inferred and glossary.get("auto_labeling") is not True:
            raise ValueError("Automatic labeling is disabled in the private glossary.")
        entry = glossary.setdefault("tags", {}).setdefault(cleaned_name, {})
        if inferred and (entry.get("meaning") or "").strip():
            return {"name": cleaned_name, "meaning": entry["meaning"], "saved": False}
        entry.update(meaning=meaning, observed=True)
    return {"name": cleaned_name, "meaning": meaning, "saved": True}


def closeout_cycle(rows):
    if any(row["status"] in OPEN_STATUSES for row in rows):
        return None
    closed = sorted((row["end"], row["uuid"]) for row in rows
                    if row["status"] in ("completed", "deleted") and row.get("end"))
    if not closed:
        return None
    end, uuid = closed[-1]
    fingerprint = sha256(json.dumps(closed).encode("utf-8")).hexdigest()
    return end, f"{end}/{fingerprint}", f"{end}/{uuid}"


def update_closeout(name, event, *, snooze=False, days=None, until=None):
    name, name_error = validate_project_name(name)
    if name_error:
        raise ValueError(name_error)
    resume = resolve_snooze_until(days, until) if snooze else None

    with edit_glossary() as glossary:
        entry = glossary.get("projects", {}).get(name, {})
        if entry.get("intention") != "finite" or not entry.get("finish_condition", "").strip():
            raise ValueError("That project closeout is no longer current.")
        rows = task_rows("project.is:" + name)
        cycle = closeout_cycle([row for row in rows if row.get("project") == name])
        if cycle is None or event not in cycle[1:]:
            raise ValueError("That project closeout is no longer current.")
        event = cycle[1]
        if snooze:
            if entry.get("closeout_confirmed") in cycle[1:]:
                raise ValueError("That project closeout is already confirmed.")
            entry["closeout_snooze"] = {"event": event, "until": resume.isoformat()}
        else:
            entry["closeout_confirmed"] = event
            entry.pop("closeout_snooze", None)
    if resume:
        return {"name": name, "snoozed_until": resume.isoformat()}
    return {"name": name, "confirmed": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pending_parser = commands.add_parser("pending")
    pending_parser.add_argument("--review", action="store_true", help="show up to three definitions")
    pending_parser.add_argument("--project", help="check only this exact active project")
    save = commands.add_parser("save")
    save.add_argument("name")
    save.add_argument("meaning", nargs="?")
    save.add_argument("intention", nargs="?", choices=("finite", "perpetual"))
    save.add_argument("--intention", dest="intention_override", choices=("finite", "perpetual"))
    save.add_argument("--finish-condition")
    tag = commands.add_parser("save-tag")
    tag.add_argument("name")
    tag.add_argument("meaning")
    tag.add_argument("--inferred", action="store_true")
    closeout = commands.add_parser("closeout")
    closeout.add_argument("name")
    closeout.add_argument("event")
    closeout_snooze = commands.add_parser("snooze-closeout")
    closeout_snooze.add_argument("name")
    closeout_snooze.add_argument("event")
    interval = closeout_snooze.add_mutually_exclusive_group()
    interval.add_argument("--days", type=int)
    interval.add_argument("--until-date", "--until", dest="until")
    snooze = commands.add_parser("snooze")
    snooze.add_argument("name")
    snooze.add_argument("--days", type=int, default=7)
    delete_cmd = commands.add_parser("delete")
    delete_cmd.add_argument("name")
    args = parser.parse_args()
    try:
        if args.command == "pending":
            result = pending(review=args.review, project=args.project)
        elif args.command == "save":
            result = update(args.name, meaning=args.meaning,
                            intention=args.intention_override or args.intention,
                            finish_condition=args.finish_condition)
            confirmation = [
                f"Saved `{result['name']}` as a {result['intention']} project.",
                f"- **Meaning** — {result['meaning']}",
            ]
            if finish_condition := result.get("finish_condition"):
                confirmation.append(f"- **Finish condition** — {finish_condition}")
            confirmation.insert(1, "")
            result["reply_to_user"] = "\n".join(confirmation)
        elif args.command == "save-tag":
            result = save_tag_meaning(args.name, args.meaning, inferred=args.inferred)
        elif args.command == "closeout":
            result = update_closeout(args.name, args.event)
        elif args.command == "snooze-closeout":
            result = update_closeout(args.name, args.event, snooze=True, days=args.days, until=args.until)
        elif args.command == "delete":
            result = delete(args.name)
        else:
            result = update(args.name, snooze_days=args.days)
    except (OSError, ValueError, OverflowError, subprocess.SubprocessError, ZoneInfoNotFoundError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
