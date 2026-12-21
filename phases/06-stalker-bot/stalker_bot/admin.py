"""Admin panel for messages, media, features, users and broadcasts."""
from __future__ import annotations

import logging
import threading
from typing import Any

from .api import BaleBotAPI, BotAPIError
from .assets import GifAsset
from .config import Settings
from .content import (
    ADMIN_BROADCAST_TEXT,
    ADMIN_FEATURES_TEXT,
    ADMIN_HOME_TEXT,
    ADMIN_MEDIA_TEXT,
    ADMIN_MESSAGES_TEXT,
    ADMIN_USERS_TEXT,
    FEATURE_DEFS,
    FEATURE_STATUS_LABELS,
    GIF_DEFS,
    MENU_HINT,
    MESSAGE_LABELS,
    STICKER_DEFS,
)
from .keyboards import (
    admin_reply_keyboard,
    admin_features_keyboard,
    admin_home_keyboard,
    admin_media_keyboard,
    admin_messages_keyboard,
    admin_users_keyboard,
    broadcast_audience_keyboard,
    broadcast_confirm_keyboard,
    broadcast_done_keyboard,
    broadcast_menu_keyboard,
    broadcast_progress_keyboard,
    broadcast_type_keyboard,
    feature_actions_keyboard,
    feature_confirm_keyboard,
    flow_cancel_keyboard,
    media_delete_confirm_keyboard,
    media_item_keyboard,
    media_list_keyboard,
    media_preview_keyboard,
    message_edit_keyboard,
    message_preview_keyboard,
    message_saved_keyboard,
    message_view_keyboard,
    user_actions_keyboard,
    user_confirm_keyboard,
    users_list_keyboard,
)
from .storage import Storage


