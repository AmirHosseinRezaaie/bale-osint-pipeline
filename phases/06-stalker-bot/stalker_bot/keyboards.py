"""Inline keyboards for the user and admin panels."""
from __future__ import annotations

from typing import Any

from .content import (
    FEATURE_DEFS,
    FEATURE_STATUS_LABELS,
    GIF_DEFS,
    MESSAGE_LABELS,
    STICKER_DEFS,
)
from .search import SEARCH_FILTERS


def _rows(buttons: list[dict[str, str]], columns: int = 1) -> list[list[dict[str, str]]]:
    return [buttons[index:index + columns] for index in range(0, len(buttons), columns)]


def _button(text: str, data: str) -> dict[str, str]:
    return {"text": text, "callback_data": data}


# --------------------------------------------------------------------------- #
# User
# --------------------------------------------------------------------------- #


def start_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("🔍 آشنایی با قابلیت‌ها", "u:features"),
        _button("📖 راهنمای بات", "u:help"),
        _button("📡 وضعیت پروژه", "u:status"),
        _button("💬 ارتباط با پشتیبانی", "u:support"),
    ], 2)}


def main_menu_keyboard() -> dict[str, Any]:
    buttons = [
        _button(FEATURE_DEFS[key]["label"], f"feat:{key}") for key in FEATURE_DEFS
    ]
    buttons.append(_button("💬 پشتیبانی", "u:support"))
    buttons.append(_button("🔙 بازگشت", "u:start"))
    return {"inline_keyboard": _rows(buttons, 2)}


def feature_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("🔙 بازگشت به منوی اصلی", "u:features"),
        _button("💬 ارتباط با پشتیبانی", "u:support"),
    ], 2)}


def support_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("🔙 بازگشت به منوی اصلی", "u:features"),
    ])}


def search_intro_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": [[
        _button("🔙 بازگشت به منوی اصلی", "u:features"),
    ]]}


def search_results_keyboard(
    session_id: str,
    page: int,
    pages: int,
    active_filter: str = "all",
) -> dict[str, Any]:
    """Filter buttons for all nine result types plus first/prev/next/last."""
    filters: list[dict[str, str]] = []
    for key, (emoji, label) in SEARCH_FILTERS.items():
        prefix = "✅ " if key == active_filter else ""
        filters.append(_button(
            f"{prefix}{emoji} {label}",
            f"sr:{session_id}:1:{key}",
        ))
    rows = _rows(filters, 5)
    rows.append([
        _button("⏪", f"sr:{session_id}:1:{active_filter}"),
        _button("◀️", f"sr:{session_id}:{max(1, page - 1)}:{active_filter}"),
        _button("▶️", f"sr:{session_id}:{min(pages, page + 1)}:{active_filter}"),
        _button("⏩", f"sr:{session_id}:{pages}:{active_filter}"),
    ])
    rows.append([_button("🔙 بازگشت به منوی اصلی", "u:features")])
    return {"inline_keyboard": rows}


def stalk_mode_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("1- استاک با یوزرنیم", "st:mode:username"),
        _button("2- استاک با فوروارد", "st:mode:forward"),
        _button("3- استاک تستی", "st:mode:test"),
        _button("4- استاک با یوزر آیدی", "st:mode:uid"),
        _button("5- برگشت", "st:back"),
    ])}


def stalk_back_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": [[_button("🔙 بازگشت", "st:back")]]}


def stalk_panel_keyboard(report_id: str) -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("1- نوع پیام‌ها", f"st:types:{report_id}"),
        _button("2- گروه‌ها", f"st:groups:{report_id}:1"),
        _button("3- پیام‌ها", f"st:messages:{report_id}:1:all"),
        _button("4- کانال‌ها", f"st:soon:{report_id}"),
        _button("5- استاک ری‌اکشن‌ها", f"st:soon:{report_id}"),
        _button("6- گروه‌های موردعلاقه", f"st:favorites:{report_id}:1"),
        _button("7- استاک دوستان", f"st:soon:{report_id}"),
        _button("8- گروه‌های مشترک", f"st:common:{report_id}:1"),
        _button("9- اشتراک‌گذاری", f"st:share:{report_id}"),
        _button("10- دانلود کامل", f"st:download:{report_id}"),
        _button("11- برگشت به منوی اصلی", "st:back"),
    ], 2)}


