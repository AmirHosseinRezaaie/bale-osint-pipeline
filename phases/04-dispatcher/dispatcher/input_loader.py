"""Load group lists and session manifests for the dispatcher."""
from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import GroupTarget, SessionSpec


class InputFileError(RuntimeError):
    """A dispatcher input file cannot be read safely."""


USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,64}$")


@dataclass
class LoadedGroups:
    path: Path
    sha256: str
    groups: list[GroupTarget]
    duplicates: int = 0
    rejected: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class LoadedSessions:
    path: Path
    sha256: str
    sessions: list[SessionSpec]
    rejected: list[dict[str, Any]] = field(default_factory=list)


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _group_from_mapping(entry: Any, origin: str | None) -> GroupTarget | None:
    if not isinstance(entry, dict):
        return None
    group_id = _as_int(entry.get("group_id"))
    username = entry.get("username")
    username = str(username).strip().lstrip("@") if username else None
    if username and not USERNAME_RE.fullmatch(username):
        username = None
    if group_id:
        key = f"id:{group_id}"
    elif username:
        key = f"username:{username.casefold()}"
    else:
        return None
    title = entry.get("title")
    return GroupTarget(
        key=key,
        group_id=group_id,
        username=username or None,
        title=str(title).strip() if title else "",
        access_hash=_as_int(entry.get("access_hash")) or 0,
        members_count=_as_int(entry.get("members_count")),
        origin=origin,
    )


def _merge(groups: list[GroupTarget]) -> tuple[list[GroupTarget], int]:
    unique: dict[str, GroupTarget] = {}
    duplicates = 0
    for group in groups:
        if group.key in unique:
            duplicates += 1
            existing = unique[group.key]
            # Prefer the richer record (title/access hash) without changing the key.
            if not existing.title and group.title:
                unique[group.key] = GroupTarget(
                    key=existing.key, group_id=existing.group_id, username=existing.username,
                    title=group.title, access_hash=existing.access_hash or group.access_hash,
                    members_count=existing.members_count or group.members_count,
                    origin=existing.origin or group.origin,
                )
            continue
        unique[group.key] = group
    return list(unique.values()), duplicates


def _read_json_groups(payload: Any) -> tuple[list[GroupTarget], list[dict[str, Any]]]:
    groups: list[GroupTarget] = []
    rejected: list[dict[str, Any]] = []
    if isinstance(payload, dict) and isinstance(payload.get("results"), list):
        # Phase 02 export: the union of every mutual group of every user.
        for index, entry in enumerate(payload["results"], 1):
            if not isinstance(entry, dict):
                rejected.append({"row": index, "reason": "result_not_object"})
                continue
            origin = entry.get("username")
            result = entry.get("result")
            raw_groups = result.get("groups") if isinstance(result, dict) else None
            if not isinstance(raw_groups, list):
                continue
            for raw in raw_groups:
                group = _group_from_mapping(raw, str(origin) if origin else None)
                if group is None:
                    rejected.append({"row": index, "reason": "group_without_identifier"})
                else:
                    groups.append(group)
        return groups, rejected

    entries = payload
    if isinstance(payload, dict):
        entries = payload.get("groups")
    if not isinstance(entries, list):
        raise InputFileError("Groups JSON must be a list, a Phase 02 export, or {'groups': [...]}.")
    for index, raw in enumerate(entries, 1):
        group = _group_from_mapping(raw, str(raw.get("origin")) if isinstance(raw, dict) and raw.get("origin") else None)
        if group is None:
            rejected.append({"row": index, "reason": "group_without_identifier"})
        else:
            groups.append(group)
    return groups, rejected


def _read_csv_groups(path: Path) -> tuple[list[GroupTarget], list[dict[str, Any]]]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            sample = handle.read(8192)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
            reader = csv.DictReader(handle, dialect=dialect)
            headers = [str(item or "").strip().lower() for item in (reader.fieldnames or [])]
            if "group_id" not in headers and "username" not in headers:
                raise InputFileError("Groups CSV needs a 'group_id' or 'username' column.")
            groups: list[GroupTarget] = []
            rejected: list[dict[str, Any]] = []
            for row_number, row in enumerate(reader, 2):
                group = _group_from_mapping(
                    {key.lower(): value for key, value in row.items() if key is not None}, None,
                )
                if group is None:
                    rejected.append({"row": row_number, "reason": "group_without_identifier"})
                else:
                    groups.append(group)
            return groups, rejected
    except InputFileError:
        raise
    except UnicodeError as exc:
        raise InputFileError("Groups CSV must be UTF-8 encoded.") from exc
    except csv.Error as exc:
        raise InputFileError("Invalid groups CSV structure.") from exc


