"""Core data model and status vocabulary for the Phase 05 join manager."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SUCCESS_STATUSES = {"JOINED", "ALREADY_MEMBER", "DRY_RUN"}
RETRYABLE_STATUSES = {"RATE_LIMITED", "TRANSIENT", "UNCERTAIN"}
PERMANENT_STATUSES = {"INVITE_REQUIRED", "NOT_FOUND", "JOIN_NOT_CONFIRMED", "FORBIDDEN"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class GroupTask:
    """One group assigned to one session by the Phase 04 plan."""

    session: str
    key: str
    group_id: int | None
    username: str | None
    title: str
    access_hash: int
    origin: str | None = None

    @property
    def label(self) -> str:
        return self.title or (f"@{self.username}" if self.username else f"group {self.group_id}")


@dataclass(frozen=True)
class SessionAccount:
    """A session plus the private token file that belongs to it."""

    name: str
    token: str
    token_file: Path | None = None
    enabled: bool = True

    def __repr__(self) -> str:  # never leak the token through repr/logging
        return f"SessionAccount(name={self.name!r}, enabled={self.enabled})"


@dataclass(frozen=True)
class JoinResult:
    status: str
    detail: str = ""
    retryable: bool = False
    retry_after: float = 0.0
    group_id: int | None = None
    title: str | None = None
    joined_username: str | None = None

    @property
    def success(self) -> bool:
        return self.status in SUCCESS_STATUSES


@dataclass
class SessionRunState:
    name: str
    assigned: int = 0
    joined: int = 0
    already_member: int = 0
    dry_run: int = 0
    failed: int = 0
    rejected: int = 0
    pending: int = 0
    auth_error: bool = False
    last_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "assigned": self.assigned,
            "joined": self.joined,
            "already_member": self.already_member,
            "dry_run": self.dry_run,
            "failed": self.failed,
            "rejected": self.rejected,
            "pending": self.pending,
            "auth_error": self.auth_error,
            "last_error": self.last_error,
        }
