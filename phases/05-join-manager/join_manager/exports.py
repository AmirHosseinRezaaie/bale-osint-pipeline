"""Progress JSON, result JSONL and failure reports for Phase 05."""
from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
from typing import Any

from .checkpoint import Checkpoint
from .input_loader import LoadedPlan
from .models import now_iso

GENERATED_BY = "bale-osint-pipeline/phase5"


def _atomic_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        if temporary.exists():
            temporary.unlink(missing_ok=True)


def append_result(path: Path, record: dict[str, Any]) -> None:
    """Append one join result line (no tokens are ever included)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())


def _session_counts(checkpoint: Checkpoint, session: str) -> dict[str, int]:
    counts = {
        "assigned": 0, "joined": 0, "already_member": 0, "dry_run": 0,
        "failed": 0, "rejected": 0, "pending": 0,
    }
    for item in checkpoint.session_groups(session):
        counts["assigned"] += 1
        status = str(item.get("status") or "pending")
        result = str(item.get("result") or "")
        if status == "success":
            if result == "JOINED":
                counts["joined"] += 1
            elif result == "ALREADY_MEMBER":
                counts["already_member"] += 1
            else:
                counts["dry_run"] += 1
        elif status == "rejected":
            counts["rejected"] += 1
        elif status == "failed":
            counts["failed"] += 1
        else:
            counts["pending"] += 1
    return counts


def build_progress(
    plan: LoadedPlan,
    checkpoint: Checkpoint,
    *,
    started_at: str,
    dry_run: bool,
    finished: bool,
) -> dict[str, Any]:
    sessions = []
    totals = {
        "assigned": 0, "joined": 0, "already_member": 0, "dry_run": 0,
        "failed": 0, "rejected": 0, "pending": 0,
    }
    for session in plan.sessions:
        counts = _session_counts(checkpoint, session.name)
        for key in totals:
            totals[key] += counts[key]
        sessions.append({"name": session.name, "enabled": session.enabled, **counts})
    totals["groups"] = totals["assigned"]
    return {
        "schema_version": 1,
        "generated_by": GENERATED_BY,
        "sessions": len(plan.sessions),
        "started_at": started_at,
        "updated_at": now_iso(),
        "finished": finished,
        "dry_run": dry_run,
        "plan": {
            "plan_id": plan.plan_id,
            "file": plan.path.name,
            "sha256": plan.sha256,
            "status": plan.status,
            "unassigned": plan.unassigned,
        },
        "totals": totals,
        "sessions_detail": sessions,
    }


def write_progress(path: Path, payload: dict[str, Any]) -> Path:
    path = path.expanduser().resolve()
    _atomic_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return path


def write_failed_csv(path: Path, checkpoint: Checkpoint, plan: LoadedPlan) -> Path:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["session", "group_key", "group_id", "username", "title",
                     "status", "result", "reason_code", "attempts"])
    session_order = {session.name: index for index, session in enumerate(plan.sessions)}
    records = sorted(
        (item for item in checkpoint.groups()
         if item.get("status") in {"failed", "rejected"}),
        key=lambda item: (session_order.get(str(item.get("session")), 10_000),
                          str(item.get("key"))),
    )
    for item in records:
        writer.writerow([
            item.get("session"), item.get("key"), item.get("group_id") or "",
            item.get("username") or "", item.get("title") or "",
            item.get("status"), item.get("result") or "",
            item.get("reason_code") or "", item.get("attempts") or 0,
        ])
    path = path.expanduser().resolve()
    _atomic_text(path, buffer.getvalue())
    return path
