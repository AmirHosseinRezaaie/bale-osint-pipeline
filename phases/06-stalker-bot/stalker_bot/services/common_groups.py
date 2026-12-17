"""Read Phase 02's common-groups JSON as the bot's first data source.

This is intentionally a *reader* of the documented Phase 02 output, not an
import of its CLI. Later stages can swap this for a subprocess call or a database
query without changing the bot handlers.
"""
from __future__ import annotations

import json
from pathlib import Path

from .interfaces import CommonGroupsProvider
from .models import GroupRef, ServiceError


class Phase2JsonProvider(CommonGroupsProvider):
    def __init__(self, path: Path):
        self.path = path.expanduser().resolve()

    def find(self, username: str, session: str | None = None) -> list[GroupRef]:
        if not self.path.is_file():
            raise ServiceError("Phase 02 output was not found. Run Phase 02 first.")
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ServiceError("Phase 02 output is unreadable.") from exc
        wanted = username.strip().lstrip("@").casefold()
        for entry in payload.get("results", []):
            if not isinstance(entry, dict):
                continue
            if str(entry.get("username") or "").strip().lstrip("@").casefold() != wanted:
                continue
            result = entry.get("result")
            raw_groups = result.get("groups") if isinstance(result, dict) else None
            if not isinstance(raw_groups, list):
                return []
            groups: list[GroupRef] = []
            for raw in raw_groups:
                if not isinstance(raw, dict):
                    continue
                group_id = int(raw.get("group_id") or 0)
                if not group_id:
                    continue
                groups.append(GroupRef(
                    group_id=group_id,
                    title=str(raw.get("title") or ""),
                    username=str(raw.get("username") or "") or None,
                    access_hash=int(raw.get("access_hash") or 0),
                ))
            return groups
        raise ServiceError("This username is not present in the Phase 02 output.")
