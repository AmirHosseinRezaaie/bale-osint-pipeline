"""Load the Phase 02 mutual-groups JSON and select one target."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .service import normalize_username


class InputFileError(RuntimeError):
    """The Phase 02 export cannot be read safely."""


@dataclass(frozen=True)
class GroupRef:
    """One mutual group that Phase 02 reported for a user."""

    group_id: int
    title: str
    access_hash: int
    members_count: int | None
    is_member: bool | None
    username: str = ""
    group_type: int = 0

    @property
    def label(self) -> str:
        return self.title or f"(untitled group {self.group_id})"


@dataclass
class UserRecord:
    """One successful user from the Phase 02 export."""

    username: str
    identifier_type: str
    match_method: str
    groups: list[GroupRef] = field(default_factory=list)


@dataclass
class Phase2Input:
    """Parsed Phase 02 results, bound to the file's SHA-256 fingerprint."""

    path: Path
    sha256: str
    users: list[UserRecord]
    _by_name: dict[str, UserRecord] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for record in self.users:
            self._by_name.setdefault(record.username.casefold(), record)

    def groups_for(self, username: str) -> list[GroupRef]:
        record = self.record_for(username)
        return list(record.groups)

    def record_for(self, username: str) -> UserRecord:
        key = normalize_username(username).casefold()
        record = self._by_name.get(key)
        if record is None:
            raise InputFileError(
                "Target was not found in the Phase 02 export. "
                "Add it to Phase 02 and run that phase first."
            )
        return record

    def has_user(self, username: str) -> bool:
        try:
            key = normalize_username(username).casefold()
        except ValueError:
            return False
        return key in self._by_name

    def restrict_to(self, group_ids: set[int]) -> "Phase2Input":
        """Return a copy that only exposes the requested group ids."""
        wanted = {int(value) for value in group_ids}
        users = [
            UserRecord(
                username=record.username,
                identifier_type=record.identifier_type,
                match_method=record.match_method,
                groups=[group for group in record.groups if group.group_id in wanted],
            )
            for record in self.users
        ]
        return Phase2Input(path=self.path, sha256=self.sha256, users=users)

    @property
    def user_count(self) -> int:
        return len(self.users)


def _json_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _json_optional_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _json_optional_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _group_from_entry(entry: Any, row_number: int) -> GroupRef:
    if not isinstance(entry, dict):
        raise InputFileError(f"Group entry for row {row_number} is not a JSON object.")
    group_id = _json_int(entry.get("group_id"))
    if group_id <= 0:
        raise InputFileError(f"Group entry for row {row_number} has no usable group_id.")
    title = entry.get("title")
    return GroupRef(
        group_id=group_id,
        title=str(title) if isinstance(title, str) else "",
        access_hash=_json_int(entry.get("access_hash")),
        members_count=_json_optional_int(entry.get("members_count")),
        is_member=_json_optional_bool(entry.get("is_member")),
        username=str(entry.get("username") or "").strip().lstrip("@"),
        group_type=_json_int(entry.get("group_type")),
    )


def load_phase2_json(path: Path) -> Phase2Input:
    """Read ``common_groups.json`` produced by Phase 02.

    The file is private operational data; this loader never writes to it and
    never copies raw identifiers into logs.
    """
    path = path.expanduser().resolve()
    if not path.is_file():
        raise InputFileError("Phase 02 export was not found. Check INPUT_FILE or use --input.")
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InputFileError("Phase 02 export is unreadable or contains invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise InputFileError("Phase 02 export root must be a JSON object.")
    results = payload.get("results")
    if not isinstance(results, list) or not results:
        raise InputFileError("Phase 02 export contains no successful results.")

    users: list[UserRecord] = []
    seen: set[str] = set()
    for index, entry in enumerate(results):
        if not isinstance(entry, dict):
            raise InputFileError(f"Result entry #{index + 1} is not a JSON object.")
        row_number = _json_int(entry.get("row_number")) or index + 1
        raw_username = entry.get("username")
        if not isinstance(raw_username, str):
            raise InputFileError(f"Result entry for row {row_number} has no username.")
        try:
            username = normalize_username(raw_username)
        except ValueError as exc:
            raise InputFileError(f"Result entry for row {row_number} has an invalid username.") from exc
        key = username.casefold()
        if key in seen:
            continue
        seen.add(key)

        result = entry.get("result")
        if not isinstance(result, dict):
            raise InputFileError(f"Result entry for row {row_number} has no result object.")
        raw_groups = result.get("groups")
        if not isinstance(raw_groups, list):
            raise InputFileError(f"Result entry for row {row_number} has no groups list.")

        groups: list[GroupRef] = []
        seen_groups: set[int] = set()
        for group_entry in raw_groups:
            group = _group_from_entry(group_entry, row_number)
            if group.group_id in seen_groups:
                continue
            seen_groups.add(group.group_id)
            groups.append(group)

        users.append(UserRecord(
            username=username,
            identifier_type=str(result.get("identifier_type") or "unknown"),
            match_method=str(result.get("match_method") or "unknown"),
            groups=groups,
        ))

    if not users:
        raise InputFileError("Phase 02 export contains no usable users.")

    hasher = hashlib.sha256()
    hasher.update(path.read_bytes())
    return Phase2Input(path=path, sha256=hasher.hexdigest(), users=users)
