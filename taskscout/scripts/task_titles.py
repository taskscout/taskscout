"""Validate task titles before a TaskScout write."""

import re


def validate_write_title(title):
    if not title.strip() or "\n" in title:
        raise ValueError("Title must be a nonempty single line.")
    if re.search(r"\s*\(\s*done\s*\)\s*$", title, re.IGNORECASE):
        raise ValueError("Use Taskwarrior completion status instead of appending '(done)' to a title.")
