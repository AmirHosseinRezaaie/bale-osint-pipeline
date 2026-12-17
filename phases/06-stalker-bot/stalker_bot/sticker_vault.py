"""Local store for file_ids of stickers the user sends to the bot."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
MAX_PENDING = 20


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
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


class StickerVault:
    """Maps a bot state key to a Bale sticker ``file_id``.

    The user forwards/sends a sticker to the bot once; the bot stores its
    file_id locally (never in git) and can then send that exact sticker again
    without re-uploading a PNG.
    """

    def __init__(self, path: Path):
        self.path = path.expanduser().resolve()
        self.payload: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "states": {}, "pending": []}
        if self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("states"), dict):
                    self.payload = loaded
            except (OSError, UnicodeError, json.JSONDecodeError):
                # A corrupt local cache should not stop the bot; start clean.
                self.payload = {"schema_version": SCHEMA_VERSION, "states": {}, "pending": []}

    def save(self) -> None:
        _atomic_json(self.path, self.payload)

    def capture(self, file_id: str, unique_id: str = "", emoji: str = "") -> None:
        if not file_id:
            return
        pending = self.payload.setdefault("pending", [])
        pending.append({"file_id": file_id, "unique_id": unique_id, "emoji": emoji})
        if len(pending) > MAX_PENDING:
            del pending[:-MAX_PENDING]
        self.save()

    def latest_pending(self) -> dict[str, Any] | None:
        pending = self.payload.get("pending") or []
        return pending[-1] if pending else None

    def assign(self, state: str, file_id: str | None = None) -> bool:
        if file_id is None:
            latest = self.latest_pending()
            if latest is None:
                return False
            file_id = str(latest.get("file_id") or "")
        if not file_id:
            return False
        states = self.payload.setdefault("states", {})
        states[state] = file_id
        self.payload["pending"] = []
        self.save()
        return True

    def get(self, state: str) -> str | None:
        value = (self.payload.get("states") or {}).get(state)
        return str(value) if value else None

    def has(self, state: str) -> bool:
        return bool(self.get(state))

    def pending_count(self) -> int:
        return len(self.payload.get("pending") or [])

    def state_keys(self) -> list[str]:
        return sorted((self.payload.get("states") or {}).keys())