def stalk_pager_keyboard(report_id: str, action: str, page: int, pages: int,
                         extra: str = "") -> dict[str, Any]:
    suffix = f":{extra}" if extra else ""
    return {"inline_keyboard": [
        [_button("⏮", f"st:{action}:{report_id}:1{suffix}"),
         _button("◀", f"st:{action}:{report_id}:{max(1, page-1)}{suffix}"),
         _button(f"{page}/{pages}", f"st:noop:{report_id}"),
         _button("▶", f"st:{action}:{report_id}:{min(pages, page+1)}{suffix}"),
         _button("⏭", f"st:{action}:{report_id}:{pages}{suffix}")],
        [_button("🔙 برگشت به پنل استاک", f"st:panel:{report_id}"),
         _button("🏠 منوی اصلی", "st:back")],
    ]}


def stalk_types_keyboard(report_id: str, counts: dict[str, int]) -> dict[str, Any]:
    labels = (("text", "متن"), ("sticker", "استیکر"), ("voice", "ویس"),
              ("other", "سایر"), ("gif", "گیف"), ("photo", "عکس"),
              ("video", "ویدیو"), ("video_message", "ویدیو مسیج"), ("all", "همه پیام‌ها"))
    buttons = [_button(f"{label} ({counts.get(key, 0):,})", f"st:messages:{report_id}:1:{key}") for key, label in labels]
    buttons.extend([_button("🔙 برگشت به پنل استاک", f"st:panel:{report_id}"),
                    _button("🏠 منوی اصلی", "st:back")])
    return {"inline_keyboard": _rows(buttons, 2)}


def stalk_download_keyboard(report_id: str) -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("CSV", f"st:export:{report_id}:csv"),
        _button("JSON", f"st:export:{report_id}:json"),
        _button("HTML", f"st:export:{report_id}:html"),
        _button("TXT", f"st:export:{report_id}:txt"),
        _button("انصراف", f"st:panel:{report_id}"),
    ], 2)}


def flow_cancel_keyboard(target: str = "home") -> dict[str, Any]:
    return {"inline_keyboard": [[
        _button("🔙 بازگشت / انصراف", f"a:cancel:{target}"),
    ]]}


def user_reply_keyboard() -> dict[str, Any]:
    """Persistent keyboard shown in the chat input box for regular users."""
    return {
        "keyboard": [
            [{"text": FEATURE_DEFS["search"]["label"]}, {"text": FEATURE_DEFS["archive"]["label"]}],
            [{"text": FEATURE_DEFS["stalk"]["label"]}],
            [{"text": FEATURE_DEFS["reports"]["label"]}, {"text": FEATURE_DEFS["ai"]["label"]}],
            [{"text": FEATURE_DEFS["settings"]["label"]}, {"text": "💬 پشتیبانی"}],
            [{"text": "🏠 منوی اصلی"}],
        ],
        "resize_keyboard": True,
    }


def admin_reply_keyboard() -> dict[str, Any]:
    """Persistent keyboard for the admin panel."""
    return {
        "keyboard": [
            [{"text": "💬 مدیریت پیام‌ها"}, {"text": "🎞️ مدیریت گیف و استیکر"}],
            [{"text": "📢 اطلاع‌رسانی همگانی"}, {"text": "🚀 مدیریت قابلیت‌ها"}],
            [{"text": "👥 مدیریت کاربران"}, {"text": "🏠 پنل اصلی"}],
            [{"text": "🕵️‍♂️ گزارش استاک مجاز"}],
        ],
        "resize_keyboard": True,
    }


USER_REPLY_ACTIONS = {
    FEATURE_DEFS["search"]["label"]: "feat:search",
    FEATURE_DEFS["stalk"]["label"]: "feat:stalk",
    FEATURE_DEFS["archive"]["label"]: "feat:archive",
    FEATURE_DEFS["reports"]["label"]: "feat:reports",
    FEATURE_DEFS["ai"]["label"]: "feat:ai",
    FEATURE_DEFS["settings"]["label"]: "feat:settings",
    "💬 پشتیبانی": "u:support",
    "🏠 منوی اصلی": "u:features",
}

ADMIN_REPLY_ACTIONS = {
    "💬 مدیریت پیام‌ها": "a:messages",
    "🎞️ مدیریت گیف و استیکر": "a:media",
    "📢 اطلاع‌رسانی همگانی": "a:broadcast",
    "🚀 مدیریت قابلیت‌ها": "a:features",
    "👥 مدیریت کاربران": "a:users",
    "🏠 پنل اصلی": "a:home",
    "🕵️‍♂️ گزارش استاک مجاز": "st:menu:home",
}


