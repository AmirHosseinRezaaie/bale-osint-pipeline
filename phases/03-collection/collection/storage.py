"""Private raw storage and final JSON export for collected messages."""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_UNSAFE_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def sanitize_name(value: str) -> str:
    """Turn a target identifier into a safe file name component."""
    raw = (value or "").strip()
    cleaned = _UNSAFE_RE.sub("_", raw).strip("._")
    if not cleaned or cleaned in {".", ".."}:
        return "target_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
    return cleaned[:80]


def raw_messages_path(raw_dir: Path, target: str, group_id: int) -> Path:
    return raw_dir / sanitize_name(target) / f"{int(group_id)}.jsonl"


def target_json_path(output_dir: Path, target: str) -> Path:
    return output_dir / "messages" / f"{sanitize_name(target)}.json"


def append_messages(path: Path, messages: list[dict[str, Any]]) -> int:
    """Append message records as JSONL and flush them to disk."""
    if not messages:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    written = 0
    with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as handle:
        for message in messages:
            handle.write(json.dumps(message, ensure_ascii=False) + "\n")
            written += 1
        handle.flush()
        os.fsync(handle.fileno())
    return written


def read_messages(path: Path) -> list[dict[str, Any]]:
    """Read JSONL records; a torn trailing line after a crash is ignored."""
    if not path.is_file():
        return []
    messages: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                messages.append(item)
    return messages


def _sort_key(message: dict[str, Any]) -> tuple[int, int]:
    try:
        return int(message.get("date", 0) or 0), int(message.get("rid", 0) or 0)
    except (TypeError, ValueError):
        return 0, 0


def build_target_payload(
    target: dict[str, Any],
    groups: list[dict[str, Any]],
    raw_dir: Path,
    *,
    method: str = "history",
) -> dict[str, Any]:
    """Aggregate every stored message of one target into a single JSON document."""
    exported: list[dict[str, Any]] = []
    total_messages = 0
    total_reported = 0
    username = str(target.get("username") or "")
    for group in groups:
        group_id = int(group.get("group_id", 0) or 0)
        messages = read_messages(raw_messages_path(raw_dir, username, group_id))
        messages.sort(key=_sort_key)
        reported = int(group.get("reported_total", 0) or 0)
        total_messages += len(messages)
        total_reported += reported
        exported.append({
            "group_id": group_id,
            "title": str(group.get("title") or ""),
            "status": str(group.get("status") or "unknown"),
            "reason_code": group.get("reason_code"),
            "truncated": bool(group.get("truncated")),
            "collected": len(messages),
            "scanned": int(group.get("scanned", 0) or 0),
            "method_used": group.get("method_used"),
            "reported_total": reported,
            "messages": messages,
        })
    return {
        "target": {
            "username": username,
            "uid": target.get("uid"),
            "identifier_type": target.get("identifier_type"),
            "match_method": target.get("match_method"),
        },
        "source": (
            "Bale Search.SearchMessages" if method == "search"
            else "Bale Messaging.LoadHistory"
        ),
        "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "totals": {
            "groups": len(exported),
            "messages": total_messages,
            "reported_total": total_reported,
        },
        "groups": exported,
    }


def write_target_json(path: Path, payload: dict[str, Any]) -> Path:
    """Atomically write the aggregated target JSON with private permissions."""
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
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
    return path
