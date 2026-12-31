#!/usr/bin/env python3
"""Centralized, hardened runner for Taskwarrior CLI invocations."""

import re
import subprocess

ALLOWED_COMMANDS = frozenset({
    "add", "annotate", "count", "delete", "denotate", "done",
    "export", "history.daily", "import", "modify", "start", "stop", "sync",
})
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

_RC_TOKEN = re.compile(r"^rc[:.]", re.IGNORECASE)


def validate_task_args(args):
    """Reject disallowed Taskwarrior rc overrides and dangerous commands before '--'."""
    for token in args:
        if token == "--":
            break
        if _RC_TOKEN.match(token):
            if token not in ALLOWED_RC_OVERRIDES:
                raise ValueError(f"Disallowed Taskwarrior config override: {token!r}.")
            continue
        if token.casefold() in DENIED_COMMANDS:
            raise ValueError(f"Disallowed Taskwarrior command: {token!r}.")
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
