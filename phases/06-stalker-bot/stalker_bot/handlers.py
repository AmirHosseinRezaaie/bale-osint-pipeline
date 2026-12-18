"""User-facing behavior and admin routing for the Persian Stalker bot."""
from __future__ import annotations

import logging
from typing import Any

from .admin import AdminPanel
from .api import BaleBotAPI, BotAPIError
from .assets import GifAsset
from .config import Settings
from .content import MENU_HINT
from .keyboards import (
    ADMIN_REPLY_ACTIONS,
    USER_REPLY_ACTIONS,
    feature_keyboard,
    user_reply_keyboard,
)
from .storage import Storage


class BotHandlers:
    def __init__(
        self,
        api: BaleBotAPI,
        assets: dict[str, GifAsset],
        logger: logging.Logger,
        *,
        storage: Storage,
        settings: Settings,
    ):
        self.api = api
        self.assets = assets
        self.logger = logger
        self.db = storage
        self.settings = settings
        self.admin = AdminPanel(api, assets, storage, settings, logger)
        self.last_messages: dict[int | str, int] = {}

    # ------------------------------------------------------------------ #
    # Entry
    # ------------------------------------------------------------------ #

    def handle_update(self, update: dict[str, Any]) -> None:
        try:
            if "callback_query" in update:
                self._handle_callback(update["callback_query"])
            elif "message" in update:
                self._handle_message(update["message"])
        except BotAPIError as exc:
            self.logger.error("Bot API call failed; method=%s status=%s", exc.method, exc.status)
        except Exception as exc:  # noqa: BLE001 - one update must not stop polling
            self.logger.error("Update handling failed; type=%s", type(exc).__name__)

    def _is_admin(self, user_id: int) -> bool:
        return user_id in self.settings.admin_ids

    # ------------------------------------------------------------------ #
    # Messages
    # ------------------------------------------------------------------ #

    def _handle_message(self, message: dict[str, Any]) -> None:
        chat_id = (message.get("chat") or {}).get("id")
        from_user = message.get("from") or {}
        user_id = int(from_user.get("id") or 0)
        if chat_id is None or not user_id:
            return
        username = str(from_user.get("username") or "")
        first_name = str(from_user.get("first_name") or "")
        self.db.touch_user(user_id, username, first_name)

        if self._is_admin(user_id):
            self._handle_admin_message(chat_id, user_id, message)
            return

        if (self.db.get_user(user_id) or {}).get("blocked"):
            self._say(chat_id, "🚫 دسترسی شما به بات مسدود شده است.")
            return

        if isinstance(message.get("sticker"), dict):
            return
        text = str(message.get("text") or "").strip()
        if not text:
            return
        command = text.split()[0].split("@")[0].casefold()
        if command == "/start" or text.casefold() in {"شروع مجدد", "start"}:
            self._delete_last(chat_id)
            self.send_user_start(chat_id)
            return
        if command == "/help":
            self._delete_last(chat_id)
            self._send_help(chat_id)
            return
        if text in USER_REPLY_ACTIONS:
            self._delete_last(chat_id)
            self._dispatch_user_action(chat_id, USER_REPLY_ACTIONS[text])
            return
        self._say(chat_id, "از دکمه‌های منو استفاده کن یا /start را بفرست.",
                  user_reply_keyboard())

    def _handle_admin_message(self, chat_id: int | str, user_id: int,
                              message: dict[str, Any]) -> None:
        if isinstance(message.get("sticker"), dict):
            if self.admin.handle_sticker(chat_id, user_id, message["sticker"]):
                return
        for kind in ("animation", "video", "document"):
            if isinstance(message.get(kind), dict):
                if self.admin.handle_media(chat_id, user_id, message[kind]):
                    return
        text = str(message.get("text") or "").strip()
        command = text.split()[0].split("@")[0].casefold() if text else ""
        if command == "/start" or text.casefold() in {"شروع مجدد", "start"}:
            self.admin.send_home(chat_id)
            return
        if text and self.admin.handle_text(chat_id, user_id, text):
            return
        if text in ADMIN_REPLY_ACTIONS:
            self.admin.handle_callback(chat_id, user_id, ADMIN_REPLY_ACTIONS[text])
            return
        self.admin.send_home(chat_id)

    # ------------------------------------------------------------------ #
    # User start and menus
    # ------------------------------------------------------------------ #

    def send_user_start(self, chat_id: int | str) -> None:
        sticker_id = self.db.media("sticker", "welcome")
        if sticker_id:
            try:
                self.api.send_sticker(chat_id, sticker_id)
            except BotAPIError as exc:
                self.logger.error("Welcome sticker failed; status=%s", exc.status)
        text = self.db.message("welcome")
        if MENU_HINT not in text:
            text = f"{text}\n\n{MENU_HINT}"
        self._say(chat_id, text, user_reply_keyboard())
        # The start message is the root; navigation must never delete it.
        self.last_messages.pop(chat_id, None)

    def _send_features(self, chat_id: int | str) -> None:
        self._say(chat_id, self.db.message("features_intro"), user_reply_keyboard())

    def _send_help(self, chat_id: int | str) -> None:
        self._say(chat_id, self.db.message("help"), user_reply_keyboard())

    def _send_status(self, chat_id: int | str) -> None:
        self._say(chat_id, self.db.message("project_status"), user_reply_keyboard())

    def _send_support(self, chat_id: int | str) -> None:
        text = self.db.message("support")
        text = text.replace("{support_id}", self.settings.support_id or "پشتیبانی")
        text = text.replace("{channel_url}", self.settings.channel_url or "—")
        self._say(chat_id, text, user_reply_keyboard())

    def _send_feature(self, chat_id: int | str, key: str) -> None:
        feature = self.db.feature(key)
        if not feature:
            self._say(chat_id, self.db.message("error"), user_reply_keyboard())
            return
        if feature["status"] == "DISABLED":
            text = self.db.message("maintenance")
        else:
            text = self.db.message(feature["message_key"])
        self._say(chat_id, text, feature_keyboard())

    # ------------------------------------------------------------------ #
    # Callbacks
    # ------------------------------------------------------------------ #

    def _handle_callback(self, callback: dict[str, Any]) -> None:
        callback_id = str(callback.get("id") or "")
        data = str(callback.get("data") or "")
        from_user = callback.get("from") or {}
        user_id = int(from_user.get("id") or 0)
        if callback_id:
            try:
                self.api.answer_callback_query(callback_id)
            except BotAPIError:
                pass
        message = callback.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id") or from_user.get("id")
        if chat_id is None or not user_id:
            return
        message_id = message.get("message_id")
        if isinstance(message_id, int):
            self.api.delete_message(chat_id, message_id)
            if self.last_messages.get(chat_id) == message_id:
                self.last_messages.pop(chat_id, None)
        self.db.touch_user(user_id, str(from_user.get("username") or ""),
                           str(from_user.get("first_name") or ""))

        if self._is_admin(user_id) and data.startswith("a:"):
            self.admin.handle_callback(chat_id, user_id, data)
            return
        if not self._is_admin(user_id) and (self.db.get_user(user_id) or {}).get("blocked"):
            self._say(chat_id, "🚫 دسترسی شما به بات مسدود شده است.")
            return

        self._dispatch_user_action(chat_id, data)

    def _dispatch_user_action(self, chat_id: int | str, action: str) -> None:
        if action == "u:start":
            self._say(chat_id, self.db.message("welcome"), user_reply_keyboard())
        elif action == "u:features":
            self._send_features(chat_id)
        elif action == "u:help":
            self._send_help(chat_id)
        elif action == "u:status":
            self._send_status(chat_id)
        elif action == "u:support":
            self._send_support(chat_id)
        elif action.startswith("feat:"):
            self._send_feature(chat_id, action.split(":", 1)[1])
        else:
            self._say(chat_id, self.db.message("error"), user_reply_keyboard())

    # ------------------------------------------------------------------ #
    # Send helper
    # ------------------------------------------------------------------ #

    def _say(self, chat_id: int | str, text: str,
             keyboard: dict[str, Any] | None = None) -> None:
        try:
            result = self.api.send_message(
                chat_id, text, reply_markup=keyboard, parse_mode="Markdown")
        except BotAPIError:
            result = self.api.send_message(chat_id, text, reply_markup=keyboard)
        if isinstance(result, dict) and isinstance(result.get("message_id"), int):
            self.last_messages[chat_id] = result["message_id"]

    def _delete_last(self, chat_id: int | str) -> None:
        message_id = self.last_messages.pop(chat_id, None)
        if message_id:
            self.api.delete_message(chat_id, message_id)
