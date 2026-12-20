"""Read and render consent-scoped Phase 02/03 stalk reports.

This module never opens Bale sessions or collects new data. It only reads the
private exports produced by the existing pipeline after an explicit target
entry has been added to the local consent registry.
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


class StalkReportService:
    def __init__(self, phase2_file: Path, phase3_dir: Path, consent_file: Path,
                 public_link_template: str = "https://ble.ir/{nick}/{rid}/{date}",
                 private_link_template: str = "https://ble.ir/c/{peer_id}/{rid}/{date}"):
        self.phase2_file = phase2_file.expanduser().resolve()
        self.phase3_dir = phase3_dir.expanduser().resolve()
        self.consent_file = consent_file.expanduser().resolve()
        self.public_link_template = public_link_template
        self.private_link_template = private_link_template

    def _consented(self, identifier: str) -> bool:
        if not self.consent_file.is_file():
            return False
        try:
            lines = self.consent_file.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, UnicodeError):
            return False
        entries: set[str] = set()
        for line in lines:
            raw = line.split("#", 1)[0].strip()
            if not raw:
                continue
            try:
                entries.add(normalize_identifier(raw))
            except ValueError:
                # A malformed row must not invalidate every other consent row.
                continue
        return identifier in entries

    def _phase2(self) -> list[dict[str, Any]]:
        if not self.phase2_file.is_file():
            raise StalkDataError("خروجی فاز ۲ پیدا نشد.")
        try:
            payload = json.loads(self.phase2_file.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise StalkDataError("خروجی فاز ۲ قابل خواندن نیست.") from exc
        return payload.get("results", []) if isinstance(payload, dict) else []

    def _phase3(self, identifier: str, username: str | None = None) -> dict[str, Any]:
        candidates: list[Path] = []
        for value in (username, identifier):
            if not value:
                continue
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", value.lstrip("@"))[:80]
            candidates.append(self.phase3_dir / f"{safe}.json")
        for path in candidates:
            if path.is_file():
                try:
                    payload = json.loads(path.read_text(encoding="utf-8-sig"))
                except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                    raise StalkDataError("خروجی فاز ۳ قابل خواندن نیست.") from exc
                if isinstance(payload, dict):
                    return payload
        # Resolve numeric ids or case-mismatched filenames by scanning targets.
        if self.phase3_dir.is_dir():
            for path in self.phase3_dir.glob("*.json"):
                try:
                    payload = json.loads(path.read_text(encoding="utf-8-sig"))
                except (OSError, UnicodeError, json.JSONDecodeError):
                    continue
                target = payload.get("target", {}) if isinstance(payload, dict) else {}
                target_username = str(target.get("username") or "").lstrip("@").casefold()
                if (str(target.get("uid") or "") == identifier
                        or (username and target_username == username.casefold())):
                    return payload
        raise StalkDataError("خروجی پیام‌های این شناسه در فاز ۳ پیدا نشد.")

    def load(self, raw_identifier: str) -> StalkReport:
        identifier = normalize_identifier(raw_identifier)
        if not self._consented(identifier):
            raise StalkDataError("برای این شناسه رضایت در فهرست محلی ثبت نشده است.")

        phase3 = self._phase3(identifier)
        target = phase3.get("target") or {}
        username = str(target.get("username") or "").lstrip("@")
        uid = str(target.get("uid") or (identifier if identifier.isdecimal() else ""))
        if not username and not identifier.isdecimal():
            username = identifier

        phase2_entry = None
        phase2_identifier = username or identifier
        for entry in self._phase2():
            if not isinstance(entry, dict):
                continue
            entry_name = str(entry.get("username") or "").lstrip("@").casefold()
            if entry_name == phase2_identifier.casefold() or (identifier.isdecimal() and str((entry.get("result") or {}).get("uid") or "") == identifier):
                phase2_entry = entry
                break
        if phase2_entry is None:
            raise StalkDataError("اطلاعات گروه‌های مشترک این شناسه در خروجی فاز ۲ پیدا نشد.")

        raw_groups = phase3.get("groups") if isinstance(phase3.get("groups"), list) else []
        collected_groups = [dict(group) for group in raw_groups if isinstance(group, dict)]
        messages: list[dict[str, Any]] = []
        group_index = {int(group.get("group_id") or 0): group for group in collected_groups}
        for group in collected_groups:
            group_id = int(group.get("group_id") or 0)
            for raw in group.get("messages", []) if isinstance(group.get("messages"), list) else []:
                if isinstance(raw, dict):
                    item = dict(raw)
                    item["group_id"] = group_id
                    item["group_title"] = str(group.get("title") or "")
                    item["group_username"] = str(group.get("username") or "")
                    if not item.get("link") and int(item.get("rid", 0) or 0) and int(item.get("date", 0) or 0):
                        try:
                            if group.get("username"):
                                item["link"] = self.public_link_template.format(
                                    nick=str(group["username"]).lstrip("@"),
                                    rid=int(item["rid"]), date=int(item["date"]),
                                )
                            else:
                                item["link"] = self.private_link_template.format(
                                    peer_id=group_id, rid=int(item["rid"]), date=int(item["date"]),
                                )
                        except (KeyError, ValueError):
                            pass
                    messages.append(item)

        result = phase2_entry.get("result") or {}
        common_groups = result.get("groups", []) if isinstance(result, dict) else []
        common_groups = [dict(group) for group in common_groups if isinstance(group, dict)]
        for group in common_groups:
            collected = group_index.get(int(group.get("group_id") or 0), {})
            group["collected"] = int(collected.get("collected", 0) or 0)
            group["status"] = collected.get("status", "unknown")
            group_messages = [item for item in messages if int(item.get("group_id", 0) or 0) == int(group.get("group_id", 0) or 0)]
            group["last_activity"] = max((int(item.get("date", 0) or 0) for item in group_messages), default=0)
        return StalkReport(
            identifier=identifier, username=username, uid=uid, groups=common_groups,
            messages=sorted(messages, key=lambda item: int(item.get("date", 0) or 0), reverse=True),
            common_groups=common_groups,
            generated_at=str(phase3.get("generated_at") or ""),
        )


def render_surface(report: StalkReport) -> str:
    identity = _safe_plain(f"{report.uid or report.identifier} (@{report.username})" if report.username else report.identifier)
    return (
        "🕵️‍♂️ ردپاهای سطحی فرد شناسایی شد ✅\n\n"
        f"👤 کاربر: {identity}\n\n"
        f"👥 کل گروه‌ها: {report.group_count:,} گروه\n"
        f"💬 کل پیام‌ها: {report.message_count:,} پیام\n\n"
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
        f"اکانت: {identity}\n\n"
        f"درصد تنوع پیام‌ها: {ratio}% متن - {100-ratio}% مدیا\n"
        f"تعداد گروه‌ها: {report.group_count:,} ({report.public_group_count} پابلیک - {report.private_group_count} خصوصی)\n"
        f"تعداد پیام‌ها: {report.message_count:,}\n"
        f"گروه‌های موردعلاقه: {_safe_plain(', '.join(str(g.get('title') or g.get('username') or g.get('group_id')) for g in report.favorites[:2])) or '—'}\n"
        f"بازهٔ فعالیت در دادهٔ جمع‌آوری‌شده: {activity}"
    )


def render_types(report: StalkReport) -> str:
    labels = {"text": "متن", "gif": "گیف", "sticker": "استیکر", "photo": "عکس", "voice": "ویس", "video": "ویدیو", "video_message": "ویدیو مسیج", "other": "سایر"}
    counts = report.type_counts
    lines = ["نوع پیام‌ها", f"اکانت: {_safe_plain(report.uid or report.identifier)} (@{_safe_plain(report.username)})", f"تعداد پیام‌ها: {report.message_count:,}", ""]
    for key, label in labels.items():
        count = counts.get(key, 0)
        pct = round(count * 100 / report.message_count) if report.message_count else 0
        lines.append(f"{label}: {count:,} ({pct}%)")
    lines.append("\nبرای دیدن پیام‌های یک نوع، روی دکمهٔ آن بزنید.")
    return "\n".join(lines)


def render_groups(report: StalkReport, page: int, page_size: int, *, common: bool = False) -> tuple[str, int]:
    items = report.common_groups if common else report.groups
    pages = max(1, (len(items) + page_size - 1) // page_size)
    page = min(max(1, page), pages)
    chunk = items[(page - 1) * page_size:page * page_size]
    title = "گروه‌های مشترک" if common else "لیست گروه‌ها"
    lines = [f"{title}:\n\nاکانت: {_safe_plain(report.uid or report.identifier)} (@{_safe_plain(report.username)})", f"تعداد گروه‌ها: {len(items)}", f"صفحه: {page} از {pages}", "------------------------------"]
    for index, group in enumerate(chunk, (page - 1) * page_size + 1):
        name = _safe_plain(group.get("title") or group.get("username") or group.get("group_id") or "گروه")
        nick = _safe_plain(group.get("username") or "")
        count = int(group.get("collected", group.get("message_count", 0)) or 0)
        status = "پابلیک" if nick else "خصوصی"
        member = group.get("is_member")
        member_status = "عضو" if member is True else ("غیرعضو" if member is False else "نامشخص")
        activity = int(group.get("last_activity", 0) or 0)
        last_seen = format_utc(activity) if activity else "نامشخص"
        lines.extend([f"{index} - {('@' + nick) if nick else name}", f"آخرین فعالیت ثبت‌شده: {last_seen}", f"وضعیت کاربر: {member_status}", f"وضعیت گروه: {status}", f"تعداد پیام‌ها: {count:,}", "------------------------------"])
    return "\n".join(lines), pages


def render_messages(report: StalkReport, page: int, page_size: int, kind: str = "all") -> tuple[str, int]:
    items = [item for item in report.messages if kind == "all" or normalize_kind(item.get("kind"), item.get("media"), item.get("raw_variant")) == kind]
    pages = max(1, (len(items) + page_size - 1) // page_size)
    page = min(max(1, page), pages)
    chunk = items[(page - 1) * page_size:page * page_size]
    lines = ["نتیجه استاک:", f"اکانت: {_safe_plain(report.uid or report.identifier)} (@{_safe_plain(report.username)})", f"تعداد پیام‌ها: {len(items):,}", f"صفحه: {page} از {pages}", "------------------------------"]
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
        link_line = f"[مشاهده پیام در بله]({link})" if link.startswith("https://ble.ir/") else "لینک پیام در خروجی منبع موجود نیست"
        lines.extend([f"{index} - {group_name}", f"{date}", body, link_line, "------------------------------"])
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
