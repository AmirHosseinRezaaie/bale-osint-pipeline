"""Small local JSON history for archive and recent reports.

Only the last search per user and the last three actions per user are kept.
No database schema or external service is involved.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .search import SearchHit

LAST_SEARCHES_FILE = "last_searches.json"
ACTIVITY_FILE = "activity.json"
MAX_USERS = 100
MAX_ACTIVITY = 3


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        temporary.chmod(0o600)
    except OSError:
        pass
    os.replace(temporary, path)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _key(user_id: int | str) -> str:
    return str(int(user_id))


def _trim_users(users: dict[str, Any]) -> None:
    while len(users) > MAX_USERS:
        users.pop(next(iter(users)))


def hit_to_dict(hit: SearchHit) -> dict[str, Any]:
    return {
        "rid": hit.rid,
        "date": hit.date,
        "peer_type": hit.peer_type,
        "peer_id": hit.peer_id,
        "peer_kind": hit.peer_kind,
        "peer_title": hit.peer_title,
        "peer_username": hit.peer_username,
        "sender_id": hit.sender_id,
        "sender_name": hit.sender_name,
        "text": hit.text,
        "snippet": hit.snippet,
        "category": hit.category,
        "types": sorted(hit.types),
        "link": hit.link,
        "score": hit.score,
    }


def hit_from_dict(data: dict[str, Any]) -> SearchHit | None:
    if not isinstance(data, dict):
        return None
    try:
        return SearchHit(
            rid=int(data.get("rid", 0) or 0),
            date=int(data.get("date", 0) or 0),
            peer_type=int(data.get("peer_type", 0) or 0),
            peer_id=int(data.get("peer_id", 0) or 0),
            peer_kind=str(data.get("peer_kind") or "chat"),
            peer_title=str(data.get("peer_title") or ""),
            peer_username=str(data.get("peer_username") or ""),
            sender_id=int(data.get("sender_id", 0) or 0),
            sender_name=str(data.get("sender_name") or ""),
            text=str(data.get("text") or ""),
            snippet=str(data.get("snippet") or ""),
            category=str(data.get("category") or "text"),
            types=frozenset(str(item) for item in (data.get("types") or []) if item),
            link=str(data.get("link") or ""),
            score=int(data.get("score", 0) or 0),
        )
    except (TypeError, ValueError):
        return None


def save_last_search(state_dir: Path, user_id: int | str, keyword: str,
                     hits: list[SearchHit]) -> None:
    path = Path(state_dir) / LAST_SEARCHES_FILE
    payload = _load(path)
    users = payload.get("users")
    if not isinstance(users, dict):
        users = {}
    users[_key(user_id)] = {
        "keyword": str(keyword),
        "created_at": _now(),
        "hits": [hit_to_dict(hit) for hit in hits],
    }
    _trim_users(users)
    _write(path, {"version": 1, "users": users})


def load_last_search(state_dir: Path, user_id: int | str) -> dict[str, Any] | None:
    payload = _load(Path(state_dir) / LAST_SEARCHES_FILE)
    users = payload.get("users")
    if not isinstance(users, dict):
        return None
    entry = users.get(_key(user_id))
    if not isinstance(entry, dict):
        return None
    hits = [
        hit for item in (entry.get("hits") or [])
        if (hit := hit_from_dict(item)) is not None
    ]
    return {
        "keyword": str(entry.get("keyword") or ""),
        "created_at": str(entry.get("created_at") or ""),
        "hits": hits,
    }


def record_activity(state_dir: Path, user_id: int | str, kind: str,
                    *, keyword: str = "", count: int = 0,
                    target: str = "", groups: int = 0,
                    messages: int = 0) -> None:
    path = Path(state_dir) / ACTIVITY_FILE
    payload = _load(path)
    users = payload.get("users")
    if not isinstance(users, dict):
        users = {}
    items = users.get(_key(user_id))
    if not isinstance(items, list):
        items = []
    items.insert(0, {
        "kind": str(kind),
        "created_at": _now(),
        "keyword": str(keyword),
        "count": int(count or 0),
        "target": str(target),
        "groups": int(groups or 0),
        "messages": int(messages or 0),
    })
    users[_key(user_id)] = items[:MAX_ACTIVITY]
    _trim_users(users)
    _write(path, {"version": 1, "users": users})


def load_activity(state_dir: Path, user_id: int | str) -> list[dict[str, Any]]:
    payload = _load(Path(state_dir) / ACTIVITY_FILE)
    users = payload.get("users")
    if not isinstance(users, dict):
        return []
    items = users.get(_key(user_id))
    return [item for item in items if isinstance(item, dict)][:MAX_ACTIVITY] if isinstance(items, list) else []


def format_local_time(value: str) -> str:
    try:
        moment = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")
