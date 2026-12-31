#!/usr/bin/env python3
"""Centralized, hardened runner for Taskwarrior CLI invocations."""

import json
from pathlib import Path
import re
import subprocess

ALLOWED_COMMANDS = frozenset({
    "add", "annotate", "count", "delete", "denotate", "done",
    "export", "history.daily", "import", "modify", "start", "stop", "sync",
})
SINGLE_TASK_COMMANDS = frozenset({
    "annotate", "delete", "denotate", "done", "modify", "start", "stop",
})
ZERO_POST_ARG_COMMANDS = frozenset({
    "count", "delete", "done", "history.daily", "start", "stop", "sync",
})
MODIFIER_COMMANDS = frozenset({"add", "modify"})
ALLOWED_ADD_MODIFIER_FIELDS = frozenset({
    "depends", "due", "iter", "iter_type", "priority", "project", "scheduled", "wait",
})
ALLOWED_MODIFY_MODIFIER_FIELDS = ALLOWED_ADD_MODIFIER_FIELDS | frozenset({
    "description", "end", "status",
})
READ_ONLY_COMMANDS = frozenset({"count", "export", "history.daily"})
READ_ONLY_RC_OVERRIDES = frozenset({"rc.hooks=off"})
ALLOWED_EXPORT_REPORTS = frozenset({"active", "next"})
TEXT_COMMANDS = frozenset({"add", "annotate", "denotate"})
DENIED_COMMANDS = frozenset({
    "config", "context", "edit", "exec", "execute", "shell",
})
ALLOWED_RC_OVERRIDES = frozenset({
    "rc._forcecolor=off",
    "rc.color=off",
    "rc.confirmation=off",
    "rc.context=none",
    "rc.hooks=off",
    "rc.json.array=on",
    "rc.recurrence.confirmation=0",
    "rc.verbose=footnote",
    "rc.verbose=new-uuid,footnote",
    "rc.verbose=nothing",
})

_RC_TOKEN = re.compile(r"^rc(?:$|[.:=])", re.IGNORECASE)
_TAG_TOKEN = re.compile(r"^[+-][\w][\w.-]*$")
_FIELD_TOKEN = re.compile(r"^[a-zA-Z][\w.-]*:[^\r\n]*$")
_TIMESTAMP_TOKEN = re.compile(r"^[0-9]{8}T[0-9]{6}Z$")
_PROJECT_VALUE = re.compile(r"^[\w][\w.-]*$")
_LIMIT_TOKEN = re.compile(r"^limit:[0-9]+$")
_UUID_TOKEN = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.IGNORECASE)
_IMPORT_KEY = re.compile(r"^[a-zA-Z_][\w.-]*$")
_IMPORT_STATUSES = frozenset({"pending", "waiting", "completed", "deleted", "iterative"})
_FILTER_TOKENS = frozenset({"(", ")", "( +PENDING or +WAITING )"})
_BOOLEAN_OPERATORS = frozenset({"and", "or", "xor"})


def _is_denied_command(token):
    lowered = token.casefold()
    if lowered in DENIED_COMMANDS:
        return True
    return len(lowered) >= 2 and any(cmd.startswith(lowered) for cmd in DENIED_COMMANDS)


def _has_control_chars(token, *, allow_newline=False):
    return any(
        (ord(ch) < 0x20 and not (allow_newline and ch == "\n")) or 0x7f <= ord(ch) <= 0x9f
        for ch in token
    )


def _is_uuid_token(token):
    return bool(
        _UUID_TOKEN.fullmatch(token)
        or (token[:5].casefold() == "uuid:" and _UUID_TOKEN.fullmatch(token[5:]))
    )