# --------------------------------------------------------------------------- #
# Admin — home and messages
# --------------------------------------------------------------------------- #


def admin_home_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("🕵️‍♂️ گزارش استاک مجاز", "st:menu:home"),
        _button("💬 مدیریت پیام‌ها", "a:messages"),
        _button("🎞️ مدیریت گیف و استیکر", "a:media"),
        _button("📢 اطلاع‌رسانی همگانی", "a:broadcast"),
        _button("🚀 مدیریت قابلیت‌ها", "a:features"),
        _button("👥 مدیریت کاربران", "a:users"),
        _button("🏠 پنل اصلی", "a:home"),
    ], 2)}


def admin_messages_keyboard() -> dict[str, Any]:
    buttons = [_button(label, f"a:msg:{key}") for key, label in MESSAGE_LABELS.items()]
    buttons.append(_button("🔙 بازگشت", "a:home"))
    return {"inline_keyboard": _rows(buttons, 1)}


def message_edit_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": [[_button("❌ انصراف", "a:msg_cancel")]]}


def message_view_keyboard(key: str) -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("✏️ ویرایش متن", f"a:msg_edit:{key}"),
        _button("🔙 بازگشت", "a:messages"),
    ], 2)}


def message_preview_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("✅ تأیید و ذخیره", "a:msg_save"),
        _button("✏️ ویرایش مجدد", "a:msg_retry"),
        _button("❌ لغو تغییرات", "a:msg_cancel"),
    ])}


def message_saved_keyboard(key: str) -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("👁️ مشاهده پیام", f"a:msg_view:{key}"),
        _button("🔙 بازگشت به مدیریت پیام‌ها", "a:messages"),
        _button("🏠 پنل اصلی", "a:home"),
    ])}


# --------------------------------------------------------------------------- #
# Admin — media
# --------------------------------------------------------------------------- #


def admin_media_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("🎬 مدیریت گیف‌ها", "a:media:gif"),
        _button("🎭 مدیریت استیکرها", "a:media:sticker"),
        _button("🔙 بازگشت به پنل اصلی", "a:home"),
    ])}


def media_list_keyboard(kind: str) -> dict[str, Any]:
    labels = STICKER_DEFS if kind == "sticker" else GIF_DEFS
    buttons = [_button(label, f"a:medi:{kind}:{key}") for key, label in labels.items()]
    buttons.append(_button("🔙 بازگشت", "a:media"))
    return {"inline_keyboard": _rows(buttons, 1)}


def media_item_keyboard(kind: str, key: str, has_file: bool) -> dict[str, Any]:
    buttons = [_button("🔄 تغییر رسانه", f"a:med_rep:{kind}:{key}")]
    if has_file:
        buttons.append(_button("🗑️ حذف رسانه", f"a:med_del:{kind}:{key}"))
    buttons.append(_button("🔙 بازگشت", f"a:media:{kind}"))
    return {"inline_keyboard": _rows(buttons, 1)}


def media_delete_confirm_keyboard(kind: str, key: str) -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("🗑️ بله، حذف شود", f"a:med_del_yes:{kind}:{key}"),
        _button("❌ خیر، انصراف", f"a:medi:{kind}:{key}"),
    ], 2)}


def media_preview_keyboard(kind: str) -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("✅ تأیید و جایگزینی", f"a:med_save:{kind}"),
        _button("🔄 ارسال رسانه دیگر", f"a:med_retry:{kind}"),
        _button("❌ انصراف", "a:med_cancel"),
    ])}


# --------------------------------------------------------------------------- #
# Admin — features
# --------------------------------------------------------------------------- #


def admin_features_keyboard(features: list[dict[str, Any]]) -> dict[str, Any]:
    buttons = []
    for feature in features:
        key = feature["key"]
        label = FEATURE_DEFS[key]["label"]
        status = FEATURE_STATUS_LABELS.get(feature["status"], feature["status"])
        buttons.append(_button(f"{label} — {status}", f"a:feat:{key}"))
    buttons.append(_button("🔙 بازگشت", "a:home"))
    return {"inline_keyboard": _rows(buttons, 1)}


def feature_actions_keyboard(key: str) -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("🟢 فعال‌سازی قابلیت", f"a:feat_enable:{key}"),
        _button("🔴 غیرفعال‌سازی قابلیت", f"a:feat_disable:{key}"),
        _button("✏️ تغییر پیام این قابلیت", f"a:feat_msg:{key}"),
        _button("🔙 بازگشت", "a:features"),
    ], 2)}