def _read_xlsx_groups(path: Path) -> tuple[list[GroupTarget], list[dict[str, Any]]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise InputFileError("Install openpyxl to read XLSX groups files.") from exc

    workbook = None
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
        sheet = workbook.active
        iterator = sheet.iter_rows(values_only=True)
        headers = [str(item or "").strip().lower() for item in (next(iterator, None) or [])]
        if "group_id" not in headers and "username" not in headers:
            raise InputFileError("Groups XLSX needs a 'group_id' or 'username' column.")
        groups: list[GroupTarget] = []
        rejected: list[dict[str, Any]] = []
        for row_number, row in enumerate(iterator, 2):
            entry = {headers[index]: row[index] for index in range(min(len(headers), len(row)))}
            group = _group_from_mapping(entry, None)
            if group is None:
                rejected.append({"row": row_number, "reason": "group_without_identifier"})
            else:
                groups.append(group)
        return groups, rejected
    except InputFileError:
        raise
    except Exception as exc:  # noqa: BLE001 - parser boundary
        raise InputFileError(f"Could not read groups XLSX ({type(exc).__name__}).") from exc
    finally:
        if workbook is not None:
            workbook.close()


def _read_txt_groups(path: Path) -> tuple[list[GroupTarget], list[dict[str, Any]]]:
    groups: list[GroupTarget] = []
    rejected: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            for row_number, raw in enumerate(handle, 1):
                value = raw.strip()
                if not value or value.startswith("#"):
                    continue
                if "," in value:
                    value = value.split(",", 1)[0].strip()
                if value.startswith("@"):
                    entry = {"username": value}
                elif value.isdigit():
                    entry = {"group_id": value}
                else:
                    entry = {"group_id": value, "username": value}
                group = _group_from_mapping(entry, None)
                if group is None:
                    rejected.append({"row": row_number, "reason": "group_without_identifier"})
                else:
                    groups.append(group)
    except UnicodeError as exc:
        raise InputFileError("Groups TXT must be UTF-8 encoded.") from exc
    return groups, rejected


def load_groups(path: Path) -> LoadedGroups:
    """Read group identifiers from Phase 02 JSON, generic JSON, CSV, XLSX or TXT."""
    path = path.expanduser().resolve()
    if not path.is_file():
        raise InputFileError("Groups file was not found. Check GROUPS_FILE or use --groups.")
    suffix = path.suffix.lower().lstrip(".")
    if suffix == "json":
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise InputFileError("Groups JSON is unreadable or invalid.") from exc
        groups, rejected = _read_json_groups(payload)
    elif suffix == "csv":
        groups, rejected = _read_csv_groups(path)
    elif suffix == "xlsx":
        groups, rejected = _read_xlsx_groups(path)
    elif suffix == "txt":
        groups, rejected = _read_txt_groups(path)
    else:
        raise InputFileError("Groups file must be .json, .csv, .xlsx or .txt.")

    groups, duplicates = _merge(groups)
    if not groups:
        raise InputFileError("Groups input contains no usable group identifiers.")
    return LoadedGroups(
        path=path, sha256=_digest(path), groups=groups,
        duplicates=duplicates, rejected=rejected,
    )


def load_sessions(path: Path) -> LoadedSessions:
    """Read the session manifest: which accounts exist and their capacities."""
    path = path.expanduser().resolve()
    if not path.is_file():
        raise InputFileError("Sessions file was not found. Check SESSIONS_FILE or use --sessions.")
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InputFileError("Sessions manifest is unreadable or invalid JSON.") from exc

    raw_sessions = payload.get("sessions") if isinstance(payload, dict) else payload
    if not isinstance(raw_sessions, list):
        raise InputFileError("Sessions manifest must be a list or {'sessions': [...]}.")

    sessions: list[SessionSpec] = []
    rejected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_sessions, 1):
        if not isinstance(raw, dict):
            rejected.append({"row": index, "reason": "session_not_object"})
            continue
        name = str(raw.get("name") or "").strip()
        if not name:
            rejected.append({"row": index, "reason": "missing_name"})
            continue
        if name.casefold() in seen:
            rejected.append({"row": index, "reason": "duplicate_name"})
            continue
        max_groups = _as_int(raw.get("max_groups"))
        weight = _as_int(raw.get("weight")) or 1
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            enabled = True
        token_file = raw.get("token_file")
        seen.add(name.casefold())
        sessions.append(SessionSpec(
            name=name,
            max_groups=max_groups,
            enabled=enabled,
            weight=weight,
            token_file=str(token_file).strip() if token_file else None,
        ))
    if not sessions:
        raise InputFileError("Sessions manifest contains no usable sessions.")
    return LoadedSessions(
        path=path, sha256=_digest(path), sessions=sessions, rejected=rejected,
    )