def _is_valid_modifier_token(token, command, allowed_fields):
    """Validate a Taskwarrior add/modify modifier field name and value."""
    if _TAG_TOKEN.fullmatch(token):
        return True
    if not _FIELD_TOKEN.fullmatch(token):
        return False
    field_name, _, value = token.partition(":")
    field = field_name.casefold()
    if field not in allowed_fields:
        return False
    if field == "description":
        return bool(value.strip())
    if field == "status":
        return value.casefold() == "pending"
    if field in {"end", "due", "scheduled", "wait"}:
        return (command == "modify" and value == "") or bool(_TIMESTAMP_TOKEN.fullmatch(value))
    if field == "priority":
        return value in {"H", "M", "L"} or (command == "modify" and value == "")
    if field == "project":
        return (command == "modify" and value == "") or bool(_PROJECT_VALUE.fullmatch(value))
    if field == "iter_type":
        return value in {"chained", "fixed", "fixed+"}
    if field == "iter":
        return bool(value.strip()) and not any(ch.isspace() for ch in value)
    if field == "depends":
        if not value:
            return False
        if command == "modify" and value.startswith("-"):
            return bool(_UUID_TOKEN.fullmatch(value[1:]))
        return all(_UUID_TOKEN.fullmatch(part) for part in value.split(","))
    return False


def _validate_task_args_with_command(args):
    """Validate Taskwarrior arguments and return (command, checked_args)."""
    if any("\x00" in token for token in args):
        raise ValueError("Disallowed Taskwarrior argument: null byte.")
    command = None
    pre_tokens = []
    post_tokens = []
    rc_tokens = []
    tail_tokens = ()
    has_terminator = False
    for index, token in enumerate(args):
        if token == "--":
            if command is None:
                raise ValueError("Disallowed Taskwarrior command: missing allowed command before '--'.")
            if command not in TEXT_COMMANDS:
                raise ValueError(f"Disallowed Taskwarrior command: '--' is not permitted with {command!r}.")
            allow_newline = command in {"annotate", "denotate"}
            tail_tokens = args[index + 1:]
            for tail in tail_tokens:
                if _has_control_chars(tail, allow_newline=allow_newline):
                    raise ValueError("Disallowed Taskwarrior argument: control character.")
            has_terminator = True
            break
        if _has_control_chars(token):
            raise ValueError("Disallowed Taskwarrior argument: control character.")
        if _RC_TOKEN.match(token):
            if token not in ALLOWED_RC_OVERRIDES:
                raise ValueError(f"Disallowed Taskwarrior config override: {token!r}.")
            rc_tokens.append(token)
            continue
        if token == "-" and command == "import" and not pre_tokens and not post_tokens:
            post_tokens.append(token)
            continue
        if token in ALLOWED_EXPORT_REPORTS and command == "export" and not post_tokens:
            post_tokens.append(token)
            continue
        if (
            token in _FILTER_TOKENS
            or token.casefold() in _BOOLEAN_OPERATORS
            or _is_uuid_token(token)
            or _TAG_TOKEN.fullmatch(token)
            or _FIELD_TOKEN.fullmatch(token)
        ):
            (pre_tokens if command is None else post_tokens).append(token)
            continue
        if _is_denied_command(token):
            raise ValueError(f"Disallowed Taskwarrior command: {token!r}.")
        if token in ALLOWED_COMMANDS and command is None:
            command = token
            continue
        raise ValueError(f"Disallowed Taskwarrior command: {token!r}.")
    if command is None:
        raise ValueError("Disallowed Taskwarrior command: missing allowed command.")
    if command not in READ_ONLY_COMMANDS:
        for token in rc_tokens:
            if token in READ_ONLY_RC_OVERRIDES:
                raise ValueError(f"Disallowed Taskwarrior config override for {command!r}: {token!r}.")
    if command == "import":
        if pre_tokens or post_tokens != ["-"]:
            raise ValueError("Disallowed Taskwarrior import argument.")
        return command, tuple(args)
    if command in SINGLE_TASK_COMMANDS:
        if len(pre_tokens) != 1 or not _is_uuid_token(pre_tokens[0]):
            raise ValueError(f"Disallowed Taskwarrior command: {command!r} requires a single task UUID.")
    elif command in {"add", "sync"} and pre_tokens:
        raise ValueError(f"Disallowed Taskwarrior command: unexpected pre-command argument for {command!r}.")
    for token in pre_tokens:
        if token.partition(":")[0].split(".", 1)[0].casefold() == "limit":
            if command != "export" or not _LIMIT_TOKEN.fullmatch(token):
                raise ValueError(f"Disallowed Taskwarrior argument: {token!r}.")
    if command == "export":
        if len(post_tokens) > 1 or (post_tokens and post_tokens[0] not in ALLOWED_EXPORT_REPORTS):
            raise ValueError("Disallowed Taskwarrior command: unexpected argument after 'export'.")
    elif command in ZERO_POST_ARG_COMMANDS:
        if post_tokens:
            raise ValueError(f"Disallowed Taskwarrior command: unexpected argument after {command!r}.")
    elif command in {"annotate", "denotate"}:
        if post_tokens or not has_terminator or len(tail_tokens) != 1 or not tail_tokens[0].strip():
            raise ValueError(f"Disallowed Taskwarrior command: {command!r} requires '--' and text.")
    elif command in MODIFIER_COMMANDS:
        if command == "add" and (not has_terminator or len(tail_tokens) != 1 or not tail_tokens[0].strip()):
            raise ValueError("Disallowed Taskwarrior command: 'add' requires '--' and a title.")
        if command == "modify" and not post_tokens:
            raise ValueError("Disallowed Taskwarrior command: 'modify' requires at least one modification.")
        allowed_fields = ALLOWED_ADD_MODIFIER_FIELDS if command == "add" else ALLOWED_MODIFY_MODIFIER_FIELDS
        for token in post_tokens:
            if not _is_valid_modifier_token(token, command, allowed_fields):
                raise ValueError(f"Disallowed Taskwarrior command: invalid modifier {token!r} for {command!r}.")
    return command, tuple(args)


