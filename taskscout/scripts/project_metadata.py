#!/usr/bin/env python3
"""Find active projects that need definitions and save confirmed metadata."""

import argparse
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lookup_aliases import glossary_path, read_glossary


OPEN_STATUSES = {"pending", "waiting", "iterative", "recurring"}


def task_rows(*filters):
    return json.loads(subprocess.check_output(
        ["task", "rc.hooks=off", "rc.context=none", "rc.json.array=on", *filters, "export"],
        text=True, stderr=subprocess.PIPE, timeout=30,
    ))


def has_complete_metadata(entry):
    """Return whether a project glossary entry has a purpose and complete intention."""
    if not isinstance(entry, dict):
        return False
    meaning = entry.get("meaning")
    intention = entry.get("intention")
    finish = entry.get("finish_condition")
    if not (isinstance(meaning, str) and meaning.strip()):
        return False
    if intention == "perpetual":
        return True
    return intention == "finite" and isinstance(finish, str) and bool(finish.strip())


def pending(review=False, project=None):
    limit = 3 if review else 1
    projects = read_glossary(glossary_path()).get("projects", {})
    rows = task_rows("project.is:" + project) if project else task_rows()
    now = datetime.now(timezone.utc).timestamp()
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
        if has_complete_metadata(entry):
            continue
        intention = entry.get("intention")
        if entry.get("prompt_after", 0) > now:
            continue
        if name not in candidates:
            candidates[name] = {
                "name": name,
                "meaning": entry.get("meaning", ""),
                "intention": intention,
                "finish_condition": entry.get("finish_condition", ""),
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
        zone_name = os.environ.get("TASKSCOUT_TIMEZONE")
        today = datetime.now(ZoneInfo(zone_name) if zone_name else None).date()
    return f"End of day on {date(today.year, 12, 31).isoformat()}"


def update(name, *, meaning=None, intention=None, finish_condition=None, snooze_days=None):
    if not name.strip():
        raise ValueError("Provide a project name.")
    if snooze_days is not None and snooze_days < 1:
        raise ValueError("Snooze for at least one day.")
    if snooze_days is None and all(value is None for value in (meaning, intention, finish_condition)):
        raise ValueError("Provide at least one project metadata field to update.")
    if not any(row.get("project") == name for row in task_rows("project.is:" + name)):
        raise ValueError(
            f"No task uses project {name!r}. Add or move a task with project={name!r} first, "
            "or look up the exact existing project name."
        )

    with edit_glossary() as glossary:
        entry = glossary.setdefault("projects", {}).setdefault(name, {})
        entry["observed"] = True
        if snooze_days is None:
            meaning = entry.get("meaning", "") if meaning is None else meaning.strip()
            previous_intention = entry.get("intention")
            if finish_condition is not None:
                finish_condition = resolve_finish_condition(finish_condition.strip())
            elif intention is None or intention == previous_intention:
                finish_condition = entry.get("finish_condition", "")
            intention = previous_intention if intention is None else intention
            if not meaning or intention not in ("finite", "perpetual"):
                raise ValueError("Provide a purpose and a finite or perpetual intention.")
            if (intention == "finite") != bool(finish_condition):
                raise ValueError("Supply a finish condition only for a finite project.")
            entry.update(meaning=meaning, intention=intention)
            entry.pop("prompt_after", None)
            entry.pop("finish_condition", None)
            if finish_condition:
                entry["finish_condition"] = finish_condition
        else:
            entry["prompt_after"] = (datetime.now(timezone.utc) + timedelta(days=snooze_days)).timestamp()
    return {"name": name, **entry}


@contextmanager
def edit_glossary():
    path = glossary_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        glossary = read_glossary(path)
        before = json.dumps(glossary, ensure_ascii=False, indent=2, sort_keys=True)
        yield glossary
        after = json.dumps(glossary, ensure_ascii=False, indent=2, sort_keys=True)
        if before == after:
            return
        staged = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
        try:
            with staged:
                staged.write(after + "\n")
            os.replace(staged.name, path)
        finally:
            Path(staged.name).unlink(missing_ok=True)


def save_tag_meaning(name, meaning, *, inferred=False):
    meaning = meaning.strip()
    if not name.strip() or not meaning:
        raise ValueError("Provide a tag name and a meaning.")
    if not any(name in row.get("tags", ()) for row in task_rows()):
        raise ValueError(f"No task uses tag {name!r}. Look up the exact existing tag name.")
    with edit_glossary() as glossary:
        if inferred and glossary.get("auto_labeling") is not True:
            raise ValueError("Automatic labeling is disabled in the private glossary.")
        entry = glossary.setdefault("tags", {}).setdefault(name, {})
        if inferred and (entry.get("meaning") or "").strip():
            return {"name": name, "meaning": entry["meaning"], "saved": False}
        entry.update(meaning=meaning, observed=True)
    return {"name": name, "meaning": meaning, "saved": True}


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
    resume = None
    if snooze:
        if days is not None and until is not None:
            raise ValueError("Choose either a number of days or a date.")
        zone_name = os.environ.get("TASKSCOUT_TIMEZONE")
        today = datetime.now(ZoneInfo(zone_name) if zone_name else None).date()
        resume = date.fromisoformat(until) if until else today + timedelta(days=7 if days is None else days)
        if resume <= today:
            raise ValueError("Choose a future snooze date.")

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
        else:
            result = update(args.name, snooze_days=args.days)
    except (OSError, ValueError, OverflowError, subprocess.SubprocessError, ZoneInfoNotFoundError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
