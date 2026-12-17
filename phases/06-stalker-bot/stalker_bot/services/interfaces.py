"""Provider contracts that connect the bot to Phases 02 and 03."""
from __future__ import annotations

from typing import Protocol, Sequence

from .models import CollectedMessage, GroupRef


class CommonGroupsProvider(Protocol):
    def find(self, username: str, session: str | None = None) -> list[GroupRef]:
        ...


class MessageCollector(Protocol):
    def collect(self, username: str, groups: Sequence[GroupRef],
                session: str | None = None) -> list[CollectedMessage]:
        ...
