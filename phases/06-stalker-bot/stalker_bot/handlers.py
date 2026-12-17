"""Update handling for the Stalker bot's GIF test stage."""
from __future__ import annotations

import logging
from typing import Any

from .api import BaleBotAPI, BotAPIError
from .assets import GifAsset, asset_for_text
from .keyboards import main_menu

WELCOME_TEXT = (
    "👋 به *PERSIAN STALKER* خوش اومدی!\n\n"
    "🕵️‍♂️ اینجا ردپاها گم نمی‌شن!\n\n"
    "با Persian Stalker می‌تونی پیام‌های عمومی رو در گروه‌های تلگرام جست‌وجو کنی، "
    "ردپاهای دیجیتال رو پیدا کنی و اطلاعات به‌دست‌اومده رو یکجا بررسی کنی.\n\n"
    "⚡ سریع، هوشمند و یکپارچه.\n\n"
    "🔍 آماده‌ای جست‌وجو رو شروع کنی؟\n\n"
    "*Let's Find The Footprints!* 🖤"
)
MENU_TEXT = (
    "🎛 **منوی تست گیف‌ها**\n"
    "روی هر دکمه بزن تا همان گیف ارسال شود:"
)
HELP_TEXT = (
    "راهنما:\n"
    "• /start — شروع و ارسال گیف خوش‌آمدگویی\n"
    "• /menu — نمایش منوی گیف‌ها\n"
    "• نام گیف را بنویس: 1-Wellcome تا 5-Not Enough"
)


class BotHandlers:
    def __init__(self, api: BaleBotAPI, assets: dict[str, GifAsset], logger: logging.Logger):
        self.api = api
        self.assets = assets
        self.logger = logger

    # ------------------------------------------------------------------ #
    # Public entry points
    # ------------------------------------------------------------------ #

    def handle_update(self, update: dict[str, Any]) -> None:
        try:
            if "callback_query" in update:
                self._handle_callback(update["callback_query"])
            elif "message" in update:
                self._handle_message(update["message"])
        except BotAPIError as exc:
            self.logger.error("Bot API call failed; method=%s status=%s",
                              exc.method, exc.status)
        except Exception as exc:  # noqa: BLE001 - one update must not stop polling
            self.logger.error("Update handling failed; type=%s", type(exc).__name__)

    def send_start(self, chat_id: int | str) -> None:
        self._send_gif(chat_id, "welcome")
        try:
            self.api.send_message(chat_id, WELCOME_TEXT,
                                  reply_markup=main_menu(self.assets),
                                  parse_mode="Markdown")
        except BotAPIError:
            # Some Bale deployments reject Markdown; send the same copy as plain text.
            self.api.send_message(chat_id, WELCOME_TEXT, reply_markup=main_menu(self.assets))

    def send_menu(self, chat_id: int | str) -> None:
        self.api.send_message(chat_id, MENU_TEXT, reply_markup=main_menu(self.assets))

    # ------------------------------------------------------------------ #
    # Dispatch
    # ------------------------------------------------------------------ #

    def _handle_message(self, message: dict[str, Any]) -> None:
        chat_id = (message.get("chat") or {}).get("id")
        if chat_id is None:
            return
        text = str(message.get("text") or "").strip()
        if not text:
            return

        command = text.split()[0].split("@")[0].casefold()
        if command == "/start":
            self.send_start(chat_id)
            return
        if command == "/menu":
            self.send_menu(chat_id)
            return
        if command in {"/help", "/about"}:
            self.api.send_message(chat_id, HELP_TEXT, reply_markup=main_menu(self.assets))
            return

        asset = asset_for_text(self.assets, text)
        if asset is not None:
            self._send_gif(chat_id, asset.key)
            return
        self.api.send_message(
            chat_id,
            "این گزینه را نشناختم. یکی از دکمه‌های منو را بزن یا /start را بفرست.",
            reply_markup=main_menu(self.assets),
        )

    def _handle_callback(self, callback: dict[str, Any]) -> None:
        callback_id = str(callback.get("id") or "")
        data = str(callback.get("data") or "")
        if callback_id:
            self.api.answer_callback_query(callback_id)
        message = callback.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        if chat_id is None:
            chat_id = (callback.get("from") or {}).get("id")
        if chat_id is None:
            return
        if data.startswith("gif:"):
            self._send_gif(chat_id, data.split(":", 1)[1])
        elif data == "menu:main":
            self.send_menu(chat_id)

    # ------------------------------------------------------------------ #
    # Assets
    # ------------------------------------------------------------------ #

    def _send_gif(self, chat_id: int | str, key: str) -> None:
        asset = self.assets.get(key)
        if asset is None:
            self.api.send_message(chat_id, "این گیف تعریف نشده است.")
            return
        self.api.send_gif(
            chat_id, asset.gif, webm=asset.webm,
            caption=f"{asset.emoji} {asset.label}\n{asset.caption}",
        )
        self.logger.info("GIF sent; key=%s method=%s", key,
                         getattr(self.api, "last_send_method", None))
