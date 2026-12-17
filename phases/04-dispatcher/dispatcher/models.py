"""Core data model for the Phase 04 dispatcher."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

_SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def sanitize_name(value: str) -> str:
    """Turn a session name into a safe file name component."""
    raw = (value or "").strip()
    cleaned = _SAFE_RE.sub("_", raw).strip("._")
    if not cleaned or cleaned in {".", ".."}:
        return "session_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
    return cleaned[:80]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class GroupTarget:
    """One group that must be joined by exactly one session."""

    key: str
    group_id: int | None
    username: str | None
    title: str
    access_hash: int
    members_count: int | None = None
    origin: str | None = None

    @property
    def label(self) -> str:
        if self.title:
            return self.title
        if self.username:
            return f"@{self.username}"
        if self.group_id:
            return f"(group {self.group_id})"
        return self.key

    def queue_record(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "username": self.username,
            "title": self.title,
            "access_hash": self.access_hash,
            "members_count": self.members_count,
            "origin": self.origin,
        }


@dataclass(frozen=True)
class SessionSpec:
    """One Bale account/token available to the dispatcher."""

    name: str
    max_groups: int | None = None
    enabled: bool = True
    weight: int = 1
    token_file: str | None = None

    def capacity(self, default_limit: int, reserved: int) -> int:
        # The global limit is a hard ceiling; a session may be stricter.
        limit = min(int(self.max_groups or default_limit), int(default_limit))
        return max(0, limit - int(reserved))


@dataclass
class SessionAssignment:
    session: SessionSpec
    groups: list[GroupTarget] = field(default_factory=list)

    @property
    def load(self) -> int:
        return len(self.groups)


@dataclass
class DispatchPlan:
    """The immutable result of one planning run."""

    plan_id: str
    created_at: str
    strategy: str
    limit: int
    reserved: int
    overflow: bool
    status: str
    groups_fingerprint: str
    sessions_fingerprint: str
    groups_file: str
    sessions_file: str
    assignments: list[SessionAssignment] = field(default_factory=list)
    unassigned: list[GroupTarget] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def assigned_count(self) -> int:
        return sum(assignment.load for assignment in self.assignments)

    @property
    def total_count(self) -> int:
        return self.assigned_count + len(self.unassigned)

    def to_dict(self, default_limit: int | None = None) -> dict[str, Any]:
        limit = default_limit or self.limit
        sessions: list[dict[str, Any]] = []
        for assignment in self.assignments:
            capacity = assignment.session.capacity(limit, self.reserved)
            sessions.append({
                "name": assignment.session.name,
                "enabled": assignment.session.enabled,
                "max_groups": assignment.session.max_groups,
                "weight": assignment.session.weight,
                "token_file": assignment.session.token_file,
                "capacity": capacity,
                "assigned": assignment.load,
                "utilization": round((assignment.load / capacity) if capacity else 0.0, 4),
                "groups": [group.queue_record() | {"key": group.key} for group in assignment.groups],
            })
        return {
            "schema_version": 1,
            "generated_by": "bale-osint-pipeline/phase4",
            "plan_id": self.plan_id,
            "created_at": self.created_at,
            "status": self.status,
            "strategy": self.strategy,
            "constraints": {
                "max_groups_per_session": self.limit,
                "reserved_slots": self.reserved,
                "allow_overflow": self.overflow,
            },
            "inputs": {
                "groups_file": self.groups_file,
                "groups_sha256": self.groups_fingerprint,
                "sessions_file": self.sessions_file,
                "sessions_sha256": self.sessions_fingerprint,
            },
            "totals": {
                "groups": self.total_count,
                "assigned": self.assigned_count,
                "unassigned": len(self.unassigned),
                "sessions": len(self.assignments),
            },
            "stats": self.stats,
            "sessions": sessions,
            "unassigned": [group.queue_record() | {"key": group.key} for group in self.unassigned],
        }


def compute_plan_id(
    strategy: str,
    limit: int,
    reserved: int,
    assignments: list[SessionAssignment],
    unassigned: list[GroupTarget],
) -> str:
    """Stable fingerprint of the actual distribution (not of timestamps)."""
    canonical = {
        "strategy": strategy,
        "limit": int(limit),
        "reserved": int(reserved),
        "sessions": [
            {"name": assignment.session.name, "groups": sorted(group.key for group in assignment.groups)}
            for assignment in sorted(assignments, key=lambda item: item.session.name)
        ],
        "unassigned": sorted(group.key for group in unassigned),
    }
    payload = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
