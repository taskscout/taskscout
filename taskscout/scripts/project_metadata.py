#!/usr/bin/env python3
"""Find active projects that need definitions and save confirmed metadata."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile

from lookup_aliases import glossary_path, read_glossary


def pending(review=False):
    limit = 3 if review else 1
    projects = read_glossary(glossary_path()).get("projects", {})
    rows = json.loads(subprocess.check_output(
        ["task", "rc.hooks=off", "rc.context=none", "rc.json.array=on", "export"],
        text=True, stderr=subprocess.PIPE, timeout=30,
    ))
    now = datetime.now(timezone.utc).timestamp()
    first_entries = {}
    for row in rows:
        name = row.get("project")
        if name and row.get("entry"):
            entry_time = row["entry"]
            first_entries[name] = min(first_entries.get(name, entry_time), entry_time)
    candidates = {}
    for row in rows:
        name = row.get("project")
        if not name or row["status"] not in ("pending", "waiting", "iterative", "recurring"):
            continue
        entry = projects.get(name, {})
        intention = entry.get("intention")
        if entry.get("meaning", "").strip() and (
            intention == "perpetual"
            or intention == "finite" and entry.get("finish_condition", "").strip()
        ):
            continue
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


def update(name, *, meaning=None, intention=None, finish_condition=None, snooze_days=None):
    if not name.strip():
        raise ValueError("Provide a project name.")
    if snooze_days is not None:
        if snooze_days < 1:
            raise ValueError("Snooze for at least one day.")
    else:
        meaning = (meaning or "").strip()
        finish_condition = (finish_condition or "").strip()
        if not meaning or intention not in ("finite", "perpetual"):
            raise ValueError("Provide a purpose and a finite or perpetual intention.")
        if (intention == "finite") != bool(finish_condition):
            raise ValueError("Supply a finish condition only for a finite project.")

    with edit_glossary() as glossary:
        entry = glossary.setdefault("projects", {}).setdefault(name, {})
        if snooze_days is None:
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


def confirm_closeout(name, event):
    with edit_glossary() as glossary:
        entry = glossary.get("projects", {}).get(name, {})
        if entry.get("intention") != "finite" or entry.get("closeout_prompted") != event:
            raise ValueError("That project closeout is no longer current.")
        entry["closeout_confirmed"] = event
    return {"name": name, "confirmed": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pending_parser = commands.add_parser("pending")
    pending_parser.add_argument("--review", action="store_true", help="show up to three definitions")
    save = commands.add_parser("save")
    save.add_argument("name")
    save.add_argument("meaning")
    save.add_argument("intention", choices=("finite", "perpetual"))
    save.add_argument("--finish-condition")
    closeout = commands.add_parser("closeout")
    closeout.add_argument("name")
    closeout.add_argument("event")
    snooze = commands.add_parser("snooze")
    snooze.add_argument("name")
    snooze.add_argument("--days", type=int, default=7)
    args = parser.parse_args()
    try:
        if args.command == "pending":
            result = pending(review=args.review)
        elif args.command == "save":
            result = update(args.name, meaning=args.meaning, intention=args.intention,
                            finish_condition=args.finish_condition)
        elif args.command == "closeout":
            result = confirm_closeout(args.name, args.event)
        else:
            result = update(args.name, snooze_days=args.days)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
