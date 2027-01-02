"""Build opt-in, allowlist-based diagnostic bundles for user review."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import re

from task_reports import OPEN_FILTER, configured_wip_choice, export_rows
from task_dates import (
    configured_date_format,
    configured_time_format,
    configured_timezone,
    display_timestamp,
)

_SECRET_PATTERNS = (
    (re.compile(r"(?i)\b(authorization\s*[:=]\s*bearer\s+)\S+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(authorization\s*[:=]\s*)\S+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(sync\.encryption_secret\s*[:=]\s*)\S+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(client_id|secret|mcp_token|cmdock_token|token|password)(\s*[:=]\s*)\S+"), r"\1\2[REDACTED]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
)
_UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")


def scrub_secrets(text: str, uuid_map: dict[str, str] | None = None) -> str:
    """Redact credentials, emails, and raw task UUIDs from free-form text."""
    cleaned = text
    for pattern, repl in _SECRET_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)

    def _replace_uuid(match: re.Match[str]) -> str:
        raw = match.group(0).lower()
        if uuid_map is not None and raw in uuid_map:
            return uuid_map[raw]
        return "[REDACTED_UUID]"

    return _UUID_RE.sub(_replace_uuid, cleaned)


def _export_rows() -> list[dict]:
    executable = os.environ.get("TASKSCOUT_TASK_BIN", "task")
    return export_rows(executable, ["rc.context=none"], OPEN_FILTER, "export")


def _sanitize_task(row: dict, label: str, project_map: dict[str, str], zone, redact_titles: bool, uuid_map: dict[str, str]) -> dict:
    """Extract only allowlisted structural fields from a task record."""
    entry: dict = {"id": label, "status": row.get("status", "unknown")}
    if redact_titles:
        entry["title"] = label.replace("-", " ").capitalize()
    else:
        entry["title"] = scrub_secrets(str(row.get("description", "")), uuid_map)

    if project := row.get("project"):
        if redact_titles:
            if project not in project_map:
                project_map[project] = f"project-{len(project_map) + 1}"
            entry["project"] = project_map[project]
        else:
            entry["project"] = project

    if priority := row.get("priority"):
        entry["priority"] = priority

    for field in ("due", "wait", "scheduled", "entry", "modified", "end"):
        if value := row.get(field):
            entry[field] = display_timestamp(value, zone)

    if tags := row.get("tags"):
        entry["tag_count"] = len(tags)

    if annotations := row.get("annotations"):
        entry["annotation_count"] = len(annotations)

    if iter_rule := row.get("iter"):
        entry["iter"] = iter_rule
    if rec_type := row.get("iter_type"):
        entry["recurrence_type"] = rec_type

    deps = row.get("depends")
    if isinstance(deps, list):
        entry["depends_count"] = len(deps)
    elif isinstance(deps, str) and deps.strip():
        entry["depends_count"] = len([part for part in deps.split(",") if part.strip()])
    return entry


def build_diagnostics(
    *,
    include_tasks: bool = False,
    redact_titles: bool = True,
    task_uuids: list[str] | None = None,
    conversation_excerpt: str = "",
    max_tasks: int = 20,
    note: str = "",
    rows: list[dict] | None = None,
) -> dict:
    """Build a preview-only diagnostic bundle (Tier 0 metadata, optional Tier 1/2)."""
    if max_tasks < 1 or max_tasks > 100:
        raise ValueError("max_tasks must be between 1 and 100.")

    zone = configured_timezone()
    tz_name = getattr(zone, "key", str(zone))
    now_utc = datetime.now(timezone.utc)

    all_rows = rows if rows is not None else _export_rows()
    open_rows = [r for r in all_rows if r.get("status") in {"pending", "waiting"}]
    waiting_rows = [r for r in all_rows if r.get("status") == "waiting"]
    recurring_rows = [r for r in all_rows if r.get("status") == "recurring" or r.get("iter")]

    overdue_count = 0
    for r in open_rows:
        due = r.get("due")
        if isinstance(due, str) and len(due) >= 16:
            try:
                if datetime.strptime(due, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc) < now_utc:
                    overdue_count += 1
            except ValueError:
                pass

    tier = 0
    bundle: dict = {
        "generated_at": now_utc.isoformat(timespec="seconds"),
        "timezone": tz_name,
        "date_format": configured_date_format(),
        "time_format": configured_time_format(),
        "wip_limit": configured_wip_choice(None),
        "counts": {
            "open": len(open_rows),
            "waiting": len(waiting_rows),
            "overdue": overdue_count,
            "recurring": len(recurring_rows),
        },
    }

    uuid_map: dict[str, str] = {}
    project_map: dict[str, str] = {}
    if include_tasks:
        tier = 1
        wanted = {str(u).lower() for u in task_uuids} if task_uuids else None
        selected = [
            r for r in all_rows
            if wanted is None or str(r.get("uuid", "")).lower() in wanted
        ][:max_tasks]
        for idx, r in enumerate(selected, 1):
            raw_uuid = str(r.get("uuid", "")).lower()
            if raw_uuid:
                uuid_map[raw_uuid] = f"task-{idx}"
        bundle["redacted_titles"] = bool(redact_titles)
        bundle["tasks"] = [
            _sanitize_task(r, f"task-{idx}", project_map, zone, redact_titles, uuid_map)
            for idx, r in enumerate(selected, 1)
        ]

    if conversation_excerpt.strip():
        tier = 2
        bundle["conversation_excerpt"] = scrub_secrets(conversation_excerpt.strip(), uuid_map)

    if note.strip():
        bundle["user_note"] = scrub_secrets(note.strip(), uuid_map)

    lines = [
        "**Diagnostic Bundle (Preview Only — Not Sent)**",
        "",
        f"- Tier: {tier}",
        f"- Time zone: {bundle['timezone']}",
        f"- Date format: {bundle['date_format']}",
        f"- Time format: {bundle['time_format']}",
        f"- WIP limit: {bundle['wip_limit'] if bundle['wip_limit'] is not None else 'not set'}",
        f"- Counts: {bundle['counts']['open']} open, {bundle['counts']['overdue']} overdue, {bundle['counts']['waiting']} waiting, {bundle['counts']['recurring']} recurring",
        "",
        "```json",
        json.dumps(bundle, indent=2),
        "```",
        "",
        "Review the bundle above before sharing it with support — nothing is transmitted automatically.",
    ]
    return {
        "status": "ok",
        "tier": tier,
        "preview_only": True,
        "bundle": bundle,
        "reply_to_user": "\n".join(lines),
    }
