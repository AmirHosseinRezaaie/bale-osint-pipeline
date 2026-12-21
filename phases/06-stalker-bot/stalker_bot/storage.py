"""SQLite storage for messages, media, features, users and broadcasts."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .content import (
    FEATURE_DEFS,
    GIF_DEFS,
    MESSAGE_DEFAULTS,
    OLD_SEARCH_TEXT,
    STICKER_DEFS,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS bot_messages (
    key TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_message_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    text TEXT NOT NULL,
    admin_id INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_features (
    key TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    message_key TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_media (
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    file_id TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (kind, key)
);
CREATE TABLE IF NOT EXISTS bot_media_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    file_id TEXT,
    admin_id INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    joined_at TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    blocked INTEGER NOT NULL DEFAULT 0,
    requests INTEGER NOT NULL DEFAULT 0,
    coins INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS bot_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS broadcasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    content TEXT NOT NULL,
    status TEXT NOT NULL,
    total INTEGER NOT NULL DEFAULT 0,
    sent INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS broadcast_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    broadcast_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    error TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admin_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id INTEGER,
    action TEXT NOT NULL,
    details TEXT,
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Storage:
    def __init__(self, path: Path, initial_coins: int = 10):
        self.path = path.expanduser().resolve()
        self.initial_coins = max(0, int(initial_coins))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        self._migrate()
        self._seed()

    def close(self) -> None:
        self.conn.close()

    def _columns(self, table: str) -> set[str]:
        return {row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})")}

    def _migrate(self) -> None:
        if "coins" not in self._columns("bot_users"):
            self.conn.execute(
                f"ALTER TABLE bot_users ADD COLUMN coins INTEGER NOT NULL DEFAULT {self.initial_coins}"
            )
            self.conn.commit()

    def _meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM bot_meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else None

    def _set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO bot_meta(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self.conn.commit()

    def _seed(self) -> None:
        now = _now()
        for key, text in MESSAGE_DEFAULTS.items():
            self.conn.execute(
                "INSERT OR IGNORE INTO bot_messages(key, text, updated_at) VALUES (?, ?, ?)",
                (key, text, now),
            )
        for key, spec in FEATURE_DEFS.items():
            self.conn.execute(
                "INSERT OR IGNORE INTO bot_features(key, status, message_key, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (key, "ACTIVE" if key in {"search", "stalk"} else "DEVELOPMENT", spec["message_key"], now),
            )
        # One-time migration for databases created before global search existed.
        if self._meta("search_feature_activated_v1") is None:
            self.conn.execute(
                "UPDATE bot_features SET status = 'ACTIVE', updated_at = ? "
                "WHERE key = 'search' AND status = 'DEVELOPMENT'",
                (now,),
            )
            self._set_meta("search_feature_activated_v1", "1")
        # Replace only the untouched "coming soon" search text from older releases.
        row = self.conn.execute("SELECT text FROM bot_messages WHERE key = 'search'").fetchone()
        stored_search_text = str(row["text"]) if row is not None else ""
        if (row is not None
                and stored_search_text != MESSAGE_DEFAULTS["search"]
                and (stored_search_text == OLD_SEARCH_TEXT
                     or "موتور جست‌وجو هنوز آماده نیست" in stored_search_text
                     or "The Hunt Hasn't Started Yet" in stored_search_text)):
            self.conn.execute(
                "INSERT INTO bot_message_versions(key, text, admin_id, created_at) "
                "VALUES ('search', ?, NULL, ?)",
                (OLD_SEARCH_TEXT, now),
            )
            self.conn.execute(
                "UPDATE bot_messages SET text = ?, updated_at = ? WHERE key = 'search'",
                (MESSAGE_DEFAULTS["search"], now),
            )
            self.conn.commit()
        # Upgrade untouched "coming soon" archive/report texts from older builds.
        legacy_markers = (
            ("archive", "اتاق بایگانی هنوز باز نشده"),
            ("reports", "اتاق تحلیل هنوز آماده نیست"),
            ("project_status", "آرشیو — در حال توسعه"),
            ("features_intro", "مرور جست‌وجوهای قبلی"),
        )
        for key, marker in legacy_markers:
            row = self.conn.execute(
                "SELECT text FROM bot_messages WHERE key = ?", (key,),
            ).fetchone()
            if row is None:
                continue
            stored = str(row["text"])
            if marker in stored and stored != MESSAGE_DEFAULTS.get(key):
                self.conn.execute(
                    "INSERT INTO bot_message_versions(key, text, admin_id, created_at) "
                    "VALUES (?, ?, NULL, ?)",
                    (key, stored, now),
                )
                self.conn.execute(
                    "UPDATE bot_messages SET text = ?, updated_at = ? WHERE key = ?",
                    (MESSAGE_DEFAULTS[key], now, key),
                )
        self.conn.commit()
        for key in STICKER_DEFS:
            self.conn.execute(
                "INSERT OR IGNORE INTO bot_media(kind, key, file_id, updated_at) VALUES ('sticker', ?, NULL, ?)",
                (key, now),
            )
        for key in GIF_DEFS:
            self.conn.execute(
                "INSERT OR IGNORE INTO bot_media(kind, key, file_id, updated_at) VALUES ('gif', ?, NULL, ?)",
                (key, now),
            )
        self.conn.commit()

    def seed_sticker_ids(self, mapping: dict[str, str]) -> None:
        """Import existing local file_ids without overwriting admin changes."""
        now = _now()
        aliases = {"not_enough": "no_result"}
        for key, file_id in mapping.items():
            target = aliases.get(key, key)
            if not file_id or target not in STICKER_DEFS:
                continue
            self.conn.execute(
                "UPDATE bot_media SET file_id = ?, updated_at = ? "
                "WHERE kind = 'sticker' AND key = ? AND (file_id IS NULL OR file_id = '')",
                (file_id, now, target),
            )
        self.conn.commit()

    # ------------------------------------------------------------------ #
    # Messages
    # ------------------------------------------------------------------ #

    def message(self, key: str) -> str:
        row = self.conn.execute("SELECT text FROM bot_messages WHERE key = ?", (key,)).fetchone()
        return str(row["text"]) if row else MESSAGE_DEFAULTS.get(key, "")

    def set_message(self, key: str, text: str, admin_id: int | None = None) -> None:
        old = self.message(key)
        now = _now()
        self.conn.execute(
            "INSERT INTO bot_message_versions(key, text, admin_id, created_at) VALUES (?, ?, ?, ?)",
            (key, old, admin_id, now),
        )
        self.conn.execute(
            "INSERT INTO bot_messages(key, text, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET text = excluded.text, updated_at = excluded.updated_at",
            (key, text, now),
        )
        self.conn.commit()
        self.log_admin(admin_id, "message_update", key)

    def messages(self, keys: list[str]) -> dict[str, str]:
        return {key: self.message(key) for key in keys}

    # ------------------------------------------------------------------ #
    # Features
    # ------------------------------------------------------------------ #

    def feature(self, key: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT key, status, message_key FROM bot_features WHERE key = ?", (key,)
        ).fetchone()
        return dict(row) if row else None

    def features(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT key, status, message_key FROM bot_features ORDER BY rowid"
        ).fetchall()
        return [dict(row) for row in rows]

    def set_feature_status(self, key: str, status: str, admin_id: int | None = None) -> None:
        if status not in {"DEVELOPMENT", "ACTIVE", "DISABLED"}:
            raise ValueError("Invalid feature status")
        self.conn.execute(
            "UPDATE bot_features SET status = ?, updated_at = ? WHERE key = ?",
            (status, _now(), key),
        )
        self.conn.commit()
        self.log_admin(admin_id, "feature_status", f"{key}:{status}")

    # ------------------------------------------------------------------ #
    # Media
    # ------------------------------------------------------------------ #

    def media(self, kind: str, key: str) -> str | None:
        row = self.conn.execute(
            "SELECT file_id FROM bot_media WHERE kind = ? AND key = ?", (kind, key)
        ).fetchone()
        return str(row["file_id"]) if row and row["file_id"] else None

    def media_items(self, kind: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT key, file_id FROM bot_media WHERE kind = ? ORDER BY rowid", (kind,)
        ).fetchall()
        return [dict(row) for row in rows]

    def set_media(self, kind: str, key: str, file_id: str | None, admin_id: int | None = None) -> None:
        now = _now()
        self.conn.execute(
            "INSERT INTO bot_media_versions(kind, key, file_id, admin_id, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (kind, key, file_id, admin_id, now),
        )
        self.conn.execute(
            "UPDATE bot_media SET file_id = ?, updated_at = ? WHERE kind = ? AND key = ?",
            (file_id, now, kind, key),
        )
        self.conn.commit()
        self.log_admin(admin_id, "media_update", f"{kind}:{key}")

    def delete_media(self, kind: str, key: str, admin_id: int | None = None) -> None:
        self.set_media(kind, key, None, admin_id)

    # ------------------------------------------------------------------ #
    # Users
    # ------------------------------------------------------------------ #

    def touch_user(self, user_id: int, username: str = "", first_name: str = "") -> None:
        now = _now()
        self.conn.execute(
            "INSERT INTO bot_users(user_id, username, first_name, joined_at, last_seen, requests, coins) "
            "VALUES (?, ?, ?, ?, ?, 1, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET username = excluded.username, "
            "first_name = excluded.first_name, last_seen = excluded.last_seen, "
            "requests = bot_users.requests + 1",
            (user_id, username or "", first_name or "", now, now, self.initial_coins),
        )
        self.conn.commit()

    def spend_coins(self, user_id: int, amount: int = 1) -> bool:
        amount = max(0, int(amount))
        cursor = self.conn.execute(
            "UPDATE bot_users SET coins = coins - ? WHERE user_id = ? AND coins >= ?",
            (amount, user_id, amount),
        )
        self.conn.commit()
        return cursor.rowcount > 0

    def add_coins(self, user_id: int, amount: int) -> int:
        self.conn.execute(
            "UPDATE bot_users SET coins = coins + ? WHERE user_id = ?",
            (int(amount), user_id),
        )
        self.conn.commit()
        row = self.conn.execute("SELECT coins FROM bot_users WHERE user_id = ?", (user_id,)).fetchone()
        return int(row["coins"]) if row else 0

    def get_user(self, user_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM bot_users WHERE user_id = ?", (user_id,)).fetchone()
        return dict(row) if row else None

    def set_blocked(self, user_id: int, blocked: bool) -> None:
        self.conn.execute("UPDATE bot_users SET blocked = ? WHERE user_id = ?",
                          (1 if blocked else 0, user_id))
        self.conn.commit()

    def list_users(self, offset: int = 0, limit: int = 5) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM bot_users ORDER BY joined_at LIMIT ? OFFSET ?", (limit, offset)
        ).fetchall()
        return [dict(row) for row in rows]

    def count_users(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM bot_users").fetchone()[0])

    def search_users(self, query: str) -> list[dict[str, Any]]:
        value = query.strip().lstrip("@")
        rows = self.conn.execute(
            "SELECT * FROM bot_users WHERE CAST(user_id AS TEXT) = ? OR username = ? COLLATE NOCASE",
            (value, value),
        ).fetchall()
        return [dict(row) for row in rows]

    def blocked_users(self, offset: int = 0, limit: int = 5) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM bot_users WHERE blocked = 1 ORDER BY joined_at LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [dict(row) for row in rows]

    def stats(self) -> dict[str, int]:
        total = self.count_users()
        blocked = int(self.conn.execute("SELECT COUNT(*) FROM bot_users WHERE blocked = 1").fetchone()[0])
        today = _now()[:10]
        today_count = int(self.conn.execute(
            "SELECT COUNT(*) FROM bot_users WHERE substr(last_seen, 1, 10) = ?", (today,)
        ).fetchone()[0])
        active = total - blocked
        return {"total": total, "active": active, "today": today_count, "blocked": blocked}

    def broadcast_users(self) -> list[int]:
        rows = self.conn.execute(
            "SELECT user_id FROM bot_users WHERE blocked = 0 ORDER BY user_id"
        ).fetchall()
        return [int(row["user_id"]) for row in rows]

    # ------------------------------------------------------------------ #
    # Broadcasts / audit
    # ------------------------------------------------------------------ #

    def create_broadcast(self, kind: str, content: str, total: int) -> int:
        cursor = self.conn.execute(
            "INSERT INTO broadcasts(kind, content, status, total, created_at) VALUES (?, ?, 'SENDING', ?, ?)",
            (kind, content, total, _now()),
        )
        self.conn.commit()
        return int(cursor.lastrowid)

    def update_broadcast(self, broadcast_id: int, *, status: str | None = None,
                         sent: int | None = None, failed: int | None = None) -> None:
        fields, values = [], []
        if status is not None:
            fields.append("status = ?")
            values.append(status)
        if sent is not None:
            fields.append("sent = ?")
            values.append(sent)
        if failed is not None:
            fields.append("failed = ?")
            values.append(failed)
        if status in {"DONE", "STOPPED", "FAILED"}:
            fields.append("finished_at = ?")
            values.append(_now())
        if not fields:
            return
        values.append(broadcast_id)
        self.conn.execute(f"UPDATE broadcasts SET {', '.join(fields)} WHERE id = ?", values)
        self.conn.commit()

    def log_broadcast(self, broadcast_id: int, user_id: int, status: str, error: str = "") -> None:
        self.conn.execute(
            "INSERT INTO broadcast_logs(broadcast_id, user_id, status, error, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (broadcast_id, user_id, status, error, _now()),
        )
        self.conn.commit()

    def broadcast_history(self, limit: int = 10) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM broadcasts ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

    def log_admin(self, admin_id: int | None, action: str, details: str = "") -> None:
        self.conn.execute(
            "INSERT INTO admin_logs(admin_id, action, details, created_at) VALUES (?, ?, ?, ?)",
            (admin_id, action, details, _now()),
        )
        self.conn.commit()
