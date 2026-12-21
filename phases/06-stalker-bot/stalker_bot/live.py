"""Live Phase 02 + Phase 03 collection for the Stalker bot.

This module owns its Bale RPC implementation; it does not read exports or
import code from the other phases. User-session tokens come from the bot's own
``SEARCH_TOKEN`` / ``sessions/`` configuration.
"""
from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .config import Settings
from .search import load_search_tokens
from .stalk import StalkDataError, StalkReport, build_report, normalize_identifier

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,64}$")
USERS_SERVICE = "bale.users.v1.Users"
GROUPS_SERVICE = "bale.groups.v1.Groups"
SEARCH_SERVICE = "bale.search.v1.Search"
MESSAGING_SERVICE = "bale.messaging.v2.Messaging"

PEER_CHANNEL = 2
PEER_USER = 1
HISTORY_LOAD_MODE = 2
MATCH_EXACT_NICK = "exact_nick"
MATCH_NUMERIC_UNIQUE_PROFILE = "numeric_unique_profile"

_TEXT_VARIANTS = ("textMessage", "longTextMessage")
_TEXT_FIELDS = ("text", "caption", "question", "title", "description")
_MEDIA_EXT_KINDS = (
    ("documentExPhoto", "photo"),
    ("documentExVideo", "video"),
    ("documentExVoice", "voice"),
    ("documentExAudio", "audio"),
    ("documentExGif", "gif"),
)


