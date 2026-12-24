"""Read and render Phase 02/03 stalk reports.

This module never opens Bale sessions or collects new data. It only reads the
private exports produced by the existing pipeline.
"""
from __future__ import annotations

import csv
import html
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class StalkDataError(RuntimeError):
    pass


_DIVIDER = "━━━━━━━━━━━━━━━"


def normalize_identifier(value: str) -> str:
    value = (value or "").strip()
    value = value.removeprefix("@").strip()
    if value.isdecimal():
        value = "".join(str(unicodedata.decimal(ch)) for ch in value)
        if not value:
            raise ValueError("شناسه عددی معتبر نیست.")
        return value
    if not re.fullmatch(r"[A-Za-z0-9_]{3,64}", value):
        raise ValueError("یوزرنیم یا شناسه بله معتبر نیست.")
    return value.casefold()


@dataclass
class StalkReport:
    identifier: str
    username: str
    uid: str
    groups: list[dict[str, Any]]
    messages: list[dict[str, Any]]
    common_groups: list[dict[str, Any]]
    generated_at: str

    @property
    def group_count(self) -> int:
        return len(self.groups)

    @property
    def message_count(self) -> int:
        return len(self.messages)

    @property
    def type_counts(self) -> Counter[str]:
        return Counter(normalize_kind(item.get("kind"), item.get("media"), item.get("raw_variant")) for item in self.messages)

    @property
    def public_group_count(self) -> int:
        return sum(bool(group.get("username")) for group in self.groups)

    @property
    def private_group_count(self) -> int:
        return self.group_count - self.public_group_count

    @property
    def favorites(self) -> list[dict[str, Any]]:
        return sorted(self.groups, key=lambda group: int(group.get("collected", 0) or 0), reverse=True)[:10]


def normalize_kind(value: Any, media: Any = None, raw_variant: Any = None) -> str:
    key = str(value or "unknown").strip().casefold()
    if key in {"unknown", "other", ""} and raw_variant:
        key = str(raw_variant).strip().casefold()
    if key == "media" and isinstance(media, dict):
        key = str(media.get("kind") or media.get("mime") or key).strip().casefold()
    aliases = {
        "text": "text", "message": "text", "textmessage": "text",
        "gif": "gif", "animation": "gif", "documentexgif": "gif",
        "sticker": "sticker", "documentexsticker": "sticker",
        "stickermessage": "sticker", "animatedstickermessage": "sticker",
        "photo": "photo", "image": "photo", "documentexphoto": "photo",
        "voice": "voice", "audio": "voice", "documentexvoice": "voice",
        "video": "video", "documentexvideo": "video",
        "videomessage": "video_message", "video_message": "video_message",
    }
    if key.startswith("image/"):
        return "photo"
    if key.startswith("video/"):
        return "video"
    if key.startswith("audio/"):
        return "voice"
    return aliases.get(key, "other")


def _safe_plain(value: Any, limit: int = 240) -> str:
    text = str(value or "").replace("\r", " ").replace("\n", " ")
    for char in "*`[]()":
        text = text.replace(char, "")
    text = text.replace("_", "\\_")
    return text[:limit]


def format_utc(value: Any) -> str:
    """Format a Phase 03 timestamp (milliseconds) as readable UTC."""
    try:
        timestamp = int(value or 0)
    except (TypeError, ValueError):
        return "زمان نامشخص"
    if timestamp <= 0:
        return "زمان نامشخص"
    if timestamp > 10_000_000_000:
        timestamp //= 1000
    try:
        return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (OverflowError, OSError, ValueError):
        return "زمان نامشخص"


