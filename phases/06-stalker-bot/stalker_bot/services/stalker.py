"""Orchestrate the future stalk: Phase 02 groups then Phase 03 messages."""
from __future__ import annotations

from .interfaces import CommonGroupsProvider, MessageCollector
from .models import StalkReport


class StalkService:
    """The bot's future core; wired to providers rather than to CLI internals."""

    def __init__(self, groups: CommonGroupsProvider, collector: MessageCollector):
        self.groups = groups
        self.collector = collector

    def stalk(self, username: str, session: str | None = None) -> StalkReport:
        groups = self.groups.find(username, session=session)
        messages = self.collector.collect(username, groups, session=session)
        return StalkReport(username=username.strip().lstrip("@"), groups=groups, messages=messages)