class LiveStalkError(RuntimeError):
    def __init__(self, message: str, code: str = "live_failed"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ResolvedProfile:
    uid: int
    access_hash: int
    method: str
    username: str


# --------------------------------------------------------------------------- #
# Proto helpers
# --------------------------------------------------------------------------- #


def _wrapped(value: Any) -> str:
    if value is None:
        return ""
    return str(getattr(value, "value", value) or "")


def _has(message: Any, name: str) -> bool:
    if message is None:
        return False
    try:
        return bool(message.HasField(name))
    except (ValueError, AttributeError):
        return False


def _wrapped_int(message: Any, name: str) -> int | None:
    if not _has(message, name):
        return None
    try:
        return int(getattr(getattr(message, name), "value", 0) or 0) or None
    except (AttributeError, TypeError, ValueError):
        return None


def _populated_variant(message: Any) -> str | None:
    try:
        fields = message.DESCRIPTOR.fields
    except AttributeError:
        return None
    found = None
    for field in fields:
        if getattr(field, "type", None) != 11:  # TYPE_MESSAGE
            continue
        if _has(message, field.name):
            if found is not None:
                return None
            found = field.name
    return found


def _variant_text(variant_message: Any) -> str | None:
    for field_name in _TEXT_FIELDS:
        value = getattr(variant_message, field_name, None)
        if value is None:
            continue
        text = str(value or "").strip()
        if text:
            return text
    return None


def _media_kind_from_ext(media: Any) -> str | None:
    if not _has(media, "ext"):
        return None
    for field_name, kind in _MEDIA_EXT_KINDS:
        if _has(media.ext, field_name):
            return kind
    return None


def _media_info(media: Any) -> dict[str, Any]:
    mime = str(getattr(media, "mimeType", "") or "").lower()
    kind = _media_kind_from_ext(media)
    if kind is None:
        if mime.startswith("image/"):
            kind = "photo"
        elif mime.startswith("video/"):
            kind = "video"
        elif mime.startswith("audio/"):
            kind = "audio"
        else:
            kind = "document"
    caption = None
    if _has(media, "caption"):
        caption = str(getattr(media.caption, "text", "") or "") or None
    return {
        "kind": kind,
        "mime": mime,
        "name": str(getattr(media, "name", "") or ""),
        "caption": caption,
    }


def describe_content(content: Any) -> tuple[str, str | None, dict[str, Any] | None]:
    if content is None:
        return "other", None, None
    for name in _TEXT_VARIANTS:
        if _has(content, name):
            text = str(getattr(getattr(content, name), "text", "") or "") or None
            return "text", text, None
    if _has(content, "documentMessage"):
        info = _media_info(content.documentMessage)
        return "media", info.get("caption") or info.get("name") or None, info
    if _has(content, "stickerMessage") or _has(content, "animatedStickerMessage"):
        return "sticker", None, None
    if _has(content, "liveMessage"):
        return "media", None, {"kind": "video"}
    variant = _populated_variant(content)
    if variant:
        kind = "other"
        text = _variant_text(getattr(content, variant))
        return kind, text, None
    return "other", None, None


# --------------------------------------------------------------------------- #
# Phase 02: profile + mutual groups
# --------------------------------------------------------------------------- #


def is_numeric_identifier(value: str) -> bool:
    return bool(value) and value.isascii() and value.isdigit()


def normalize_username(value: str) -> str:
    username = (value or "").strip()
    if username.startswith("@"):
        username = username[1:]
    if username and all(char.isdecimal() for char in username):
        username = "".join(str(unicodedata.decimal(char)) for char in username)
    if not USERNAME_RE.fullmatch(username):
        raise LiveStalkError("شناسهٔ بله معتبر نیست.", "invalid_identifier")
    return username


def _peer_hashes(response: Any) -> dict[int, int]:
    return {
        int(getattr(peer, "uid", 0) or 0): int(getattr(peer, "accessHash", 0) or 0)
        for peer in (getattr(response, "userPeers", ()) or ())
        if int(getattr(peer, "uid", 0) or 0)
    }


def _numeric_candidates(response: Any) -> dict[int, int]:
    peers = _peer_hashes(response)
    candidates: dict[int, int] = {}
    for user in getattr(response, "users", ()) or ():
        uid = int(getattr(user, "id", 0) or 0)
        if uid:
            candidates[uid] = int(getattr(user, "accessHash", 0) or 0) or peers.get(uid, 0)
    for uid, access_hash in peers.items():
        candidates[uid] = access_hash or candidates.get(uid, 0)
    return candidates


def resolve_profile(response: Any, username: str) -> ResolvedProfile:
    wanted = username.casefold()
    peers = _peer_hashes(response)
    matches: list[tuple[int, int, str]] = []
    for user in getattr(response, "users", ()) or ():
        nick = _wrapped(getattr(user, "nick", None)).lstrip("@")
        uid = int(getattr(user, "id", 0) or 0)
        if uid and nick.casefold() == wanted:
            matches.append((uid, int(getattr(user, "accessHash", 0) or peers.get(uid, 0)), nick))
    unique = list(dict.fromkeys(matches))
    if unique:
        if len(unique) != 1:
            raise LiveStalkError("چند حساب با این شناسه پیدا شد.", "ambiguous_user")
        uid, access_hash, nick = unique[0]
        if not access_hash:
            raise LiveStalkError("بله اطلاعات دسترسی این حساب را برنگرداند.", "missing_access_hash")
        return ResolvedProfile(uid, access_hash, MATCH_EXACT_NICK, nick)

    if is_numeric_identifier(username):
        candidates = _numeric_candidates(response)
        if not candidates:
            raise LiveStalkError("بله برای این شناسه حسابی برنگرداند.", "empty_user_lookup")
        if len(candidates) > 1:
            raise LiveStalkError("چند حساب با این شناسه پیدا شد.", "ambiguous_user")
        uid, access_hash = next(iter(candidates.items()))
        if not access_hash:
            raise LiveStalkError("بله اطلاعات دسترسی این حساب را برنگرداند.", "missing_access_hash")
        nick = ""
        for user in getattr(response, "users", ()) or ():
            if int(getattr(user, "id", 0) or 0) == uid:
                nick = _wrapped(getattr(user, "nick", None)).lstrip("@")
                break
        return ResolvedProfile(uid, access_hash, MATCH_NUMERIC_UNIQUE_PROFILE, nick)

    raise LiveStalkError("حسابی با این یوزرنیم پیدا نشد.", "user_not_found")


def groups_from_response(mutual_response: Any, details_response: Any) -> list[dict[str, Any]]:
    details = {
        int(getattr(group, "id", 0) or 0): group
        for group in (getattr(details_response, "groups", ()) or ())
        if int(getattr(group, "id", 0) or 0)
    }
    groups: list[dict[str, Any]] = []
    seen: set[int] = set()
    for peer in getattr(mutual_response, "groups", ()) or ():
        group_id = int(getattr(peer, "groupId", 0) or 0)
        if not group_id or group_id in seen:
            continue
        seen.add(group_id)
        group = details.get(group_id)
        nick = _wrapped(getattr(group, "nick", None)).lstrip("@") if group else ""
        groups.append({
            "group_id": group_id,
            "title": str(getattr(group, "title", "") or "") if group else "",
            "username": nick or None,
            "is_member": _optional_wrapper(getattr(group, "isMember", None)) if group else None,
            "members_count": _optional_wrapper(getattr(group, "membersCount", None)) if group else None,
            "access_hash": int(getattr(peer, "accessHash", 0) or 0) or None,
        })
    return groups


def _optional_wrapper(value: Any) -> Any:
    if value is None:
        return None
    return getattr(value, "value", value)


async def _load_users(client: Any, response: Any, timeout: float) -> Any:
    from bale import bale_pb2 as pb

    peers = [
        (int(getattr(peer, "uid", 0) or 0), int(getattr(peer, "accessHash", 0) or 0))
        for peer in (getattr(response, "userPeers", ()) or ())
    ]
    peers = [(uid, access_hash) for uid, access_hash in peers if uid]
    if not peers:
        return None
    request = pb.LoadUsersRequest()
    for uid, access_hash in peers:
        item = request.peers.add()
        item.uid = uid
        item.accessHash = access_hash
    return await client.call(USERS_SERVICE, "LoadUsers", request, timeout=timeout)


def _merge_users(found: Any, loaded: Any) -> Any:
    return type("ResolvedProfiles", (), {
        "users": list(getattr(found, "users", ()) or ()) + list(getattr(loaded, "users", ()) or ()),
        "userPeers": list(getattr(found, "userPeers", ()) or ()),
    })()


async def find_common_groups(
    client: Any, username: str, timeout: float,
) -> tuple[ResolvedProfile, list[dict[str, Any]]]:
    from bale import bale_pb2 as pb

    username = normalize_username(username)
    search = pb.SearchContactsRequest()
    search.request = username
    found = await client.call(USERS_SERVICE, "SearchContacts", search, timeout=timeout)
    if found is None:
        raise LiveStalkError("بله پاسخی برای این شناسه نداد.", "empty_user_lookup")

    resolution = None
    failure: LiveStalkError | None = None
    try:
        resolution = resolve_profile(found, username)
    except LiveStalkError as exc:
        failure = exc

    if resolution is None and failure is not None and failure.code in {"user_not_found", "missing_access_hash"}:
        loaded = await _load_users(client, found, timeout)
        if loaded is not None:
            try:
                resolution = resolve_profile(_merge_users(found, loaded), username)
            except LiveStalkError as exc:
                failure = exc
    if resolution is None:
        raise failure or LiveStalkError("حساب پیدا نشد.", "user_not_found")

    mutual_request = pb.GetMutualGroupsRequest()
    mutual_request.peer.uid = resolution.uid
    mutual_request.peer.accessHash = resolution.access_hash
    mutual = await client.call(GROUPS_SERVICE, "GetMutualGroups", mutual_request, timeout=timeout)
    if mutual is None:
        raise LiveStalkError("بله اطلاعات گروه‌های مشترک را برنگرداند.", "empty_mutual_groups")

    load_request = pb.LoadGroupsRequest()
    for peer in getattr(mutual, "groups", ()) or ():
        item = load_request.peers.add()
        item.groupId = int(getattr(peer, "groupId", 0) or 0)
        item.accessHash = int(getattr(peer, "accessHash", 0) or 0)
    details = None
    if len(load_request.peers):
        details = await client.call(GROUPS_SERVICE, "LoadGroups", load_request, timeout=timeout)
    return resolution, groups_from_response(mutual, details)


async def ensure_group_access(client: Any, group_id: int, access_hash: int, timeout: float) -> int:
    if int(access_hash or 0) > 1:
        return int(access_hash)
    from bale import bale_pb2 as pb

    request = pb.GetFullGroupRequest()
    request.peer.groupId = int(group_id)
    request.peer.accessHash = int(access_hash or 0) or 1
    response = await client.call(GROUPS_SERVICE, "GetFullGroup", request, timeout=timeout)
    if response is None or not _has(response, "fullGroup"):
        raise LiveStalkError("اطلاعات این گروه در دسترس نیست.", "group_unavailable")
    return int(getattr(response.fullGroup, "accessHash", 0) or 0) or int(access_hash or 0) or 1


# --------------------------------------------------------------------------- #
# Phase 03: messages from one sender in one group
# --------------------------------------------------------------------------- #


def _build_query(group_id: int, group_access_hash: int, sender_uid: int) -> Any:
    from bale import bale_pb2 as pb

    query = pb.AndQuery()
    sender = query.searchOrCondition.orQuery.add()
    sender.searchSender.userId = int(sender_uid)
    conversation = query.searchOrCondition.orQuery.add()
    peer = conversation.searchPeerCondition.peer
    peer.type = PEER_CHANNEL
    peer.id = int(group_id)
    peer.accessHash = int(group_access_hash or 0) or 1
    return query


def _message_link(
    group_id: int, username: str | None, rid: int, date: int,
    link_template: str, private_link_template: str,
) -> str:
    nick = str(username or "").strip().lstrip("@")
    template = link_template if nick else private_link_template
    return template.format(
        nick=nick, username=nick, rid=rid, date=date,
        group_id=group_id, peer_id=group_id,
    )


def _message_record(
    *, group_id: int, group_username: str, sender_id: int,
    rid: int, date: int, content: Any, source: str,
    reply_to_rid: int | None, edited_at: int | None,
    settings: Settings,
) -> dict[str, Any]:
    kind, text, media = describe_content(content)
    return {
        "rid": int(rid or 0),
        "date": int(date or 0),
        "sender_id": int(sender_id or 0),
        "kind": kind,
        "text": text,
        "media": media,
        "link": _message_link(
            group_id, group_username, int(rid or 0), int(date or 0),
            settings.search_link_template, settings.search_private_link_template,
        ),
        "reply_to_rid": reply_to_rid,
        "edited_at": edited_at,
        "source": source,
        "group_id": int(group_id),
    }


async def _search_group(
    client: Any, *, profile: ResolvedProfile, group: dict[str, Any],
    access_hash: int, settings: Settings,
) -> list[dict[str, Any]]:
    from bale import bale_pb2 as pb

    group_id = int(group.get("group_id", 0) or 0)
    username = str(group.get("username") or "")
    query = _build_query(group_id, access_hash, profile.uid)
    cursor: bytes | None = None
    messages: list[dict[str, Any]] = []
    pages = 0
    while pages < settings.stalk_max_pages:
        if settings.stalk_max_messages and len(messages) >= settings.stalk_max_messages:
            break
        if cursor:
            request = pb.SearchMessageMoreRequest()
            request.loadMoreState.value = cursor
            request.query.CopyFrom(query)
            method = "SearchMessageMore"
        else:
            request = pb.SearchMessagesRequest()
            request.query.CopyFrom(query)
            method = "SearchMessages"
        try:
            response = await client.call(
                SEARCH_SERVICE, method, request, timeout=settings.stalk_timeout,
            )
        except Exception:
            if messages:
                break
            raise
        if response is None:
            break
        for hit in getattr(response, "searchResults", ()) or ():
            if not _has(hit, "result"):
                continue
            result = hit.result
            peer = getattr(result, "peer", None)
            if (peer is None
                    or int(getattr(peer, "type", 0) or 0) != PEER_CHANNEL
                    or int(getattr(peer, "id", 0) or 0) != group_id):
                continue
            sender_id = int(getattr(result, "senderId", 0) or 0)
            if sender_id != profile.uid:
                continue
            rid = int(getattr(result, "rid", 0) or 0)
            if not rid:
                continue
            messages.append(_message_record(
                group_id=group_id, group_username=username, sender_id=sender_id,
                rid=rid, date=int(getattr(result, "date", 0) or 0),
                content=result.content if _has(result, "content") else None,
                source="search", reply_to_rid=None, edited_at=None, settings=settings,
            ))
        pages += 1
        cursor = None
        if _has(response, "loadMoreState"):
            raw_state = bytes(getattr(response.loadMoreState, "value", b"") or b"")
            cursor = raw_state or None
        if not cursor:
            break
    return messages


async def _history_group(
    client: Any, *, profile: ResolvedProfile, group: dict[str, Any],
    access_hash: int, settings: Settings,
) -> list[dict[str, Any]]:
    from bale import bale_pb2 as pb

    group_id = int(group.get("group_id", 0) or 0)
    username = str(group.get("username") or "")
    messages: list[dict[str, Any]] = []
    before_date = -1
    pages = 0
    while pages < settings.stalk_max_pages:
        if settings.stalk_max_messages and len(messages) >= settings.stalk_max_messages:
            break
        request = pb.LoadHistoryRequest()
        request.peer.type = PEER_CHANNEL
        request.peer.id = group_id
        request.peer.accessHash = int(access_hash or 0) or 1
        request.date = int(before_date)
        request.loadMode = HISTORY_LOAD_MODE
        request.limit = 40
        try:
            response = await client.call(
                MESSAGING_SERVICE, "LoadHistory", request, timeout=settings.stalk_timeout,
            )
        except Exception:
            if messages:
                break
            raise
        entries = list(getattr(response, "history", ()) or ()) if response is not None else []
        if not entries:
            break
        for entry in entries:
            sender_id = int(getattr(entry, "senderUid", 0) or 0)
            rid = int(getattr(entry, "rid", 0) or 0)
            if sender_id != profile.uid or not rid:
                continue
            reply_to = None
            if _has(entry, "quotedMessage"):
                reply_to = _wrapped_int(entry.quotedMessage, "messageId")
            messages.append(_message_record(
                group_id=group_id, group_username=username, sender_id=sender_id,
                rid=rid, date=int(getattr(entry, "date", 0) or 0),
                content=entry.message if _has(entry, "message") else None,
                source="history", reply_to_rid=reply_to,
                edited_at=_wrapped_int(entry, "editedAt"), settings=settings,
            ))
        dates = [int(getattr(entry, "date", 0) or 0) for entry in entries]
        valid = [value for value in dates if value > 0]
        oldest = min(valid) if valid else None
        pages += 1
        if not oldest or oldest == before_date:
            break
        before_date = oldest
    return messages


# --------------------------------------------------------------------------- #
# Public service
# --------------------------------------------------------------------------- #


class LiveStalkService:
    def __init__(self, settings: Settings, logger: logging.Logger | None = None):
        self.settings = settings
        self.logger = logger or logging.getLogger(__name__)

    def collect(self, raw_identifier: str) -> StalkReport:
        identifier = normalize_identifier(raw_identifier)
        tokens = load_search_tokens(self.settings)
        if not tokens:
            raise StalkDataError(
                "هیچ سشن کاربری متصل نیست. توکن سشن بله را در "
                "sessions/tokens.txt قرار بده یا SEARCH_TOKEN را در .env تنظیم کن."
            )
        errors: list[str] = []
        for token in tokens:
            try:
                return asyncio.run(self._collect_with_token(identifier, token.token))
            except (LiveStalkError, StalkDataError) as exc:
                errors.append(str(exc))
                self.logger.warning(
                    "Live stalk failed; session=%s code=%s",
                    token.label, getattr(exc, "code", "stalk_data"),
                )
            except Exception as exc:  # noqa: BLE001 - one session must not block the next
                errors.append("سشن بله در دسترس نیست یا اجرای درخواست ناموفق بود.")
                self.logger.warning(
                    "Live stalk failed; session=%s type=%s",
                    token.label, type(exc).__name__,
                )
        raise StalkDataError(errors[-1] if errors else "اجرای استاک ناموفق بود.")

    async def _collect_with_token(self, identifier: str, token: str) -> StalkReport:
        from bale import BaleClient

        client = BaleClient(token)
        await client.connect()
        try:
            profile, groups = await find_common_groups(
                client, identifier, self.settings.stalk_timeout,
            )
            messages: list[dict[str, Any]] = []
            successful = 0
            for group in groups:
                group_id = int(group.get("group_id", 0) or 0)
                try:
                    access_hash = await ensure_group_access(
                        client, group_id, int(group.get("access_hash", 0) or 0),
                        self.settings.stalk_timeout,
                    )
                    collected = await _search_group(
                        client, profile=profile, group=group,
                        access_hash=access_hash, settings=self.settings,
                    )
                    if not collected:
                        collected = await _history_group(
                            client, profile=profile, group=group,
                            access_hash=access_hash, settings=self.settings,
                        )
                    # Deduplicate pages/fallback overlap by rid.
                    unique: dict[int, dict[str, Any]] = {}
                    for item in collected:
                        unique.setdefault(int(item.get("rid", 0) or 0), item)
                    collected = list(unique.values())
                    messages.extend(collected)
                    group["collected"] = len(collected)
                    group["status"] = "success"
                    successful += 1
                except Exception as exc:  # noqa: BLE001 - keep other groups
                    group["collected"] = 0
                    group["status"] = "failed"
                    group["reason_code"] = getattr(exc, "code", type(exc).__name__)
                    self.logger.warning(
                        "Stalk group failed; group=%d code=%s",
                        group_id, group.get("reason_code"),
                    )
            if groups and not successful:
                raise StalkDataError("هیچ‌یک از گروه‌های مشترک این حساب قابل خواندن نبود.")
            return build_report(
                identifier=identifier,
                username=profile.username or ("" if identifier.isdecimal() else identifier),
                uid=str(profile.uid),
                groups=groups,
                messages=messages,
                generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                public_link_template=self.settings.search_link_template,
                private_link_template=self.settings.search_private_link_template,
            )
        finally:
            try:
                await client.close()
            except Exception:  # noqa: BLE001 - close failures are non-fatal
                pass
