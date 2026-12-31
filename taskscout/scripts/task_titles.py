"""Validate task titles before a TaskScout write."""

import re


def validate_write_title(title):
    cleaned = title.strip()
    if not cleaned or any(ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f for ch in title):
        raise ValueError("Title must be a nonempty single line.")
    if re.search(r"\s*\(\s*done\s*\)\s*$", cleaned, re.IGNORECASE):
        raise ValueError("Use Taskwarrior completion status instead of appending '(done)' to a title.")
    return cleaned