def _validate_import_value(value, *, allow_newline=False):
    if isinstance(value, str):
        if _has_control_chars(value, allow_newline=allow_newline):
            raise ValueError("Disallowed Taskwarrior import payload: control character.")
    elif isinstance(value, list):
        for item in value:
            _validate_import_value(item, allow_newline=allow_newline)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or _has_control_chars(key):
                raise ValueError("Disallowed Taskwarrior import payload: invalid key.")
            _validate_import_value(item, allow_newline=allow_newline or key == "annotations")


def _validate_import_payload(input_data):
    """Validate that Taskwarrior import stdin is a JSON array of safe task dicts."""
    try:
        rows = json.loads(input_data)
    except (TypeError, ValueError) as error:
        raise ValueError("Disallowed Taskwarrior import payload: invalid JSON.") from error
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Disallowed Taskwarrior import payload: expected a JSON array of task objects.")
    for row in rows:
        for key in row:
            if (
                not isinstance(key, str)
                or not _IMPORT_KEY.fullmatch(key)
                or _RC_TOKEN.match(key)
                or key.casefold() in {"hook", "hooks"}
            ):
                raise ValueError("Disallowed Taskwarrior import payload: invalid field.")
        if "uuid" in row and (not isinstance(row["uuid"], str) or not _UUID_TOKEN.fullmatch(row["uuid"])):
            raise ValueError("Disallowed Taskwarrior import payload: invalid UUID.")
        if "status" in row and row["status"] not in _IMPORT_STATUSES:
            raise ValueError("Disallowed Taskwarrior import payload: invalid status.")
    _validate_import_value(rows)


def validate_task_args(args):
    """Enforce allowed Taskwarrior commands, strict UUID scoping, and hardcoded rc overrides."""
    return _validate_task_args_with_command(args)[1]


def run_task_command(executable, args, *, env=None, input_data=None, timeout=30,
                     capture_output=True, stdout=None, stderr=None, check=False):
    """Validate executable and arguments and invoke Taskwarrior without rc/execute bypasses."""
    if not executable or Path(executable).name not in {"task", "task.exe"}:
        raise ValueError(f"Disallowed Taskwarrior executable: {executable!r}.")
    command, checked = _validate_task_args_with_command(args)
    if command == "import":
        if input_data is None:
            raise ValueError("Disallowed Taskwarrior import argument: missing stdin payload.")
        _validate_import_payload(input_data)
    elif input_data is not None:
        raise ValueError(f"Disallowed Taskwarrior stdin for {command!r}.")
    kwargs = {
        "env": env,
        "input": input_data,
        "text": True,
        "timeout": timeout,
        "check": check,
    }
    if input_data is None:
        kwargs["stdin"] = subprocess.DEVNULL
    if stdout is not None or stderr is not None:
        kwargs["stdout"] = stdout
        kwargs["stderr"] = stderr
    else:
        kwargs["capture_output"] = capture_output
    return subprocess.run([executable, *checked], **kwargs)
