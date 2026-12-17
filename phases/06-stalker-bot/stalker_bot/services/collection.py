"""Read Phase 03's per-user message export as the bot's second data source."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Sequence

from .interfaces import MessageCollector
from .models import CollectedMessage, GroupRef, ServiceError

_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


class Phase3JsonCollector(MessageCollector):
    def __init__(self, messages_dir: Path):
        self.messages_dir = messages_dir.expanduser().resolve()

    def _path_for(self, username: str) -> Path:
        safe = _SAFE.sub("_", username.strip().lstrip("@")) or "target"
        return self.messages_dir / f"{safe}.json"

    def collect(self, username: str, groups: Sequence[GroupRef],
                session: str | None = None) -> list[CollectedMessage]:
        path = self._path_for(username)
        if not path.is_file():
            raise ServiceError("Phase 03 output for this username was not found.")
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ServiceError("Phase 03 output is unreadable.") from exc

        allowed = {group.group_id for group in groups}
        messages: list[CollectedMessage] = []
        for group in payload.get("groups", []):
            if not isinstance(group, dict):
                continue
            group_id = int(group.get("group_id") or 0)
            if allowed and group_id not in allowed:
                continue
            for raw in group.get("messages", []):
                if not isinstance(raw, dict):
                    continue
                messages.append(CollectedMessage(
                    rid=int(raw.get("rid") or 0),
                    date=int(raw.get("date") or 0),
                    kind=str(raw.get("kind") or "unknown"),
                    text=str(raw.get("text")) if raw.get("text") is not None else None,
                    group_id=group_id,
                ))
        return messages
