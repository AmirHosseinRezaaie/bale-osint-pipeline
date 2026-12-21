"""Private raw storage and exports for collected messages.

Three export layers are produced per target:

* ``output/messages/<target>.jsonl`` — streamed, one message per line (final).
* ``output/messages/<target>.json``  — merged JSON of every method.
* ``output/methods/<method>/<target>.json`` — the per-method JSON.

Raw JSONL under ``output/raw`` remains the append-only source of truth.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_UNSAFE_RE = re.compile(r"[^A-Za-z0-9_.-]+")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d\s\-()]{5,}\d)(?!\d)")
_MENTION_RE = re.compile(r"(?<![\w@])@[A-Za-z0-9_]{3,64}")
_URL_RE = re.compile(r"https?://[^\s]+")

SCHEMA_VERSION = 2
GENERATOR = "bale-osint-pipeline/phase3"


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


def target_jsonl_path(output_dir: Path, target: str) -> Path:
    return output_dir / "messages" / f"{sanitize_name(target)}.jsonl"


def method_json_path(output_dir: Path, target: str, method: str) -> Path:
    return output_dir / "methods" / sanitize_name(method) / f"{sanitize_name(target)}.json"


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


def redact_text(value: str | None, rules: tuple[str, ...]) -> str | None:
    """Apply the requested redaction rules to one exported text value."""
    if not value or not rules:
        return value
    if "phone" in rules:
        value = _PHONE_RE.sub("[phone]", value)
    if "mention" in rules:
        value = _MENTION_RE.sub("@[mention]", value)
    if "url" in rules:
        value = _URL_RE.sub("[url]", value)
    return value


def _export_message(message: dict[str, Any], rules: tuple[str, ...], *, include_source: bool) -> dict[str, Any]:
    exported = dict(message)
    exported["text"] = redact_text(exported.get("text"), rules)
    media = exported.get("media")
    if isinstance(media, dict):
        media = dict(media)
        media["caption"] = redact_text(media.get("caption"), rules)
        exported["media"] = media
    if not include_source:
        exported.pop("source", None)
    return exported


def _group_messages(
    group: dict[str, Any],
    raw_dir: Path,
    username: str,
    *,
    method: str | None,
    rules: tuple[str, ...],
) -> list[dict[str, Any]]:
    group_id = int(group.get("group_id", 0) or 0)
    messages = read_messages(raw_messages_path(raw_dir, username, group_id))
    if method is not None:
        messages = [item for item in messages if item.get("source") == method]
    deduped: dict[int, dict[str, Any]] = {}
    for message in messages:
        rid = int(message.get("rid", 0) or 0)
        if rid:
            deduped[rid] = message
    ordered = sorted(deduped.values(), key=_sort_key)
    return [
        _export_message(message, rules, include_source=method is not None)
        for message in ordered
    ]


def build_target_payload(
    target: dict[str, Any],
    groups: list[dict[str, Any]],
    raw_dir: Path,
    *,
    method: str | None = None,
    redact: tuple[str, ...] = (),
    run_id: str | None = None,
) -> dict[str, Any]:
    """Aggregate one target's messages, merged or for a single method.

    ``method=None`` produces the final merged document without method fields;
    a method name produces that method's own export.
    """
    exported: list[dict[str, Any]] = []
    total_messages = 0
    total_reported = 0
    methods_seen: set[str] = set()
    username = str(target.get("username") or "")

    for group in groups:
        group_id = int(group.get("group_id", 0) or 0)
        messages = _group_messages(
            group, raw_dir, username, method=method, rules=redact,
        )
        raw_all = read_messages(raw_messages_path(raw_dir, username, group_id))
        methods_seen.update(str(item.get("source")) for item in raw_all if item.get("source"))
        exported.append({
            "group_id": group_id,
            "title": str(group.get("title") or ""),
            "username": str(group.get("username") or "").strip().lstrip("@"),
            "group_type": int(group.get("group_type", 0) or 0),
            "status": str(group.get("status") or "unknown"),
            "reason_code": group.get("reason_code"),
            "truncated": bool(group.get("truncated")),
            "collected": len(messages),
            "scanned": int(group.get("scanned", 0) or 0),
            "reported_total": int(group.get("reported_total", 0) or 0),
            "messages": messages,
        })
        total_messages += len(messages)
        total_reported += int(group.get("reported_total", 0) or 0)

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_by": GENERATOR,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": run_id,
        "target": {
            "username": username,
            "uid": target.get("uid"),
            "access_hash": target.get("access_hash"),
            "identifier_type": target.get("identifier_type"),
            "match_method": target.get("match_method"),
        },
        "totals": {
            "groups": len(exported),
            "messages": total_messages,
            "reported_total": total_reported,
        },
        "groups": exported,
    }
    if method is None:
        payload["methods"] = sorted(methods_seen)
    else:
        payload["source"] = (
            "Bale Search.SearchMessages" if method == "search"
            else "Bale Messaging.LoadHistory"
        )
        payload["method"] = method
    return payload


def write_target_json(path: Path, payload: dict[str, Any]) -> Path:
    """Atomically write a JSON export with private permissions."""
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


def write_target_jsonl(
    path: Path,
    groups: list[dict[str, Any]],
    raw_dir: Path,
    target: str,
    *,
    redact: tuple[str, ...] = (),
) -> Path:
    """Stream the merged messages as JSONL (one message per line)."""
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            for group in groups:
                group_id = int(group.get("group_id", 0) or 0)
                for message in _group_messages(
                    group, raw_dir, target, method=None, rules=redact,
                ):
                    record = dict(message)
                    record["group_id"] = group_id
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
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


def purge_outputs(output_dir: Path, raw_dir: Path, older_than_days: int) -> list[Path]:
    """Delete exports/raw files older than the retention window (by mtime)."""
    if older_than_days <= 0:
        return []
    cutoff = time.time() - older_than_days * 86400
    deleted: list[Path] = []
    for root in (output_dir / "messages", output_dir / "methods", raw_dir):
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in {".json", ".jsonl"}:
                continue
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    deleted.append(path)
            except OSError:
                continue
    for root in (output_dir / "methods", raw_dir):
        if not root.exists():
            continue
        for directory in sorted(root.rglob("*"), reverse=True):
            if directory.is_dir() and not any(directory.iterdir()):
                try:
                    directory.rmdir()
                except OSError:
                    pass
    return deleted