class AdminPanel:
    def __init__(self, api: BaleBotAPI, assets: dict[str, GifAsset], storage: Storage,
                 settings: Settings, logger: logging.Logger):
        self.api = api
        self.assets = assets
        self.db = storage
        self.settings = settings
        self.logger = logger
        self.flows: dict[int, dict[str, Any]] = {}
        self.stop_events: dict[int, threading.Event] = {}
        self.last_messages: dict[int | str, int] = {}
        self.media_messages: dict[int | str, int] = {}
        self.replace_messages: set[tuple[Any, int]] = set()

    # ------------------------------------------------------------------ #
    # Entry
    # ------------------------------------------------------------------ #

    def send_home(self, chat_id: int | str) -> None:
        self._delete_media_message(chat_id)
        text = ADMIN_HOME_TEXT
        if MENU_HINT not in text:
            text = f"{text}\n\n{MENU_HINT}"
        self._say(chat_id, text, admin_reply_keyboard())
        self.last_messages.pop(chat_id, None)

    def handle_callback(self, chat_id: int | str, user_id: int, data: str) -> None:
        try:
            self._delete_replace_last(chat_id)
            self._delete_media_message(chat_id)
            self._route(chat_id, user_id, data.split(":"))
        except BotAPIError as exc:
            self.logger.error("Admin API call failed; method=%s status=%s", exc.method, exc.status)

    def handle_text(self, chat_id: int | str, user_id: int, text: str) -> bool:
        flow = self.flows.get(user_id)
        if not flow:
            return False
        kind = flow.get("type")
        if kind == "edit_message":
            self._delete_last(chat_id)
            self._preview_message(chat_id, user_id, text)
            return True
        if kind == "media_replace":
            self._delete_last(chat_id)
            self._say(chat_id, "لطفاً یک رسانه برای جایگزینی ارسال کن، یا انصراف بزن.",
                      flow_cancel_keyboard("media"))
            return True
        if kind == "user_search":
            self._handle_user_search(chat_id, user_id, text)
            return True
        if kind == "user_message":
            self._send_user_message(chat_id, user_id, text)
            return True
        if kind == "broadcast_text":
            flow.update({"content": text, "stage": "preview"})
            self._delete_last(chat_id)
            self._say(chat_id, f"👁️ پیش‌نمایش اطلاع‌رسانی:\n\n{text}",
                      broadcast_audience_keyboard())
            return True
        return False

    def handle_sticker(self, chat_id: int | str, user_id: int, sticker: dict[str, Any]) -> bool:
        flow = self.flows.get(user_id)
        if not flow or flow.get("type") != "media_replace":
            return False
        file_id = str(sticker.get("file_id") or sticker.get("fileId") or "")
        if not file_id:
            self._say(chat_id, "این استیکر شناسهٔ قابل ارسال ندارد.")
            return True
        kind = flow.get("kind", "sticker")
        flow.update({"file_id": file_id, "stage": "preview"})
        self._delete_last(chat_id)
        self._sticker(chat_id, file_id)
        self._say(chat_id, "👁️ پیش‌نمایش استیکر جدید", media_preview_keyboard(kind))
        return True

    def handle_media(self, chat_id: int | str, user_id: int, media: dict[str, Any]) -> bool:
        """Capture an incoming GIF/video/document for media replacement."""
        flow = self.flows.get(user_id)
        if not flow or flow.get("type") != "media_replace" or flow.get("kind") != "gif":
            return False
        file_id = str(media.get("file_id") or media.get("fileId") or "")
        if not file_id:
            self._say(chat_id, "این رسانه شناسهٔ قابل ارسال ندارد.")
            return True
        flow.update({"file_id": file_id, "stage": "preview"})
        self._delete_last(chat_id)
        self._animation(chat_id, file_id)
        self._say(chat_id, "👁️ پیش‌نمایش گیف جدید", media_preview_keyboard("gif"))
        return True

    # ------------------------------------------------------------------ #
    # Router
    # ------------------------------------------------------------------ #

    def _route(self, chat_id: int | str, user_id: int, parts: list[str]) -> None:
        head = parts[0]
        if head == "a":
            self._route_admin(chat_id, user_id, parts[1:])
        else:
            self._say(chat_id, "دستور نامعتبر است.", admin_home_keyboard())

    def _route_admin(self, chat_id: int | str, user_id: int, parts: list[str]) -> None:
        action = parts[0] if parts else "home"
        if action == "home":
            self.flows.pop(user_id, None)
            self.send_home(chat_id)
        elif action == "cancel":
            self._cancel_flow(chat_id, user_id, parts[1] if len(parts) > 1 else "home")
        elif action == "messages":
            self._say(chat_id, ADMIN_MESSAGES_TEXT, admin_messages_keyboard())
        elif action == "msg":
            self._show_message(chat_id, parts[1])
        elif action == "msg_edit":
            self._start_message_edit(chat_id, user_id, parts[1])
        elif action == "msg_view":
            self._show_message(chat_id, parts[1], preview=True)
        elif action == "msg_save":
            self._save_message(chat_id, user_id)
        elif action == "msg_retry":
            flow = self.flows.get(user_id) or {}
            self._start_message_edit(chat_id, user_id, str(flow.get("key")))
        elif action == "msg_cancel":
            self.flows.pop(user_id, None)
            self._say(chat_id, "تغییرات لغو شد.", admin_messages_keyboard())
        elif action == "media":
            self._media_menu(chat_id, parts)
        elif action == "medi" or action.startswith("med_"):
            self._media_action(chat_id, user_id, parts)
        elif action == "features":
            self._features_menu(chat_id)
        elif action.startswith("feat"):
            self._feature_action(chat_id, user_id, parts)
        elif action == "users":
            self._users_menu(chat_id, user_id, parts)
        elif action.startswith("user"):
            self._user_action(chat_id, user_id, parts)
        elif action == "broadcast":
            self._say(chat_id, ADMIN_BROADCAST_TEXT, broadcast_menu_keyboard())
        elif action.startswith("bcast"):
            self._broadcast_action(chat_id, user_id, parts)
        else:
            self.send_home(chat_id)

    def _cancel_flow(self, chat_id: int | str, user_id: int, target: str) -> None:
        self.flows.pop(user_id, None)
        self._delete_media_message(chat_id)
        if target in {"media", "users", "broadcast", "home"}:
            self._route_admin(chat_id, user_id, [target])
        else:
            self.send_home(chat_id)

    # ------------------------------------------------------------------ #
    # Messages
    # ------------------------------------------------------------------ #

    def _show_message(self, chat_id: int | str, key: str, *, preview: bool = False) -> None:
        if key not in MESSAGE_LABELS:
            self._say(chat_id, "این پیام تعریف نشده است.", admin_messages_keyboard())
            return
        label = MESSAGE_LABELS[key]
        text = self.db.message(key)
        title = "👁️ پیش‌نمایش" if preview else f"✏️ ویرایش {label}"
        self._say(chat_id, f"{title}\n\nمتن فعلی:\n{text}", message_view_keyboard(key))

    def _start_message_edit(self, chat_id: int | str, user_id: int, key: str) -> None:
        if key not in MESSAGE_LABELS:
            self._say(chat_id, "این پیام تعریف نشده است.", admin_messages_keyboard())
            return
        self.flows[user_id] = {"type": "edit_message", "key": key, "stage": "await_text"}
        self._say(
            chat_id,
            f"✏️ ویرایش {MESSAGE_LABELS[key]}\n\n"
            f"متن فعلی:\n{self.db.message(key)}\n\n"
            "متن جدید را ارسال کن. Markdown پشتیبانی می‌شود.",
            message_edit_keyboard(),
        )

    def _preview_message(self, chat_id: int | str, user_id: int, text: str) -> None:
        flow = self.flows.get(user_id) or {}
        key = str(flow.get("key") or "")
        if key not in MESSAGE_LABELS:
            self.flows.pop(user_id, None)
            self._say(chat_id, "جریان ویرایش منقضی شده است.", admin_messages_keyboard())
            return
        flow.update({"text": text, "stage": "preview"})
        self._say(chat_id, f"👁️ پیش‌نمایش پیام جدید\n\n{text}", message_preview_keyboard())

    def _save_message(self, chat_id: int | str, user_id: int) -> None:
        flow = self.flows.get(user_id) or {}
        key = str(flow.get("key") or "")
        text = str(flow.get("text") or "")
        if key not in MESSAGE_LABELS or not text:
            self._say(chat_id, "متنی برای ذخیره وجود ندارد.", admin_messages_keyboard())
            return
        self.db.set_message(key, text, user_id)
        self.flows.pop(user_id, None)
        self.logger.info("Admin message updated; key=%s", key)
        self._say(
            chat_id,
            f"✅ ذخیره موفق\n«{MESSAGE_LABELS[key]} با موفقیت به‌روزرسانی شد.»",
            message_saved_keyboard(key),
        )

    # ------------------------------------------------------------------ #
    # Media
    # ------------------------------------------------------------------ #

    def _media_menu(self, chat_id: int | str, parts: list[str]) -> None:
        if len(parts) == 1:
            self._say(chat_id, ADMIN_MEDIA_TEXT, admin_media_keyboard())
            return
        kind = parts[1]
        if kind == "gif":
            self._say(chat_id, "🎬 *کتابخانه گیف‌ها*\n\nگیف موردنظر را برای مدیریت انتخاب کن:",
                      media_list_keyboard("gif"))
            return
        if kind not in {"sticker", "gif"}:
            self._say(chat_id, "نوع رسانه ناشناخته است.", admin_media_keyboard())
            return
        labels = STICKER_DEFS if kind == "sticker" else GIF_DEFS
        self._say(chat_id, "🎭 *کتابخانه استیکرها*\n\nاستیکر موردنظر را انتخاب کن:",
                  media_list_keyboard(kind))

    def _media_action(self, chat_id: int | str, user_id: int, parts: list[str]) -> None:
        action = parts[0]
        if action == "medi":
            kind, key = parts[1], parts[2]
            self._show_media(chat_id, kind, key)
        elif action == "med_rep":
            kind, key = parts[1], parts[2]
            if kind not in {"sticker", "gif"}:
                self._say(chat_id, "نوع رسانه ناشناخته است.", admin_media_keyboard())
                return
            self.flows[user_id] = {"type": "media_replace", "kind": kind, "key": key, "stage": "await"}
            prompt = "🎭 استیکر جدید را برای من ارسال کن." if kind == "sticker" else "🎬 گیف جدید را برای من ارسال کن."
            self._say(chat_id, prompt, flow_cancel_keyboard("media"))
        elif action == "med_del":
            kind, key = parts[1], parts[2]
            label = (STICKER_DEFS if kind == "sticker" else GIF_DEFS).get(key, key)
            self._say(chat_id, f"⚠️ آیا از حذف «{label}» اطمینان داری؟",
                      media_delete_confirm_keyboard(kind, key))
        elif action == "med_del_yes":
            kind, key = parts[1], parts[2]
            self.db.delete_media(kind, key, user_id)
            self.flows.pop(user_id, None)
            self._say(chat_id, "🗑️ رسانه حذف شد. در صورت نبود جایگزین، بات از حالت پیش‌فرض استفاده می‌کند.",
                      media_list_keyboard(kind))
        elif action == "med_save":
            self._save_media(chat_id, user_id)
        elif action == "med_retry":
            flow = self.flows.get(user_id) or {}
            flow.update({"stage": "await"})
            kind = flow.get("kind", "sticker")
            self._say(chat_id, "🎭 استیکر جدید را ارسال کن." if kind == "sticker" else "🎬 گیف جدید را ارسال کن.",
                      flow_cancel_keyboard("media"))
        elif action == "med_cancel":
            self.flows.pop(user_id, None)
            self._say(chat_id, "تغییر رسانه لغو شد.", admin_media_keyboard())

    def _show_media(self, chat_id: int | str, kind: str, key: str) -> None:
        labels = STICKER_DEFS if kind == "sticker" else GIF_DEFS
        if key not in labels:
            self._say(chat_id, "این رسانه تعریف نشده است.", admin_media_keyboard())
            return
        self._delete_media_message(chat_id)
        file_id = self.db.media(kind, key)
        if file_id:
            if kind == "sticker":
                self._sticker(chat_id, file_id)
            else:
                self._animation(chat_id, file_id)
        elif kind == "gif":
            asset_key = {"no_result": "not_enough"}.get(key, key)
            asset = self.assets.get(asset_key)
            if asset is not None:
                self._gif_file(chat_id, asset)
        text = f"{labels[key]}\n\nشناسه رسانه: {file_id or 'ثبت نشده'}"
        self._say(chat_id, text, media_item_keyboard(kind, key, bool(file_id)))

    def _save_media(self, chat_id: int | str, user_id: int) -> None:
        flow = self.flows.get(user_id) or {}
        kind, key = str(flow.get("kind") or ""), str(flow.get("key") or "")
        file_id = str(flow.get("file_id") or "")
        labels = STICKER_DEFS if kind == "sticker" else GIF_DEFS
        if not file_id or kind not in {"sticker", "gif"} or key not in labels:
            self._say(chat_id, "رسانه‌ای برای ذخیره وجود ندارد.", admin_media_keyboard())
            return
        self.db.set_media(kind, key, file_id, user_id)
        self.flows.pop(user_id, None)
        self.logger.info("Admin media updated; kind=%s key=%s", kind, key)
        self._say(chat_id, "✅ رسانه با موفقیت جایگزین شد.", media_item_keyboard(kind, key, True))

    # ------------------------------------------------------------------ #
    # Features
    # ------------------------------------------------------------------ #

    def _features_menu(self, chat_id: int | str) -> None:
        features = self.db.features()
        lines = [ADMIN_FEATURES_TEXT, ""]
        for feature in features:
            label = FEATURE_DEFS[feature["key"]]["label"]
            status = FEATURE_STATUS_LABELS.get(feature["status"], feature["status"])
            lines.append(f"{label} — {status}")
        self._say(chat_id, "\n".join(lines), admin_features_keyboard(features))

    def _feature_action(self, chat_id: int | str, user_id: int, parts: list[str]) -> None:
        action = parts[0]
        if action == "feat":
            self._feature_detail(chat_id, parts[1])
        elif action in {"feat_enable", "feat_disable"}:
            key = parts[1]
            status = "ACTIVE" if action == "feat_enable" else "DISABLED"
            feature = self.db.feature(key)
            if not feature:
                self._say(chat_id, "قابلیت پیدا نشد.", admin_home_keyboard())
                return
            warning = (
                "⚠️ با فعال‌سازی این قابلیت، کاربران امکان دسترسی به آن را خواهند داشت. "
                "آیا از آماده بودن عملکرد آن اطمینان داری؟"
                if status == "ACTIVE" else
                "⚠️ با غیرفعال‌سازی، این قابلیت برای کاربران غیرفعال می‌شود. ادامه می‌دهی؟"
            )
            self._say(chat_id, warning, feature_confirm_keyboard(key, status))
        elif action == "feat_do":
            key, status = parts[1], parts[2]
            if status in {"ACTIVE", "DISABLED", "DEVELOPMENT"}:
                self.db.set_feature_status(key, status, user_id)
                self.logger.info("Admin feature status; key=%s status=%s", key, status)
                self._say(chat_id, "✅ وضعیت قابلیت به‌روزرسانی شد.", admin_features_keyboard(self.db.features()))
            else:
                self._say(chat_id, "وضعیت نامعتبر است.", admin_features_keyboard(self.db.features()))
        elif action == "feat_msg":
            key = parts[1]
            feature = self.db.feature(key)
            if feature:
                self._start_message_edit(chat_id, user_id, feature["message_key"])

    def _feature_detail(self, chat_id: int | str, key: str) -> None:
        feature = self.db.feature(key)
        if not feature:
            self._say(chat_id, "قابلیت پیدا نشد.", admin_features_keyboard(self.db.features()))
            return
        label = FEATURE_DEFS[key]["label"]
        status = FEATURE_STATUS_LABELS.get(feature["status"], feature["status"])
        message = self.db.message(feature["message_key"])
        self._say(
            chat_id,
            f"{label}\n\nوضعیت فعلی: {status}\n\nپیام کاربر:\n{message}",
            feature_actions_keyboard(key),
        )

    # ------------------------------------------------------------------ #
    # Users
    # ------------------------------------------------------------------ #

    def _users_menu(self, chat_id: int | str, user_id: int, parts: list[str]) -> None:
        action = parts[1] if len(parts) > 1 else ""
        if not action:
            self._say(chat_id, ADMIN_USERS_TEXT, admin_users_keyboard())
            return
        if action == "list":
            page = int(parts[2]) if len(parts) > 2 else 0
            self._list_users(chat_id, page)
        elif action == "search":
            self.flows[user_id] = {"type": "user_search"}
            self._say(chat_id, "🔎 شناسه عددی یا نام کاربری فرد موردنظر را ارسال کن.",
                      flow_cancel_keyboard("users"))
        elif action == "blocked":
            page = int(parts[2]) if len(parts) > 2 else 0
            self._list_blocked(chat_id, page)
        elif action == "stats":
            stats = self.db.stats()
            self._say(
                chat_id,
                "📊 آمار کاربران Persian Stalker\n\n"
                f"{stats['total']:,}\nکل کاربران\n\n"
                f"{stats['active']:,}\nکاربران فعال\n\n"
                f"{stats['today']:,}\nکاربران امروز\n\n"
                f"{stats['blocked']:,}\nمسدودشده‌ها",
                admin_users_keyboard(),
            )

    def _list_users(self, chat_id: int | str, page: int) -> None:
        limit = 5
        total = self.db.count_users()
        users = self.db.list_users(page * limit, limit)
        if not users:
            self._say(chat_id, "کاربری در این صفحه نیست.", admin_users_keyboard())
            return
        text = f"👥 فهرست کاربران\n\nصفحه {page + 1} از {max(1, (total + limit - 1) // limit)}\n"
        for user in users:
            text += f"\n{user.get('first_name') or user.get('username') or 'کاربر'}\nID: {user['user_id']}\n"
        self._say(chat_id, text, users_list_keyboard(users, page, page > 0, (page + 1) * limit < total),
                  replace=True)

    def _list_blocked(self, chat_id: int | str, page: int) -> None:
        users = self.db.blocked_users(page * 5, 5)
        if not users:
            self._say(chat_id, "کاربر مسدودشده‌ای وجود ندارد.", admin_users_keyboard())
            return
        self._say(chat_id, "🚫 فهرست کاربران مسدودشده",
                  users_list_keyboard(users, page, page > 0, len(users) == 5), replace=True)

    def _user_action(self, chat_id: int | str, user_id: int, parts: list[str]) -> None:
        action = parts[0]
        target = int(parts[1]) if len(parts) > 1 else 0
        if action == "user":
            user = self.db.get_user(target)
            if not user:
                self._say(chat_id, "❌ کاربری با مشخصات واردشده پیدا نشد.", admin_users_keyboard())
                return
            self._say(chat_id, self._user_text(user), user_actions_keyboard(target, bool(user["blocked"])))
        elif action in {"user_block", "user_unblock"}:
            self._say(chat_id, "⚠️ آیا از این تغییر اطمینان داری؟",
                      user_confirm_keyboard(target, "block" if action == "user_block" else "unblock"))
        elif action == "user_block_do":
            self.db.set_blocked(target, True)
            self._say(chat_id, "🚫 کاربر مسدود شد.", admin_users_keyboard())
        elif action == "user_unblock_do":
            self.db.set_blocked(target, False)
            self._say(chat_id, "♻️ مسدودیت کاربر برداشته شد.", admin_users_keyboard())
        elif action == "user_msg":
            self.flows[user_id] = {"type": "user_message", "target": target}
            self._say(chat_id, "📨 پیام موردنظر برای کاربر را ارسال کن.",
                      flow_cancel_keyboard("users"))

    def _user_text(self, user: dict[str, Any]) -> str:
        return (
            "👤 اطلاعات کاربر\n"
            f"- شناسه: {user['user_id']}\n"
            f"- نام: {user.get('first_name') or '-'}\n"
            f"- نام کاربری: @{user.get('username') or '-'}\n"
            f"- تاریخ عضویت: {user.get('joined_at')}\n"
            f"- تعداد درخواست‌ها: {user.get('requests', 0)}\n"
            f"- سکه: {user.get('coins', 0)}\n"
            f"- وضعیت: {'مسدود' if user.get('blocked') else 'فعال'}"
        )

    def _handle_user_search(self, chat_id: int | str, user_id: int, text: str) -> None:
        users = self.db.search_users(text)
        self.flows.pop(user_id, None)
        self._delete_last(chat_id)
        if not users:
            self._say(chat_id, "❌ کاربری با مشخصات واردشده پیدا نشد.", admin_users_keyboard())
            return
        user = users[0]
        self._say(chat_id, self._user_text(user), user_actions_keyboard(user["user_id"], bool(user["blocked"])))

    def _send_user_message(self, chat_id: int | str, user_id: int, text: str) -> None:
        flow = self.flows.pop(user_id, None) or {}
        target = int(flow.get("target") or 0)
        self._delete_last(chat_id)
        if not target:
            self._say(chat_id, "کاربر هدف مشخص نیست.", admin_users_keyboard())
            return
        try:
            self.api.send_message(target, text)
            self._say(chat_id, "✅ پیام ارسال شد.", admin_users_keyboard())
        except BotAPIError as exc:
            self._say(chat_id, f"❌ ارسال ناموفق بود ({exc.status}).", admin_users_keyboard())

    # ------------------------------------------------------------------ #
    # Broadcast
    # ------------------------------------------------------------------ #

    def _broadcast_action(self, chat_id: int | str, user_id: int, parts: list[str]) -> None:
        action = parts[0]
        if action == "broadcast":
            self._say(chat_id, ADMIN_BROADCAST_TEXT, broadcast_menu_keyboard())
        elif action == "bcast_new":
            self._say(chat_id, "📨 ایجاد اطلاع‌رسانی جدید\n\nنوع پیام را انتخاب کن:",
                      broadcast_type_keyboard())
        elif action == "bcast_type":
            kind = parts[1]
            if kind != "text":
                self._say(chat_id, "در نسخهٔ فعلی فقط اطلاع‌رسانی متنی پیاده‌سازی شده است.",
                          broadcast_type_keyboard())
                return
            self.flows[user_id] = {"type": "broadcast_text", "stage": "await"}
            self._say(chat_id, "📝 متن اطلاع‌رسانی را ارسال کن.",
                      flow_cancel_keyboard("broadcast"))
        elif action == "bcast_audience":
            self._broadcast_confirm(chat_id, user_id)
        elif action == "bcast_start":
            self._start_broadcast(chat_id, user_id)
        elif action == "bcast_stop":
            self._stop_broadcast(chat_id, user_id)
        elif action == "bcast_history":
            self._broadcast_history(chat_id)
        elif action == "bcast_scheduled":
            self._say(chat_id, "📅 پیام زمان‌بندی‌شده‌ای وجود ندارد. این قابلیت بعداً فعال می‌شود.",
                      broadcast_menu_keyboard())
        elif action == "bcast_soon":
            self._say(chat_id, "⏳ این گروه از مخاطبان در نسخهٔ بعدی فعال می‌شود؛ فعلاً «تمام کاربران» در دسترس است.",
                      broadcast_audience_keyboard())
        elif action == "bcast_retry":
            self._say(chat_id, "🔁 ارسال مجدد به ناموفق‌ها در نسخهٔ بعدی فعال می‌شود.",
                      broadcast_done_keyboard())
        elif action == "bcast_edit":
            self.flows[user_id] = {"type": "broadcast_text", "stage": "await"}
            self._say(chat_id, "📝 متن جدید را ارسال کن.",
                      flow_cancel_keyboard("broadcast"))
        elif action == "bcast_cancel":
            self.flows.pop(user_id, None)
            self._say(chat_id, "اطلاع‌رسانی لغو شد.", broadcast_menu_keyboard())
        elif action == "bcast_report":
            self._broadcast_history(chat_id)

    def _broadcast_confirm(self, chat_id: int | str, user_id: int) -> None:
        flow = self.flows.get(user_id) or {}
        content = str(flow.get("content") or "")
        if not content:
            self._say(chat_id, "ابتدا متن اطلاع‌رسانی را ارسال کن.", broadcast_menu_keyboard())
            return
        total = len(self.db.broadcast_users())
        flow.update({"stage": "confirm", "audience": "all"})
        self._say(
            chat_id,
            "⚠️ تأیید ارسال همگانی\n"
            f"- تعداد مخاطبان: {total:,} نفر\n- نوع پیام: متنی\n- زمان ارسال: اکنون\n\n"
            "آیا از ارسال این پیام اطمینان داری؟",
            broadcast_confirm_keyboard(),
        )

    def _start_broadcast(self, chat_id: int | str, user_id: int) -> None:
        flow = self.flows.pop(user_id, None) or {}
        content = str(flow.get("content") or "")
        if not content:
            self._say(chat_id, "محتوایی برای ارسال نیست.", broadcast_menu_keyboard())
            return
        users = self.db.broadcast_users()
        broadcast_id = self.db.create_broadcast("text", content, len(users))
        stop_event = threading.Event()
        self.stop_events[broadcast_id] = stop_event
        self._say(chat_id, f"📡 اطلاع‌رسانی شروع شد. مخاطبان: {len(users):,}",
                  broadcast_progress_keyboard())
        thread = threading.Thread(
            target=self._broadcast_worker,
            args=(chat_id, broadcast_id, content, users, stop_event),
            daemon=True,
        )
        thread.start()

    def _broadcast_worker(self, chat_id: int | str, broadcast_id: int, content: str,
                          users: list[int], stop_event: threading.Event) -> None:
        # A dedicated connection keeps the polling thread's sqlite connection safe.
        db = Storage(self.db.path)
        api = BaleBotAPI(self.settings)
        sent = failed = 0
        try:
            for index, target in enumerate(users, 1):
                if stop_event.is_set():
                    break
                try:
                    api.send_message(target, content, parse_mode="Markdown")
                    sent += 1
                    db.log_broadcast(broadcast_id, target, "SENT")
                except BotAPIError as exc:
                    failed += 1
                    db.log_broadcast(broadcast_id, target, "FAILED", str(exc.status or ""))
                if index % 50 == 0:
                    db.update_broadcast(broadcast_id, sent=sent, failed=failed)
                    try:
                        api.send_message(chat_id, f"📡 {index}/{len(users)} — موفق: {sent}، ناموفق: {failed}")
                    except BotAPIError:
                        pass
            status = "STOPPED" if stop_event.is_set() else "DONE"
            db.update_broadcast(broadcast_id, status=status, sent=sent, failed=failed)
            try:
                api.send_message(chat_id, f"✅ پایان اطلاع‌رسانی\nموفق: {sent}، ناموفق: {failed}",
                                 reply_markup=broadcast_done_keyboard())
            except BotAPIError:
                pass
        finally:
            self.stop_events.pop(broadcast_id, None)
            db.close()

    def _stop_broadcast(self, chat_id: int | str, user_id: int) -> None:
        for event in self.stop_events.values():
            event.set()
        self._say(chat_id, "⏸️ درخواست توقف ثبت شد. پیام‌های ارسال‌شده حذف نمی‌شوند.",
                  admin_home_keyboard())

    def _broadcast_history(self, chat_id: int | str) -> None:
        rows = self.db.broadcast_history()
        if not rows:
            self._say(chat_id, "📊 هنوز اطلاع‌رسانی‌ای ثبت نشده است.", broadcast_menu_keyboard())
            return
        lines = ["📊 تاریخچه ارسال‌ها"]
        for row in rows:
            lines.append(
                f"\n#{row['id']} — {row['kind']} — {row['status']}\n"
                f"موفق: {row['sent']}، ناموفق: {row['failed']}، کل: {row['total']}\n"
                f"زمان: {row['created_at']}"
            )
        self._say(chat_id, "\n".join(lines), broadcast_menu_keyboard())

    # ------------------------------------------------------------------ #
    # Small helpers
    # ------------------------------------------------------------------ #

    def _say(self, chat_id: int | str, text: str,
             keyboard: dict[str, Any] | None = None, *, replace: bool = False) -> None:
        try:
            result = self.api.send_message(
                chat_id, text, reply_markup=keyboard, parse_mode="Markdown")
        except BotAPIError:
            result = self.api.send_message(chat_id, text, reply_markup=keyboard)
        if isinstance(result, dict) and isinstance(result.get("message_id"), int):
            self.last_messages[chat_id] = result["message_id"]
            if replace:
                self.replace_messages.add((chat_id, result["message_id"]))

    def _delete_last(self, chat_id: int | str) -> None:
        message_id = self.last_messages.pop(chat_id, None)
        if message_id:
            self.api.delete_message(chat_id, message_id)

    def _delete_replace_last(self, chat_id: int | str) -> None:
        message_id = self.last_messages.get(chat_id)
        key = (chat_id, message_id) if isinstance(message_id, int) else None
        if key in self.replace_messages:
            self.last_messages.pop(chat_id, None)
            self.replace_messages.discard(key)
            self.api.delete_message(chat_id, message_id)

    def _remember_media(self, chat_id: int | str, result: Any) -> None:
        if isinstance(result, dict) and isinstance(result.get("message_id"), int):
            self.media_messages[chat_id] = result["message_id"]

    def _delete_media_message(self, chat_id: int | str) -> None:
        message_id = self.media_messages.pop(chat_id, None)
        if message_id:
            self.api.delete_message(chat_id, message_id)

    def _sticker(self, chat_id: int | str, file_id: str) -> None:
        try:
            self._remember_media(chat_id, self.api.send_sticker(chat_id, file_id))
        except BotAPIError as exc:
            self.logger.error("Admin sticker preview failed; status=%s", exc.status)

    def _animation(self, chat_id: int | str, file_id: str) -> None:
        try:
            self._remember_media(chat_id, self.api.send_animation(chat_id, file_id))
        except BotAPIError as exc:
            self.logger.error("Admin GIF preview failed; status=%s", exc.status)

    def _gif_file(self, chat_id: int | str, asset: GifAsset) -> None:
        try:
            self._remember_media(
                chat_id,
                self.api.send_gif(chat_id, asset.gif, webm=asset.webm,
                                  caption=f"{asset.emoji} {asset.label}"),
            )
        except BotAPIError as exc:
            self.logger.error("Admin GIF file preview failed; status=%s", exc.status)
