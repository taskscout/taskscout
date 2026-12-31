#!/usr/bin/env python3
"""Centralized, hardened runner for Taskwarrior CLI invocations."""

import re
import subprocess

ALLOWED_COMMANDS = frozenset({
    "add", "annotate", "count", "delete", "denotate", "done",
    "export", "history.daily", "import", "modify", "start", "stop", "sync",
})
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
_UUID_TOKEN = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.IGNORECASE)
_FILTER_TOKENS = frozenset({"(", ")", "-", "( +PENDING or +WAITING )"})
_BOOLEAN_OPERATORS = frozenset({"and", "or", "xor"})


def _is_denied_command(token):
    lowered = token.casefold()
    if lowered in DENIED_COMMANDS:
        return True
    return len(lowered) >= 2 and any(cmd.startswith(lowered) for cmd in DENIED_COMMANDS)


def _has_control_chars(token):
    return any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in token)


def validate_task_args(args):
    """Enforce allowed Taskwarrior commands and hardcoded rc overrides before '--'."""
    if any("\x00" in token for token in args):
        raise ValueError("Disallowed Taskwarrior argument: null byte.")
    commands = []
    reports = []
    non_rc = []
    for token in args:
        if token == "--":
            if not commands:
                raise ValueError("Disallowed Taskwarrior command: missing allowed command before '--'.")
            if commands[0] not in TEXT_COMMANDS:
                raise ValueError(f"Disallowed Taskwarrior command: '--' is not permitted with {commands[0]!r}.")
            break
        if _has_control_chars(token):
            raise ValueError("Disallowed Taskwarrior argument: control character.")
        if _RC_TOKEN.match(token):
            if token not in ALLOWED_RC_OVERRIDES:
                raise ValueError(f"Disallowed Taskwarrior config override: {token!r}.")
            continue
        non_rc.append(token)
        if (
            token in _FILTER_TOKENS
            or token.casefold() in _BOOLEAN_OPERATORS
            or _UUID_TOKEN.fullmatch(token)
            or _TAG_TOKEN.fullmatch(token)
            or _FIELD_TOKEN.fullmatch(token)
        ):
            continue
        if _is_denied_command(token):
            raise ValueError(f"Disallowed Taskwarrior command: {token!r}.")
        if token in ALLOWED_COMMANDS:
            if commands:
                raise ValueError(f"Disallowed Taskwarrior command: {token!r}.")
            commands.append(token)
            continue
        if token in ALLOWED_EXPORT_REPORTS and commands == ["export"] and not reports:
            reports.append(token)
            continue
        raise ValueError(f"Disallowed Taskwarrior command: {token!r}.")
    if not commands:
        raise ValueError("Disallowed Taskwarrior command: missing allowed command.")
    if commands[0] == "import" and non_rc != ["import", "-"]:
        raise ValueError("Disallowed Taskwarrior import argument.")
    return tuple(args)


def run_task_command(executable, args, *, env=None, input_data=None, timeout=30,
                     capture_output=True, stdout=None, stderr=None, check=False):
    """Validate arguments and invoke Taskwarrior without exposing rc/execute bypasses."""
    checked = validate_task_args(args)
    kwargs = {
        "env": env,
        "input": input_data,
        "text": True,
        "timeout": timeout,
        "check": check,
    }
    if stdout is not None or stderr is not None:
        kwargs["stdout"] = stdout
        kwargs["stderr"] = stderr
    else:
        kwargs["capture_output"] = capture_output
    return subprocess.run([executable, *checked], **kwargs)
