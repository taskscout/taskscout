"""Validate task titles before a TaskScout write."""

import re


def validate_write_title(title):
    cleaned = title.strip()
    if not cleaned or "\n" in title or "\r" in title:
        raise ValueError("Title must be a nonempty single line.")
    if re.search(r"\s*\(\s*done\s*\)\s*$", cleaned, re.IGNORECASE):
        raise ValueError("Use Taskwarrior completion status instead of appending '(done)' to a title.")
    return cleaned