def feature_confirm_keyboard(key: str, status: str) -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("✅ بله، اعمال شود", f"a:feat_do:{key}:{status}"),
        _button("❌ انصراف", f"a:feat:{key}"),
    ], 2)}


# --------------------------------------------------------------------------- #
# Admin — users
# --------------------------------------------------------------------------- #


def admin_users_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("📋 فهرست کاربران", "a:users:list:0"),
        _button("🔎 جست‌وجوی کاربر", "a:users:search"),
        _button("🚫 کاربران مسدودشده", "a:users:blocked:0"),
        _button("📊 آمار کاربران", "a:users:stats"),
        _button("🔙 بازگشت به پنل اصلی", "a:home"),
    ], 1)}


def users_list_keyboard(users: list[dict[str, Any]], page: int,
                        has_prev: bool, has_next: bool) -> dict[str, Any]:
    buttons = [
        _button(
            f"{user.get('first_name') or user.get('username') or 'کاربر'} — {user['user_id']}",
            f"a:user:{user['user_id']}",
        )
        for user in users
    ]
    rows = _rows(buttons, 1)
    navigation = []
    if has_prev:
        navigation.append(_button("⬅️ قبلی", f"a:users:list:{page - 1}"))
    if has_next:
        navigation.append(_button("بعدی ➡️", f"a:users:list:{page + 1}"))
    if navigation:
        rows.append(navigation)
    rows.append([_button("🔙 بازگشت", "a:users")])
    return {"inline_keyboard": rows}


def user_actions_keyboard(user_id: int, blocked: bool) -> dict[str, Any]:
    buttons = []
    if blocked:
        buttons.append(_button("♻️ رفع مسدودیت", f"a:user_unblock:{user_id}"))
    else:
        buttons.append(_button("🚫 مسدودسازی کاربر", f"a:user_block:{user_id}"))
    buttons.append(_button("📨 ارسال پیام به کاربر", f"a:user_msg:{user_id}"))
    buttons.append(_button("🔙 بازگشت به فهرست", "a:users:list:0"))
    return {"inline_keyboard": _rows(buttons, 2)}


def user_confirm_keyboard(user_id: int, action: str) -> dict[str, Any]:
    yes = f"a:user_block_do:{user_id}" if action == "block" else f"a:user_unblock_do:{user_id}"
    return {"inline_keyboard": _rows([
        _button("✅ بله", yes),
        _button("❌ انصراف", f"a:user:{user_id}"),
    ], 2)}


# --------------------------------------------------------------------------- #
# Admin — broadcast
# --------------------------------------------------------------------------- #


def broadcast_menu_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("📨 ارسال پیام جدید", "a:bcast_new"),
        _button("📅 پیام‌های زمان‌بندی‌شده", "a:bcast_scheduled"),
        _button("📊 تاریخچه ارسال‌ها", "a:bcast_history"),
        _button("🔙 بازگشت به پنل اصلی", "a:home"),
    ], 1)}


def broadcast_type_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("📝 پیام متنی", "a:bcast_type:text"),
        _button("🖼️ پیام تصویری", "a:bcast_type:photo"),
        _button("🎞️ پیام ویدئویی یا گیف", "a:bcast_type:video"),
        _button("🎭 پیام استیکری", "a:bcast_type:sticker"),
        _button("🔙 بازگشت", "a:broadcast"),
    ], 1)}


def broadcast_audience_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("👥 تمام کاربران", "a:bcast_audience:all"),
        _button("🆕 کاربران جدید (به‌زودی)", "a:bcast_soon"),
        _button("🟢 کاربران فعال (به‌زودی)", "a:bcast_soon"),
        _button("🔙 بازگشت", "a:bcast_new"),
    ], 1)}


def broadcast_confirm_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("🚀 شروع ارسال", "a:bcast_start"),
        _button("✏️ ویرایش پیام", "a:bcast_edit"),
        _button("❌ لغو ارسال", "a:bcast_cancel"),
    ], 2)}


def broadcast_progress_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": [[_button("⏸️ توقف ارسال", "a:bcast_stop")]]}


def broadcast_done_keyboard() -> dict[str, Any]:
    return {"inline_keyboard": _rows([
        _button("🔁 ارسال مجدد به ناموفق‌ها", "a:bcast_retry"),
        _button("📊 مشاهده گزارش", "a:bcast_report"),
        _button("🏠 پنل اصلی", "a:home"),
    ], 1)}
