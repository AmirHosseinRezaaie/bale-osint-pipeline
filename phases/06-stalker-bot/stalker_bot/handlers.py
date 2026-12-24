"""User-facing behavior and admin routing for the Persian Stalker bot."""
from __future__ import annotations

import logging
import uuid
from typing import Any

from .admin import AdminPanel
from .api import BaleBotAPI, BotAPIError
from .assets import GifAsset
from .config import Settings
from .content import MENU_HINT
from .history import (
    format_local_time,
    load_activity,
    load_last_search,
    record_activity,
    save_last_search,
)
from .keyboards import (
    ADMIN_REPLY_ACTIONS,
    USER_REPLY_ACTIONS,
    feature_keyboard,
    search_intro_keyboard,
    search_results_keyboard,
    stalk_back_keyboard,
    stalk_download_keyboard,
    stalk_mode_keyboard,
    stalk_pager_keyboard,
    stalk_panel_keyboard,
    stalk_types_keyboard,
    user_reply_keyboard,
)
from .search import (
    SEARCH_FILTERS,
    SearchEngine,
    SearchOutcome,
    filter_hits,
    paginate,
    refresh_hit_links,
    render_search_page,
    safe_keyword,
    sort_hits,
)
from .live import LiveStalkService
from .storage import Storage
from .stalk import (
    StalkDataError,
    StalkReport,
    export_report,
    render_deep,
    render_groups,
    render_messages,
    render_surface,
    render_types,
)


def _plain_label(value: str) -> str:
    text = str(value or "")
    for char in "*`[]()":
        text = text.replace(char, "")
    return text.replace("_", "\\_")


