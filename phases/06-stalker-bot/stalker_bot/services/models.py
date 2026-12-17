"""Domain models for the future stalk pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


class ServiceError(RuntimeError):
    """A pipeline stage is not configured or its output is unavailable."""


@dataclass(frozen=True)
class GroupRef:
    group_id: int
    title: str
    username: str | None
    access_hash: int = 0


@dataclass(frozen=True)
class CollectedMessage:
    rid: int
    date: int
    kind: str
    text: str | None = None
    group_id: int | None = None


@dataclass
class StalkReport:
    username: str
    groups: list[GroupRef] = field(default_factory=list)
    messages: list[CollectedMessage] = field(default_factory=list)
    generated_at: str = ""

    def __post_init__(self) -> None:
        if not self.generated_at:
            self.generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    @property
    def group_count(self) -> int:
        return len(self.groups)

    @property
    def message_count(self) -> int:
        return len(self.messages)
