#!/usr/bin/env python3
"""Read and maintain user-confirmed task lookup aliases in the private glossary."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import sys
import tempfile

BUILTIN = {
    "register": (
        "enroll", "enrol", "enrolled", "enrolling", "enrolment", "enrollment",
        "registered", "registering", "registration",
    ),
}
CONNECTORS = {"for", "in", "into", "the", "that", "this"}
LABEL_PATTERN = re.compile(r"[\w][\w.-]*")
CLEAR_VALUES = frozenset({"clear", "none"})


def is_clear_value(value, *, allow_empty=False):
    """Return True when a user-supplied field value requests clearing."""
    cleaned = value.strip().casefold()
    return cleaned in CLEAR_VALUES or (allow_empty and not cleaned)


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


def is_predefined_project(entry):
    """Return whether a project entry has complete metadata and no observed tasks."""
    return isinstance(entry, dict) and entry.get("observed") is not True and has_complete_metadata(entry)


def validate_label_name(name, kind):
    """Normalize and validate a Taskwarrior project, tag, or label name."""
    cleaned = name.strip()
    if not cleaned:
        return "", f"Provide a {kind} name."
    if not LABEL_PATTERN.fullmatch(cleaned):
        suffix = " (omit '+' or '-')" if kind == "tag" else ""
        return "", f"Invalid {kind} name{suffix}: {cleaned}."
    return cleaned, None


def validate_project_name(name):
    """Normalize and validate a Taskwarrior project name, returning (cleaned, error)."""
    return validate_label_name(name, "project")


def validate_tag_name(name):
    """Normalize and validate a Taskwarrior tag name, returning (cleaned, error)."""
    return validate_label_name(name, "tag")


def validate_project_metadata_fields(meaning=None, intention=None, finish_condition=None):
    """Validate supplied project metadata fields before querying Taskwarrior."""
    if all(value is None for value in (meaning, intention, finish_condition)):
        return "Provide at least one project metadata field to update."
    if meaning is not None and not meaning.strip():
        return "Provide a purpose and a finite or perpetual intention."
    cleaned_finish = finish_condition.strip() if finish_condition is not None else None
    if (intention == "perpetual" and cleaned_finish) or (
        intention == "finite" and finish_condition is not None and not cleaned_finish
    ):
        return "Supply a finish condition only for a finite project."
    return None


def defined_projects(glossary):
    """Return project names that have complete saved metadata."""
    projects = glossary.get("projects")
    if not isinstance(projects, dict):
        return set()
    return {name for name, entry in projects.items() if has_complete_metadata(entry)}


def words(text):
    return tuple(re.findall(r"[^\W_]+", text.casefold()))


def glossary_path():
    override = os.environ.get("TASKSCOUT_LABELS") or os.environ.get("TASKWARRIOR_SKILL_LABELS")
    if override:
        return Path(override).expanduser()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    path = config / "taskscout" / "labels.json"
    legacy = config / "taskwarrior-skill" / "labels.json"
    return legacy if not path.exists() and legacy.is_file() else path


def read_glossary(path):
    try:
        glossary = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(glossary, dict):
        raise ValueError("The private TaskScout glossary must contain a JSON object.")
    return glossary


def alias_map(glossary):
    groups = glossary.get("lookup_aliases", {})
    if not isinstance(groups, dict):
        raise ValueError("lookup_aliases must map a preferred phrase to a list of phrases.")
    aliases = {}
    for entries in (BUILTIN, groups):
        for canonical, variants in entries.items():
            target = words(canonical)
            if not target or not isinstance(variants, (list, tuple)):
                raise ValueError("Invalid task lookup alias group.")
            target = aliases.get(target, target)
            for phrase in (canonical, *variants):
                source = words(phrase) if isinstance(phrase, str) else ()
                if not source or aliases.get(source, target) != target:
                    raise ValueError(f"Empty or conflicting task lookup alias in {canonical!r}.")
                aliases[source] = target
    return aliases


def alias_key(tokens, aliases):
    """Normalize a recognized opening action, keeping the person and subject."""
    for width in range(min(len(tokens), max(map(len, aliases), default=0)), 0, -1):
        if canonical := aliases.get(tokens[:width]):
            rest = tuple(word for word in tokens[width:] if word not in CONNECTORS)
            return canonical + rest
    return None


@contextmanager
def edit_glossary():
    """Lock, read, and atomically update the private glossary when modified."""
    path = glossary_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Share the inventory hook's lock so refreshes and updates preserve both.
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


def remember(canonical, alias):
    target, source = words(canonical), words(alias)
    if not target or not source or source == target:
        raise ValueError("Provide two distinct action phrases.")
    with edit_glossary() as glossary:
        aliases = alias_map(glossary)
        target = aliases.get(target, target)
        previous = aliases.get(source)
        if previous is not None and previous != target:
            raise ValueError("That alias already points to a different action.")
        if previous == target:
            return {"saved": False, "canonical": " ".join(target), "alias": " ".join(source)}
        groups = glossary.setdefault("lookup_aliases", {})
        variants = groups.setdefault(" ".join(target), [])
        variants.append(" ".join(source))
        alias_map(glossary)
    return {"saved": True, "canonical": " ".join(target), "alias": " ".join(source)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("canonical", help="preferred action phrase")
    parser.add_argument("alias", help="equivalent action phrase confirmed by the user")
    args = parser.parse_args()
    try:
        print(json.dumps(remember(args.canonical, args.alias), ensure_ascii=False))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