class BotHandlers:
    def __init__(
        self,
        api: BaleBotAPI,
        assets: dict[str, GifAsset],
        logger: logging.Logger,
        *,
        storage: Storage,
        settings: Settings,
        search_engine: SearchEngine | None = None,
        stalk_service: Any | None = None,
    ):
        self.api = api
        self.assets = assets
        self.logger = logger
        self.db = storage
        self.settings = settings
        self.admin = AdminPanel(api, assets, storage, settings, logger)
        self.last_messages: dict[int | str, int] = {}
        self.replace_messages: set[tuple[Any, int]] = set()
        self.search_engine = search_engine or SearchEngine(settings, logger)
        self.search_state: dict[int, dict[str, Any]] = {}
        self.search_sessions: dict[str, dict[str, Any]] = {}
        self.stalk_service = stalk_service or LiveStalkService(settings, logger)
        self.stalk_state: dict[int, dict[str, str]] = {}
        self.stalk_reports: dict[str, dict[str, Any]] = {}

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

        if isinstance(message.get("sticker"), dict) and not (
            user_id in self.stalk_state and self.stalk_state[user_id].get("mode") == "forward"
        ):
            return
        text = str(message.get("text") or "").strip()
        if not text and user_id not in self.stalk_state:
            return
        command = text.split()[0].split("@")[0].casefold() if text else ""
        if command == "/start" or text.casefold() in {"شروع مجدد", "start"}:
            self.search_state.pop(user_id, None)
            self.stalk_state.pop(user_id, None)
            self.send_user_start(chat_id)
            return
        if command == "/help":
            self.search_state.pop(user_id, None)
            self.stalk_state.pop(user_id, None)
            self._send_help(chat_id)
            return
        if text in USER_REPLY_ACTIONS:
            self.search_state.pop(user_id, None)
            self.stalk_state.pop(user_id, None)
            action = USER_REPLY_ACTIONS[text]
            if action == "feat:stalk" and str((message.get("chat") or {}).get("type") or "private") != "private":
                self._say(chat_id, "گزارش استاک فقط در گفت‌وگوی خصوصی بات قابل مشاهده است.", user_reply_keyboard())
                return
            self._dispatch_user_action(chat_id, user_id, action)
            return
        if user_id in self.search_state:
            self._handle_search_keyword(chat_id, user_id, text)
            return
        if user_id in self.stalk_state:
            self._handle_stalk_input(chat_id, user_id, text, message)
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
            self.stalk_state.pop(user_id, None)
            self.admin.flows.pop(user_id, None)
            self.admin.send_home(chat_id)
            return
        if text in ADMIN_REPLY_ACTIONS:
            self.stalk_state.pop(user_id, None)
            self.admin.flows.pop(user_id, None)
            action = ADMIN_REPLY_ACTIONS[text]
            if action.startswith("st:"):
                if str((message.get("chat") or {}).get("type") or "private") != "private":
                    self._say(chat_id, "گزارش استاک فقط در گفت‌وگوی خصوصی بات قابل مشاهده است.",
                              user_reply_keyboard())
                    return
                self._handle_stalk_callback(chat_id, user_id, action)
            else:
                self.admin.handle_callback(chat_id, user_id, action)
            return
        if user_id in self.stalk_state:
            self._handle_stalk_input(chat_id, user_id, text, message)
            return
        if text and self.admin.handle_text(chat_id, user_id, text):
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
    # Global search
    # ------------------------------------------------------------------ #

    def _start_search(self, chat_id: int | str, user_id: int) -> None:
        feature = self.db.feature("search")
        if feature and feature["status"] == "DISABLED":
            self._say(chat_id, self.db.message("maintenance"), user_reply_keyboard())
            return
        user = self.db.get_user(user_id)
        coins = int((user or {}).get("coins", 0) or 0)
        if coins <= 0:
            self._send_state_sticker(chat_id, "not_enough")
            text = self.db.message("search_not_enough")
            self._say(chat_id, text, search_intro_keyboard())
            return
        self.search_state[user_id] = {"stage": "await_keyword"}
        self._say(chat_id, self.db.message("search"), search_intro_keyboard())

    def _handle_search_keyword(self, chat_id: int | str, user_id: int, text: str) -> None:
        self.search_state.pop(user_id, None)
        keyword = text.strip()
        if not keyword or len(keyword) > 100:
            self._say(chat_id, self.db.message("error"), search_intro_keyboard())
            return
        feature = self.db.feature("search")
        if feature and feature["status"] == "DISABLED":
            self._say(chat_id, self.db.message("maintenance"), user_reply_keyboard())
            return
        user = self.db.get_user(user_id)
        if int((user or {}).get("coins", 0) or 0) <= 0:
            self._send_state_sticker(chat_id, "not_enough")
            self._say(chat_id, self.db.message("search_not_enough"), search_intro_keyboard())
            return

        self._send_state_sticker(chat_id, "search")
        try:
            outcome = self.search_engine.search(keyword)
        except Exception as exc:  # noqa: BLE001 - one search must not kill polling
            self.logger.error("Search failed; type=%s", type(exc).__name__)
            self._say(chat_id, self.db.message("search_error"), search_intro_keyboard())
            return
        if not isinstance(outcome, SearchOutcome):
            outcome = SearchOutcome()
        if outcome.sessions_ok <= 0:
            self._say(chat_id, self.db.message("search_error"), search_intro_keyboard())
            return
        if not self.db.spend_coins(user_id, 1):
            self._send_state_sticker(chat_id, "not_enough")
            self._say(chat_id, self.db.message("search_not_enough"), search_intro_keyboard())
            return
        save_last_search(self.settings.state_dir, user_id, keyword, outcome.hits)
        record_activity(
            self.settings.state_dir, user_id, "search",
            keyword=keyword, count=len(outcome.hits),
        )
        if not outcome.hits:
            self._send_state_sticker(chat_id, "surprise")
            self._say(
                chat_id,
                self.db.message("search_no_results").replace("{keyword}", safe_keyword(keyword)),
                search_intro_keyboard(),
            )
            return
        session_id = uuid.uuid4().hex[:8]
        self.search_sessions[session_id] = {
            "keyword": keyword,
            "hits": list(outcome.hits),
            "owner": user_id,
        }
        if len(self.search_sessions) > 60:
            oldest = next(iter(self.search_sessions))
            self.search_sessions.pop(oldest, None)
        self._render_search_page(chat_id, session_id, 1, "all")

    def _render_search_page(self, chat_id: int | str, session_id: str,
                            page: int, filter_key: str) -> None:
        session = self.search_sessions.get(session_id)
        if session is None:
            self._say(chat_id, self.db.message("search_error"), search_intro_keyboard())
            return
        if filter_key not in SEARCH_FILTERS:
            filter_key = "all"
        # Public (linked) results always occupy the first pages; private peers
        # without a usable link are pushed to the final pages.
        filtered = sort_hits(filter_hits(session["hits"], filter_key))
        page_hits, current, pages = paginate(filtered, page, self.settings.search_page_size)
        text = render_search_page(
            session["keyword"], page_hits,
            page=current, pages=pages, filter_key=filter_key, total=len(filtered),
            archived=bool(session.get("archived")),
        )
        keyboard = search_results_keyboard(session_id, current, pages, filter_key)
        self._say(chat_id, text, keyboard, replace=True)

    def _show_archive(self, chat_id: int | str, user_id: int) -> None:
        entry = load_last_search(self.settings.state_dir, user_id)
        if not entry or not entry.get("keyword"):
            self._say(chat_id, self.db.message("archive"), feature_keyboard())
            return
        session_id = uuid.uuid4().hex[:8]
        self.search_sessions[session_id] = {
            "keyword": entry["keyword"],
            "hits": refresh_hit_links(entry.get("hits") or [], self.settings),
            "owner": user_id,
            "archived": True,
        }
        if len(self.search_sessions) > 60:
            oldest = next(iter(self.search_sessions))
            self.search_sessions.pop(oldest, None)
        self._render_search_page(chat_id, session_id, 1, "all")

    def _show_reports(self, chat_id: int | str, user_id: int) -> None:
        items = load_activity(self.settings.state_dir, user_id)
        if not items:
            self._say(chat_id, self.db.message("reports"), feature_keyboard())
            return
        divider = "━━━━━━━━━━━━━━━"
        lines = ["📊 *گزارش عملکردهای اخیر*", divider, ""]
        for index, item in enumerate(items, 1):
            when = format_local_time(str(item.get("created_at") or ""))
            when_label = f" • 🕒 {when}" if when else ""
            if item.get("kind") == "search":
                lines.append(
                    f"{index}. 🔍 *جست‌وجو* «{safe_keyword(str(item.get('keyword') or ''))}»"
                )
                lines.append(f"   📄 {int(item.get('count', 0) or 0):,} نتیجه{when_label}")
            elif item.get("kind") == "stalk":
                target = _plain_label(str(item.get("target") or ""))
                lines.append(f"{index}. 🕵️ *استاک* {target or '—'}")
                lines.append(
                    f"   👥 {int(item.get('groups', 0) or 0):,} گروه • "
                    f"💬 {int(item.get('messages', 0) or 0):,} پیام{when_label}"
                )
            else:
                lines.append(f"{index}. 📌 عملکرد{when_label}")
            lines.append("────────────────")
        lines.append("فقط ۳ عملکرد آخر نمایش داده می‌شود.")
        self._say(chat_id, "\n".join(lines), feature_keyboard())

    def _handle_search_callback(self, chat_id: int | str, user_id: int, data: str) -> None:
        parts = data.split(":")
        if len(parts) < 4:
            self._say(chat_id, self.db.message("error"), user_reply_keyboard())
            return
        _, session_id, page_value, filter_key = parts[0], parts[1], parts[2], parts[3]
        session = self.search_sessions.get(session_id)
        if session is None:
            self._say(chat_id, self.db.message("search_error"), search_intro_keyboard())
            return
        if int(session.get("owner") or 0) != int(user_id):
            self._say(chat_id, "این جست‌وجو متعلق به شما نیست.", user_reply_keyboard())
            return
        try:
            page = int(page_value)
        except (TypeError, ValueError):
            page = 1
        if filter_key not in SEARCH_FILTERS:
            filter_key = "all"
        self._render_search_page(chat_id, session_id, page, filter_key)

    # ------------------------------------------------------------------ #
    # Stalk reports (live Phase 02/03 RPC flow)
    # ------------------------------------------------------------------ #

    def _start_stalk(self, chat_id: int | str, user_id: int) -> None:
        feature = self.db.feature("stalk")
        if feature and feature["status"] == "DISABLED":
            self._say(chat_id, self.db.message("maintenance"), user_reply_keyboard())
            return
        self.stalk_state.pop(user_id, None)
        self._say(chat_id, "یکی از گزینه‌های زیر رو انتخاب کنید:", stalk_mode_keyboard())

    def _stalk_mode(self, chat_id: int | str, user_id: int, mode: str) -> None:
        if mode not in {"username", "uid", "forward", "test"}:
            self._say(chat_id, self.db.message("error"), stalk_mode_keyboard())
            return
        self.stalk_state[user_id] = {"mode": mode}
        if mode == "forward":
            prompt = "پیام فورواردشده از حساب مجاز را ارسال کن. شناسهٔ فرستندهٔ اصلی بررسی می‌شود."
        elif mode == "test":
            prompt = "شناسهٔ حساب تستی را وارد کن؛ این گزینه از همان گزارش واقعی فازهای ۲ و ۳ استفاده می‌کند."
        elif mode == "uid":
            prompt = "یوزر آیدی عددی حساب مجاز را ارسال کن:"
        else:
            prompt = "یوزرنیم حساب مجاز را با یا بدون @ ارسال کن:"
        self._say(chat_id, prompt, stalk_back_keyboard())

    def _handle_stalk_input(self, chat_id: int | str, user_id: int, text: str,
                            message: dict[str, Any]) -> None:
        state = self.stalk_state.get(user_id) or {}
        mode = state.get("mode", "username")
        raw = text
        if mode == "forward":
            origin = message.get("forward_origin") or {}
            forwarded = (message.get("forward_from") or message.get("forward_sender")
                         or origin.get("sender_user") or origin.get("user") or {})
            forwarded_id = forwarded.get("id") or forwarded.get("user_id")
            forwarded_username = forwarded.get("username") or forwarded.get("nick")
            if forwarded_id:
                raw = str(forwarded_id)
            elif forwarded_username:
                raw = str(forwarded_username)
            else:
                self._say(chat_id, "این پیام اطلاعات فرستندهٔ اصلی را ندارد. یک پیام فورواردشدهٔ قابل‌شناسایی بفرست.", stalk_back_keyboard())
                return
        if mode == "uid" and not raw.strip().lstrip("@").isdecimal():
            self._say(chat_id, "برای این روش فقط شناسهٔ عددی معتبر است. دوباره ارسال کن.", stalk_back_keyboard())
            return
        self.stalk_state.pop(user_id, None)
        self._send_state_sticker(chat_id, "success")
        try:
            report = self.stalk_service.collect(raw)
        except (ValueError, StalkDataError) as exc:
            self._say(chat_id, str(exc), stalk_mode_keyboard())
            return
        report_id = uuid.uuid4().hex[:8]
        self.stalk_reports[report_id] = {"owner": user_id, "report": report}
        if len(self.stalk_reports) > 40:
            self.stalk_reports.pop(next(iter(self.stalk_reports)), None)
        target = f"@{report.username}" if report.username else str(report.uid or report.identifier)
        record_activity(
            self.settings.state_dir, user_id, "stalk",
            target=target, groups=report.group_count, messages=report.message_count,
        )
        self._say_stalk(chat_id, render_surface(report), {
            "inline_keyboard": [[{"text": "مشاهده استاک عمیق", "callback_data": f"st:deep:{report_id}"}],
                                [{"text": "بازگشت", "callback_data": "st:back"}]],
        })

    def _get_stalk_report(self, chat_id: int | str, user_id: int, report_id: str) -> StalkReport | None:
        entry = self.stalk_reports.get(report_id)
        if not entry or int(entry.get("owner") or 0) != int(user_id):
            self._say(chat_id, "این گزارش وجود ندارد یا متعلق به شما نیست.", user_reply_keyboard())
            return None
        return entry["report"]

    def _handle_stalk_callback(self, chat_id: int | str, user_id: int, data: str) -> None:
        parts = data.split(":")
        if len(parts) < 2:
            return
        action = parts[1]
        if action == "back":
            self.stalk_state.pop(user_id, None)
            if self._is_admin(user_id):
                self.admin.send_home(chat_id)
            else:
                self._send_features(chat_id)
            return
        if len(parts) < 3:
            return
        report_id = parts[2]
        if action == "menu":
            self._start_stalk(chat_id, user_id)
            return
        if action == "mode":
            self._stalk_mode(chat_id, user_id, report_id)
            return
        if action == "noop":
            return
        if action == "soon":
            self._say(chat_id, "این بخش به زودی فعال خواهد شد.", {"inline_keyboard": [[{"text": "Ok", "callback_data": f"st:panel:{report_id}"}]]})
            return
        report = self._get_stalk_report(chat_id, user_id, report_id)
        if report is None:
            return
        if action == "deep":
            self._say_stalk(chat_id, render_deep(report), stalk_panel_keyboard(report_id))
        elif action == "panel":
            self._say_stalk(chat_id, render_deep(report), stalk_panel_keyboard(report_id))
        elif action == "types":
            self._say_stalk(chat_id, render_types(report), stalk_types_keyboard(report_id, dict(report.type_counts)))
        elif action in {"groups", "common", "favorites"}:
            try:
                page = max(1, int(parts[3]))
            except (IndexError, ValueError):
                page = 1
            common = action == "common"
            # Reuse the report renderer with the selected list for favourites.
            original = report.groups
            if action == "favorites":
                report.groups = report.favorites
            text, pages = render_groups(report, page, self.settings.stalk_page_size, common=common)
            report.groups = original
            self._say_stalk(chat_id, text, stalk_pager_keyboard(report_id, action, page, pages), replace=True)
        elif action == "messages":
            try:
                page = max(1, int(parts[3]))
                kind = parts[4] if len(parts) > 4 else "all"
            except (IndexError, ValueError):
                page, kind = 1, "all"
            text, pages = render_messages(report, page, self.settings.stalk_page_size, kind)
            self._say_stalk(chat_id, text, stalk_pager_keyboard(report_id, action, page, pages, kind), replace=True)
        elif action == "download":
            self._say(chat_id, f"فرمت فایل خروجی پیام‌های {report.username or report.uid} را انتخاب کن:", stalk_download_keyboard(report_id))
        elif action == "export":
            fmt = parts[3] if len(parts) > 3 else "txt"
            if fmt not in {"csv", "json", "html", "txt"}:
                fmt = "txt"
            export_dir = self.settings.state_dir / "stalk_exports"
            path = export_report(report, fmt, export_dir / f"report_{report_id}.{fmt}")
            try:
                self.api.send_document(chat_id, path, caption=f"گزارش {report.username or report.uid}")
            except (BotAPIError, OSError) as exc:
                self.logger.error("Stalk export delivery failed; type=%s", type(exc).__name__)
                self._say(chat_id, "ارسال فایل ناموفق بود. دوباره تلاش کن.", stalk_download_keyboard(report_id))
            finally:
                path.unlink(missing_ok=True)
        elif action == "share":
            self._say_stalk(chat_id, "متن خلاصهٔ گزارش برای اشتراک‌گذاری:\n\n" + render_surface(report), stalk_panel_keyboard(report_id))

    def _send_state_sticker(self, chat_id: int | str, key: str) -> None:
        media_key = {"not_enough": "no_result"}.get(key, key)
        file_id = self.db.media("sticker", media_key)
        if not file_id:
            return
        try:
            self.api.send_sticker(chat_id, file_id)
        except BotAPIError as exc:
            self.logger.error("Search state sticker failed; key=%s status=%s", key, exc.status)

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
        replace_key = (chat_id, message_id) if isinstance(message_id, int) else None
        if replace_key in self.replace_messages:
            self.api.delete_message(chat_id, message_id)
            self.replace_messages.discard(replace_key)
            if self.last_messages.get(chat_id) == message_id:
                self.last_messages.pop(chat_id, None)
        self.db.touch_user(user_id, str(from_user.get("username") or ""),
                           str(from_user.get("first_name") or ""))

        if self._is_admin(user_id) and data.startswith("a:"):
            self.search_state.pop(user_id, None)
            self.admin.handle_callback(chat_id, user_id, data)
            return
        if not self._is_admin(user_id) and (self.db.get_user(user_id) or {}).get("blocked"):
            self._say(chat_id, "🚫 دسترسی شما به بات مسدود شده است.")
            return

        if data.startswith("sr:"):
            self._handle_search_callback(chat_id, user_id, data)
            return
        if data.startswith("st:"):
            if str((message.get("chat") or {}).get("type") or "private") != "private":
                self._say(chat_id, "گزارش استاک فقط در گفت‌وگوی خصوصی بات قابل مشاهده است.", user_reply_keyboard())
                return
            self._handle_stalk_callback(chat_id, user_id, data)
            return
        self.search_state.pop(user_id, None)
        self.stalk_state.pop(user_id, None)
        self._dispatch_user_action(chat_id, user_id, data)

    def _dispatch_user_action(self, chat_id: int | str, user_id: int, action: str) -> None:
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
            key = action.split(":", 1)[1]
            if key == "search":
                self._start_search(chat_id, user_id)
            elif key == "stalk":
                self._start_stalk(chat_id, user_id)
            elif key == "archive":
                self._show_archive(chat_id, user_id)
            elif key == "reports":
                self._show_reports(chat_id, user_id)
            else:
                self._send_feature(chat_id, key)
        else:
            self._say(chat_id, self.db.message("error"), user_reply_keyboard())

    # ------------------------------------------------------------------ #
    # Send helper
    # ------------------------------------------------------------------ #

    def _say(self, chat_id: int | str, text: str,
             keyboard: dict[str, Any] | None = None, *,
             protect_content: bool = False, replace: bool = False) -> None:
        try:
            result = self.api.send_message(
                chat_id, text, reply_markup=keyboard, parse_mode="Markdown",
                protect_content=protect_content)
        except BotAPIError:
            try:
                result = self.api.send_message(
                    chat_id, text, reply_markup=keyboard,
                    protect_content=protect_content)
            except BotAPIError:
                result = self.api.send_message(chat_id, text, reply_markup=keyboard)
        if isinstance(result, dict) and isinstance(result.get("message_id"), int):
            self.last_messages[chat_id] = result["message_id"]
            if replace:
                self.replace_messages.add((chat_id, result["message_id"]))

    def _say_stalk(self, chat_id: int | str, text: str,
                   keyboard: dict[str, Any] | None = None, *,
                   replace: bool = False) -> None:
        self._say(chat_id, text, keyboard, protect_content=True, replace=replace)

    def _delete_last(self, chat_id: int | str) -> None:
        message_id = self.last_messages.pop(chat_id, None)
        if message_id:
            self.api.delete_message(chat_id, message_id)