def _csv_safe(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def build_report(
    identifier: str,
    username: str,
    uid: str,
    groups: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    *,
    generated_at: str = "",
    public_link_template: str = "https://ble.ir/{nick}/{rid}/{date}",
    private_link_template: str = "",
) -> StalkReport:
    """Build the render model from live collection output.

    ``private_link_template`` is accepted for callers of older versions and is
    deliberately unused: private groups are never linkable.
    """
    common_groups = [dict(group) for group in groups if isinstance(group, dict)]
    prepared: list[dict[str, Any]] = []
    group_index = {int(group.get("group_id") or 0): group for group in common_groups}
    for raw in messages:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        group = group_index.get(int(item.get("group_id") or 0), {})
        item["group_title"] = str(group.get("title") or item.get("group_title") or "")
        item["group_username"] = str(group.get("username") or item.get("group_username") or "")
        # Only public channels/groups (the ones with a username) have a usable
        # public message URL. Private groups stay unlinked so the bot never
        # emits a link that ends in "message does not exist".
        nick = item["group_username"].strip().lstrip("@")
        group_id = int(item.get("group_id", 0) or 0)
        rid = int(item.get("rid", 0) or 0)
        date = int(item.get("date", 0) or 0)
        item["link"] = ""
        if nick and rid and date:
            try:
                item["link"] = public_link_template.format(
                    nick=nick, username=nick, rid=rid,
                    date=date, group_id=group_id, peer_id=group_id,
                )
            except (KeyError, ValueError):
                item["link"] = ""
        prepared.append(item)
    for group in common_groups:
        group_id = int(group.get("group_id", 0) or 0)
        group_messages = [
            item for item in prepared
            if int(item.get("group_id", 0) or 0) == group_id
        ]
        group["collected"] = int(group.get("collected", len(group_messages)) or 0)
        group["status"] = str(group.get("status") or "unknown")
        group["last_activity"] = max(
            (int(item.get("date", 0) or 0) for item in group_messages), default=0,
        )
    return StalkReport(
        identifier=identifier,
        username=username,
        uid=uid,
        groups=common_groups,
        messages=sorted(
            prepared,
            key=lambda item: (
                0 if item.get("link") else 1,
                -int(item.get("date", 0) or 0),
            ),
        ),
        common_groups=common_groups,
        generated_at=generated_at,
    )


def render_surface(report: StalkReport) -> str:
    identity = _safe_plain(f"{report.uid or report.identifier} (@{report.username})" if report.username else report.identifier)
    return (
        "🕵️‍♂️ *ردپاهای سطحی فرد شناسایی شد* ✅\n"
        f"{_DIVIDER}\n"
        f"👤 کاربر: {identity}\n"
        f"👥 کل گروه‌ها: {report.group_count:,} گروه\n"
        f"💬 کل پیام‌ها: {report.message_count:,} پیام\n"
        f"{_DIVIDER}\n\n"
        "برای مشاهده جزئیات گزارش روی دکمهٔ «مشاهده استاک عمیق» بزنید."
    )


def render_deep(report: StalkReport) -> str:
    identity = _safe_plain(f"{report.uid or report.identifier} (@{report.username})" if report.username else report.identifier)
    text = report.type_counts.get("text", 0)
    ratio = round(text * 100 / report.message_count) if report.message_count else 0
    timestamps = [int(item.get("date", 0) or 0) for item in report.messages if int(item.get("date", 0) or 0) > 0]
    activity = "—"
    if timestamps:
        first = format_utc(min(timestamps))
        last = format_utc(max(timestamps))
        activity = f"{first} تا {last}"
    return (
        "🕵️‍♂️ *استاک عمیق*\n"
        f"{_DIVIDER}\n"
        f"👤 اکانت: {identity}\n\n"
        f"📦 درصد تنوع پیام‌ها: {ratio}% متن - {100-ratio}% مدیا\n"
        f"👥 تعداد گروه‌ها: {report.group_count:,} ({report.public_group_count} پابلیک - {report.private_group_count} خصوصی)\n"
        f"💬 تعداد پیام‌ها: {report.message_count:,}\n"
        f"⭐ گروه‌های موردعلاقه: {_safe_plain(', '.join(str(g.get('title') or g.get('username') or g.get('group_id')) for g in report.favorites[:2])) or '—'}\n"
        f"🕒 بازهٔ فعالیت در دادهٔ جمع‌آوری‌شده: {activity}"
    )


def render_types(report: StalkReport) -> str:
    labels = {"text": "متن", "gif": "گیف", "sticker": "استیکر", "photo": "عکس", "voice": "ویس", "video": "ویدیو", "video_message": "ویدیو مسیج", "other": "سایر"}
    counts = report.type_counts
    lines = [
        "🧩 *نوع پیام‌ها*",
        _DIVIDER,
        f"👤 اکانت: {_safe_plain(report.uid or report.identifier)} (@{_safe_plain(report.username)})",
        f"💬 تعداد پیام‌ها: {report.message_count:,}",
        "",
    ]
    for key, label in labels.items():
        count = counts.get(key, 0)
        pct = round(count * 100 / report.message_count) if report.message_count else 0
        lines.append(f"{label}: {count:,} ({pct}%)")
    lines.append("\nبرای دیدن پیام‌های هر نوع، روی دکمهٔ آن بزنید.")
    return "\n".join(lines)


def render_groups(report: StalkReport, page: int, page_size: int, *, common: bool = False) -> tuple[str, int]:
    items = report.common_groups if common else report.groups
    pages = max(1, (len(items) + page_size - 1) // page_size)
    page = min(max(1, page), pages)
    chunk = items[(page - 1) * page_size:page * page_size]
    title = "گروه‌های مشترک" if common else "لیست گروه‌ها"
    lines = [
        f"📂 *{title}*",
        _DIVIDER,
        f"👤 اکانت: {_safe_plain(report.uid or report.identifier)} (@{_safe_plain(report.username)})",
        f"👥 تعداد گروه‌ها: {len(items)}",
        f"📄 صفحه: {page} از {pages}",
        _DIVIDER,
    ]
    for index, group in enumerate(chunk, (page - 1) * page_size + 1):
        name = _safe_plain(group.get("title") or group.get("username") or group.get("group_id") or "گروه")
        nick = _safe_plain(group.get("username") or "")
        count = int(group.get("collected", group.get("message_count", 0)) or 0)
        status = "پابلیک" if nick else "خصوصی"
        member = group.get("is_member")
        member_status = "عضو" if member is True else ("غیرعضو" if member is False else "نامشخص")
        activity = int(group.get("last_activity", 0) or 0)
        last_seen = format_utc(activity) if activity else "نامشخص"
        lines.extend([
            f"{index}. {('@' + nick) if nick else name}",
            f"🕒 آخرین فعالیت ثبت‌شده: {last_seen}",
            f"👤 وضعیت کاربر: {member_status}",
            f"🔐 وضعیت گروه: {status}",
            f"💬 تعداد پیام‌ها: {count:,}",
            "────────────────",
        ])
    return "\n".join(lines), pages


def render_messages(report: StalkReport, page: int, page_size: int, kind: str = "all") -> tuple[str, int]:
    items = [item for item in report.messages if kind == "all" or normalize_kind(item.get("kind"), item.get("media"), item.get("raw_variant")) == kind]
    pages = max(1, (len(items) + page_size - 1) // page_size)
    page = min(max(1, page), pages)
    chunk = items[(page - 1) * page_size:page * page_size]
    lines = [
        "💬 *نتیجه استاک*",
        _DIVIDER,
        f"👤 اکانت: {_safe_plain(report.uid or report.identifier)} (@{_safe_plain(report.username)})",
        f"💬 تعداد پیام‌ها: {len(items):,}",
        f"📄 صفحه: {page} از {pages}",
        _DIVIDER,
    ]
    for index, item in enumerate(chunk, (page - 1) * page_size + 1):
        group_name = _safe_plain(item.get("group_title") or item.get("group_username") or "گروه")
        date = format_utc(item.get("date")) if item.get("date") else "زمان نامشخص"
        kind = normalize_kind(item.get("kind"), item.get("media"), item.get("raw_variant"))
        body = _safe_plain(item.get("text") or "")
        if not body:
            media = item.get("media") if isinstance(item.get("media"), dict) else {}
            filename = _safe_plain(media.get("name") or "")
            size = int(media.get("size", 0) or 0)
            size_label = f" ({size / (1024 * 1024):.1f} MB)" if size > 0 else ""
            if filename:
                body = f"[فایل/رسانه] {filename}{size_label}"
            elif kind == "sticker":
                body = "[استیکر]"
            else:
                body = f"[فایل/رسانه: {kind}]"
        link = str(item.get("link") or item.get("url") or "")
        if link.startswith("https://ble.ir/"):
            body_line = f"📝 [{body}]({link})"
        else:
            body_line = f"📝 {body}"
        link_line = f"🔗 [مشاهده پیام در بله]({link})" if link.startswith("https://ble.ir/") else "🔗 لینک پیام در خروجی منبع موجود نیست"
        lines.extend([
            f"{index}. {group_name}",
            f"🕒 {date}",
            body_line,
            link_line,
            "────────────────",
        ])
    return "\n".join(lines), pages


def export_report(report: StalkReport, fmt: str, path: Path) -> Path:
    records = report.messages
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "json":
        safe_groups = [{key: group.get(key) for key in ("group_id", "title", "username", "is_member", "members_count", "group_type", "collected", "status") if key in group} for group in report.groups]
        safe_messages = [{key: item.get(key) for key in ("rid", "date", "kind", "text", "group_id", "group_title", "group_username", "link") if key in item} for item in records]
        payload = {"target": {"uid": report.uid, "username": report.username}, "groups": safe_groups, "messages": safe_messages}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    elif fmt == "csv":
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=[
                "rid", "date", "kind", "text", "group_id", "group_title",
                "group_username", "link",
            ])
            writer.writeheader()
            writer.writerows({key: _csv_safe(item.get(key, "")) for key in writer.fieldnames} for item in records)
    elif fmt == "html":
        rows = "".join(
            f"<tr><td>{html.escape(str(item.get('date') or ''))}</td>"
            f"<td>{html.escape(str(item.get('kind') or ''))}</td>"
            f"<td>{html.escape(str(item.get('group_title') or ''))}</td>"
            f"<td>{html.escape(str(item.get('text') or ''))}</td>"
            f"<td>{html.escape(str(item.get('link') or ''))}</td></tr>"
            for item in records
        )
        path.write_text("<!doctype html><meta charset='utf-8'><title>Stalk report</title><table><thead><tr><th>Date</th><th>Type</th><th>Group</th><th>Message</th><th>Link</th></tr></thead><tbody>" + rows + "</tbody></table>", encoding="utf-8")
    else:
        path.write_text("\n\n".join(
            f"[{item.get('date', '')}] {item.get('group_title', '')} | {item.get('kind', '')}\n"
            f"{item.get('text') or '[media]'}\n{item.get('link') or ''}"
            for item in records
        ), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path
