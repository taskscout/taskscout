#!/usr/bin/env python3
"""Read and maintain user-confirmed task lookup aliases in the private glossary."""

import argparse
from contextlib import contextmanager
import errno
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


def project_prompt_suppressed(entry, now):
    """Return whether a project already has complete metadata or an active snooze."""
    return has_complete_metadata(entry) or (isinstance(entry, dict) and entry.get("prompt_after", 0) > now)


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


def validate_tag_updates(add_tags=(), remove_tags=(), clear_tags=False, *, require_change=False):
    """Normalize and validate tag-update lists, returning (add, remove, error)."""
    cleaned_add = list(dict.fromkeys(tag.strip() for tag in (add_tags or ())))
    cleaned_remove = list(dict.fromkeys(tag.strip() for tag in (remove_tags or ())))
    if require_change and not cleaned_add and not cleaned_remove and not clear_tags:
        return [], [], "Provide add_tags, remove_tags, or clear_tags=true."
    if clear_tags and cleaned_remove:
        return [], [], "clear_tags cannot be combined with remove_tags."
    if overlap := sorted(set(cleaned_add) & set(cleaned_remove)):
        return [], [], "Cannot both add and remove the same tag(s): " + ", ".join(overlap) + "."
    invalid = [tag for tag in (*cleaned_add, *cleaned_remove) if not LABEL_PATTERN.fullmatch(tag)]
    if invalid:
        return [], [], "Invalid tag name(s) (omit '+' or '-'): " + ", ".join(invalid) + "."
    return cleaned_add, cleaned_remove, None


def task_error_detail(stderr, stdout="", fallback="Taskwarrior command failed."):
    """Extract clean Taskwarrior error text without config-override chatter."""
    lines = [
        line for line in stderr.splitlines()
        if line.strip() and not line.startswith("Configuration override rc.")
    ]
    return "\n".join(lines).strip() or stdout.strip() or fallback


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


def _split_filter_tokens(expression):
    """Split Taskwarrior filter tokens while separating unquoted parentheses."""
    tokens, buf = [], []
    quote = None
    in_token = False
    i, n = 0, len(expression)
    while i < n:
        ch = expression[i]
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < n:
                buf.append(expression[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            else:
                buf.append(ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            buf.append(expression[i + 1])
            in_token = True
            i += 2
            continue
        if ch in ("'", '"'):
            quote = ch
            in_token = True
        elif ch.isspace():
            if in_token:
                tokens.append("".join(buf))
                buf.clear()
                in_token = False
        elif ch in ("(", ")"):
            if in_token:
                tokens.append("".join(buf))
                buf.clear()
                in_token = False
            tokens.append(ch)
        else:
            buf.append(ch)
            in_token = True
        i += 1
    if quote is not None:
        raise ValueError("Unclosed quote in Taskwarrior filter.")
    if in_token:
        tokens.append("".join(buf))
    return tokens


def label_filter(expression):
    """Parse and validate a Taskwarrior filter expression without running Taskwarrior."""
    tokens = _split_filter_tokens(expression)
    if not tokens:
        raise ValueError("Provide a Taskwarrior filter, such as +PENDING or +COMPLETED end.after:sow.")
    normalized = []
    depth = 0
    expect_operand = True
    for token in tokens:
        if any(ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f for ch in token):
            raise ValueError("Control characters are not allowed in Taskwarrior filters.")
        if token == "(":
            depth += 1
            normalized.append(token)
            expect_operand = True
            continue
        if token == ")":
            if depth == 0:
                raise ValueError("Unmatched ')' in Taskwarrior filter.")
            if normalized and normalized[-1] == "(":
                raise ValueError("Empty parentheses in Taskwarrior filter.")
            if expect_operand:
                raise ValueError("Misplaced boolean operator in Taskwarrior filter.")
            depth -= 1
            normalized.append(token)
            expect_operand = False
            continue
        if token.lower() in {"and", "or", "xor"}:
            if expect_operand:
                raise ValueError("Misplaced boolean operator in Taskwarrior filter.")
            normalized.append(token.lower())
            expect_operand = True
            continue
        if re.fullmatch(r"[+-][\w][\w.-]*", token):
            normalized.append(token)
            expect_operand = False
            continue
        field = token.partition(":")[0].casefold()
        if (re.fullmatch(r"[a-zA-Z][\w.-]*:[^\r\n]*", token)
                and field.split(".", 1)[0] not in {"rc", "limit"}):
            normalized.append(token)
            expect_operand = False
            continue
        raise ValueError(f"Unsupported filter term {token!r}. Use tags or field:value filters.")
    if depth:
        raise ValueError("Unclosed '(' in Taskwarrior filter.")
    if expect_operand:
        raise ValueError("Misplaced boolean operator in Taskwarrior filter.")
    return normalized


def open_nofollow(path, flags, mode=0o600, *, label="file"):
    """Open path without following symlinks, raising ValueError on symlink targets."""
    if path.is_symlink():
        raise ValueError(f"Refusing to follow a symlinked {label}.")
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    try:
        return os.open(path, flags | nofollow, mode)
    except OSError as error:
        if error.errno in {errno.ELOOP, getattr(errno, "EMLINK", -1)}:
            raise ValueError(f"Refusing to follow a symlinked {label}.") from None
        raise


def open_lock_nofollow(lock_path, *, label="private glossary lock"):
    """Create/open an append-only lock file without following symlinks."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = open_nofollow(
        lock_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600, label=label,
    )
    return os.fdopen(fd, "a", encoding="utf-8")


def glossary_path():
    override = os.environ.get("TASKSCOUT_LABELS") or os.environ.get("TASKWARRIOR_SKILL_LABELS")
    if override:
        return Path(override).expanduser()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    path = config / "taskscout" / "labels.json"
    legacy = config / "taskwarrior-skill" / "labels.json"
    if path.exists() or path.is_symlink():
        return path
    return legacy if legacy.is_symlink() or legacy.is_file() else path


def read_glossary(path):
    try:
        fd = open_nofollow(path, os.O_RDONLY, label="private glossary")
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, "r", encoding="utf-8") as handle:
        glossary = json.load(handle)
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
    if path.is_symlink():
        raise ValueError("Refusing to follow a symlinked private glossary.")
    lock_path = path.with_suffix(".lock")
    # Share the inventory hook's lock so refreshes and updates preserve both.
    with open_lock_nofollow(lock_path, label="private glossary lock") as lock:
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


def resolve_alias(glossary, canonical, alias):
    """Validate and resolve a lookup alias pair against glossary."""
    target, source = words(canonical), words(alias)
    if not target or not source or source == target:
        raise ValueError("Provide two distinct action phrases.")
    aliases = alias_map(glossary)
    target = aliases.get(target, target)
    previous = aliases.get(source)
    if previous is not None and previous != target:
        raise ValueError("That alias already points to a different action.")
    return target, source, previous == target


def remember(canonical, alias):
    with edit_glossary() as glossary:
        target, source, already_saved = resolve_alias(glossary, canonical, alias)
        if already_saved:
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
