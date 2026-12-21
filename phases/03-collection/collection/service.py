"""Bale RPC operations for collecting one person's messages per group.

Two read-only strategies are implemented:

* ``search`` — uses Bale's SearchMessages RPC. A plain ``searchSender`` filter
  returns nothing; the working shape is an ``orQuery`` holding this sender and
  this conversation, which Bale resolves as "messages from that person here".
* ``history`` — page through the group history and keep only the target's
  messages. Slower, but independent of the search index.

Both only read messages that Bale already shows to the authenticated account.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from .config import MAX_HISTORY_PAGE_SIZE

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,64}$")
USERS_SERVICE = "bale.users.v1.Users"
GROUPS_SERVICE = "bale.groups.v1.Groups"
SEARCH_SERVICE = "bale.search.v1.Search"
MESSAGING_SERVICE = "bale.messaging.v2.Messaging"

PEER_CHANNEL = 2
PEER_USER = 1
INITIAL_BEFORE_DATE = -1
HISTORY_LOAD_MODE = 2
MATCH_EXACT_NICK = "exact_nick"
MATCH_PROFILE_NICK = "profile_nick"
MATCH_NUMERIC_UNIQUE_PROFILE = "numeric_unique_profile"
_MAX_VERIFY_CANDIDATES = 10

MESSAGE_LINK_TEMPLATE = "https://ble.ir/{nick}/{rid}/{date}"
PRIVATE_MESSAGE_LINK_TEMPLATE = "https://ble.ir/c/{peer_id}/{rid}/{date}"


def build_message_link(
    group_id: int,
    group_username: str | None,
    rid: int,
    date: int,
    *,
    group_type: int = 0,
    link_template: str = MESSAGE_LINK_TEMPLATE,
    private_link_template: str = PRIVATE_MESSAGE_LINK_TEMPLATE,
) -> str:
    """Build the public or private Bale link for one message."""
    username = str(group_username or "").strip().lstrip("@")
    if username and int(group_type or 0) == 1:
        template = link_template or MESSAGE_LINK_TEMPLATE
        return template.format(
            nick=username, username=username, rid=rid, date=date,
            group_id=group_id, peer_id=group_id,
        )
    template = private_link_template or PRIVATE_MESSAGE_LINK_TEMPLATE
    return template.format(
        nick="", username="", rid=rid, date=date,
        group_id=group_id, peer_id=group_id,
    )

_TEXT_VARIANTS = ("textMessage", "longTextMessage")
_MEDIA_EXT_KINDS = (
    ("documentExPhoto", "photo"),
    ("documentExVideo", "video"),
    ("documentExVoice", "voice"),
    ("documentExAudio", "audio"),
    ("documentExGif", "gif"),
)


class CollectionError(RuntimeError):
    """A collection step could not be completed reliably."""

    def __init__(self, message: str, code: str = "collection_failed"):
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------- #
# Identifier handling
# --------------------------------------------------------------------------- #

def is_numeric_identifier(value: str) -> bool:
    """True for Bale phone-number handles such as ``09121234567``."""
    return bool(value) and value.isascii() and value.isdigit()


def normalize_username(value: str) -> str:
    username = (value or "").strip()
    if username.startswith("@"):
        username = username[1:]
    # Bale numeric handles may be pasted with Persian or Arabic-Indic digits.
    # Normalize only all-digit identifiers; never rewrite mixed usernames.
    if username and all(char.isdecimal() for char in username):
        username = "".join(str(unicodedata.decimal(char)) for char in username)
    if not USERNAME_RE.fullmatch(username):
        raise ValueError("Invalid Bale username. Expected @username.")
    return username


# --------------------------------------------------------------------------- #
# Proto helpers
# --------------------------------------------------------------------------- #

def _wrapped(value: Any) -> str:
    if value is None:
        return ""
    return str(getattr(value, "value", value) or "")


def _has(message: Any, name: str) -> bool:
    """Safe ``HasField``; unknown fields read as absent."""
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
        value = int(getattr(getattr(message, name), "value", 0) or 0)
    except (AttributeError, TypeError, ValueError):
        return None
    return value or None


def _populated_variant(message: Any) -> str | None:
    """Return the single populated sub-message field name, or None if ambiguous."""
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


def _media_info(media: Any) -> dict[str, Any]:
    info: dict[str, Any] = {
        "kind": "document",
        "mime": str(getattr(media, "mimeType", "") or ""),
        "name": str(getattr(media, "name", "") or ""),
        "size": int(getattr(media, "fileSize", 0) or 0),
        "file_id": int(getattr(media, "fileId", 0) or 0),
        "access_hash": int(getattr(media, "accessHash", 0) or 0),
        "width": None,
        "height": None,
        "duration": None,
        "caption": None,
    }
    if _has(media, "ext"):
        ext = media.ext
        for field_name, kind in _MEDIA_EXT_KINDS:
            if _has(ext, field_name):
                info["kind"] = kind
                sub = getattr(ext, field_name)
                info["width"] = int(getattr(sub, "w", 0) or 0) or None
                info["height"] = int(getattr(sub, "h", 0) or 0) or None
                info["duration"] = int(getattr(sub, "duration", 0) or 0) or None
                break
    if _has(media, "caption"):
        caption = str(getattr(media.caption, "text", "") or "") or None
        info["caption"] = caption
    return info


# Map every known Message oneof variant to a stable logical kind. Unknown
# variants keep their raw name so consumers can still count them.
_KIND_BY_VARIANT = {
    "textMessage": "text",
    "longTextMessage": "text",
    "documentMessage": "media",
    "stickerMessage": "sticker",
    "animatedStickerMessage": "sticker",
    "serviceMessage": "service",
    "bannedMessage": "service",
    "emptyMessage": "empty",
    "deletedMessage": "deleted",
    "pollMessage": "poll",
    "story": "story",
    "jsonMessage": "json",
    "templateMessage": "template",
    "templateMessageResponse": "template",
    "liveMessage": "live",
    "protectedMessage": "protected",
    "giftPacketMessage": "gift",
    "goldGiftPacketMessage": "gift",
    "advertisementMessage": "advertisement",
    "unsupportedMessage": "unsupported",
    "crowdFundingMessage": "funding",
    "premiumMessage": "premium",
    "newPremiumMessage": "premium",
    "boughtPremiumMessage": "premium",
    "bankMessage": "bank",
    "binaryMessage": "binary",
    "orderMessage": "order",
    "purchaseMessage": "purchase",
    "nasimEncryptedMessage": "encrypted",
    "streamedMessage": "streamed",
}
_TEXT_FIELDS = ("text", "caption", "question", "title", "description")


def _variant_text(variant_message: Any) -> str | None:
    """Best-effort text extraction from a variant message's common text fields."""
    for field_name in _TEXT_FIELDS:
        value = getattr(variant_message, field_name, None)
        if value is None:
            continue
        text = str(value or "").strip()
        if text:
            return text
    return None


def describe_content(content: Any) -> tuple[str, str | None, dict[str, Any] | None, str | None]:
    """Map one ``Message`` content object to ``(kind, text, media, variant)``."""
    if content is None:
        return "empty", None, None, None
    for name in _TEXT_VARIANTS:
        if _has(content, name):
            text = str(getattr(getattr(content, name), "text", "") or "") or None
            return "text", text, None, name
    if _has(content, "documentMessage"):
        media = _media_info(content.documentMessage)
        return "media", media.get("caption"), media, "documentMessage"

    variant = _populated_variant(content)
    if variant is None:
        already = next(
            (name for name in ("stickerMessage", "animatedStickerMessage", "serviceMessage",
                               "emptyMessage", "deletedMessage")
             if _has(content, name)),
            None,
        )
        if already is None:
            return "empty", None, None, None
        variant = already

    kind = _KIND_BY_VARIANT.get(variant, "unknown")
    text = None
    if kind == "service":
        text = _variant_text(getattr(content, variant))
    elif kind in {"poll", "template", "json", "live", "protected", "story"}:
        text = _variant_text(getattr(content, variant))
    return kind, text, None, variant


def content_variant_name(content: Any) -> str:
    """Return the populated raw variant name for diagnostics (never the text)."""
    if content is None:
        return "none"
    variant = _populated_variant(content)
    if variant:
        return variant
    for name in _TEXT_VARIANTS:
        if _has(content, name):
            return name
    return "none"


async def sample_content_variants(
    client: Any,
    *,
    group_id: int,
    group_access_hash: int,
    pages: int = 3,
    limit: int = MAX_HISTORY_PAGE_SIZE,
    timeout: float = 20.0,
) -> dict[str, int]:
    """Count ``kind/raw_variant`` pairs over a few history pages (no text saved)."""
    from bale import bale_pb2 as pb

    counts: dict[str, int] = {}
    cursor = INITIAL_BEFORE_DATE
    for _ in range(max(1, int(pages))):
        request = pb.LoadHistoryRequest()
        request.peer.type = PEER_CHANNEL
        request.peer.id = int(group_id)
        request.peer.accessHash = int(group_access_hash or 0) or 1
        request.date = int(cursor)
        request.loadMode = HISTORY_LOAD_MODE
        request.limit = min(MAX_HISTORY_PAGE_SIZE, max(1, int(limit)))
        response = await client.call(MESSAGING_SERVICE, "LoadHistory", request, timeout=timeout)
        entries = list(getattr(response, "history", ()) or ()) if response is not None else []
        if not entries:
            break
        for entry in entries:
            content = entry.message if _has(entry, "message") else None
            kind, _text, _media, _variant = describe_content(content)
            key = f"{kind}/{_variant or '-'}"
            counts[key] = counts.get(key, 0) + 1
        oldest = min((int(getattr(entry, "date", 0) or 0) for entry in entries), default=0)
        if oldest <= 0 or oldest == cursor:
            break
        cursor = oldest
    return counts


# --------------------------------------------------------------------------- #
# Target and group resolution
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class ResolvedTarget:
    username: str
    uid: int
    method: str
    access_hash: int = 0


@dataclass(frozen=True)
class GroupHandle:
    group_id: int
    access_hash: int
    title: str | None = None
    is_member: bool | None = None
    username: str | None = None


def _candidate_pairs(response: Any) -> dict[int, int]:
    """Collect ``uid -> access hash`` pairs from a search response."""
    pairs: dict[int, int] = {}
    for user in getattr(response, "users", ()) or ():
        uid = int(getattr(user, "id", 0) or 0)
        if uid:
            pairs.setdefault(uid, int(getattr(user, "accessHash", 0) or 0))
    for peer in getattr(response, "userPeers", ()) or ():
        uid = int(getattr(peer, "uid", 0) or 0)
        if uid:
            access_hash = int(getattr(peer, "accessHash", 0) or 0)
            pairs[uid] = access_hash or pairs.get(uid, 0)
    return pairs


def _looks_like_auth_error(exc: Exception) -> bool:
    name = type(exc).__name__.casefold()
    message = str(exc).casefold()
    return any(
        marker in name or marker in message
        for marker in ("unauthenticated", "permissiondenied", "permission denied", "authentication")
    )


async def _verified_candidate(
    client: Any,
    pairs: dict[int, int],
    wanted: str,
    timeout: float,
) -> tuple[int, int] | None:
    """Return ``(uid, access_hash)`` for the single exact-``nick`` candidate."""
    from bale import bale_pb2 as pb

    verified: list[tuple[int, int]] = []
    auth_failure = False
    for uid, access_hash in list(pairs.items())[:_MAX_VERIFY_CANDIDATES]:
        request = pb.GetFullUserRequest()
        request.peer.uid = int(uid)
        request.peer.accessHash = int(access_hash or 0)
        try:
            response = await client.call(USERS_SERVICE, "GetFullUser", request, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - one unreadable candidate must not fail the run
            if _looks_like_auth_error(exc):
                auth_failure = True
            continue
        if response is None or not _has(response, "fullUser"):
            continue
        nick = _wrapped(getattr(response.fullUser, "nick", None)).lstrip("@").casefold()
        if nick == wanted:
            profile_hash = int(getattr(response.fullUser, "accessHash", 0) or 0) or int(access_hash or 0)
            verified.append((int(uid), profile_hash))
    if not verified and auth_failure:
        raise CollectionError(
            "The Bale session was rejected during profile verification.", "auth_error",
        )
    if len(verified) > 1:
        raise CollectionError(
            "Bale returned multiple profiles for this identifier.", "ambiguous_target",
        )
    return verified[0] if verified else None


async def _search_members(
    client: Any,
    group_id: int,
    username: str,
    timeout: float,
) -> dict[int, int]:
    """Search this username inside one mutual group, the way the web UI does."""
    from bale import bale_pb2 as pb

    request = pb.SearchMembersRequest()
    request.query.query = username.encode("utf-8")
    request.exPeer.type = PEER_CHANNEL
    request.exPeer.id = int(group_id)
    request.exPeer.accessHash = 1
    response = await client.call(SEARCH_SERVICE, "SearchMembers", request, timeout=timeout)
    if response is None:
        return {}
    return {
        int(peer.uid): int(getattr(peer, "accessHash", 0) or 0)
        for peer in (getattr(response, "users", ()) or ())
        if int(getattr(peer, "uid", 0) or 0)
    }


async def _search_peers(
    client: Any,
    username: str,
    timeout: float,
) -> dict[int, int]:
    """Global Bale peer search for this username."""
    from bale import bale_pb2 as pb

    request = pb.SearchPeerRequest()
    request.query.add().searchPeerTypeCondition.peerType = PEER_USER
    request.query.add().searchPieceText.query = username.encode("utf-8")
    response = await client.call(SEARCH_SERVICE, "SearchPeer", request, timeout=timeout)
    if response is None:
        return {}
    pairs = _candidate_pairs(response)
    for result in getattr(response, "searchResults", ()) or ():
        if not _has(result, "peer"):
            continue
        if int(getattr(result.peer, "type", 0) or 0) != PEER_USER:
            continue
        uid = int(getattr(result.peer, "id", 0) or 0)
        if uid:
            pairs.setdefault(uid, 0)
    return pairs


async def resolve_target(
    client: Any,
    username: str,
    timeout: float = 20.0,
    group_hints: Any = (),
) -> ResolvedTarget:
    """Resolve one identifier to the user id used as the sender filter.

    Resolution is layered and every accepted profile is verified by its exact
    ``nick``; a peer-only search hit is never trusted blindly:

    1. exact ``nick`` in the ``SearchContacts`` payload;
    2. verified ``nick`` via ``GetFullUser`` for the peers that search returned
       (Bale often returns a ``UserPeer`` without the ``User`` object);
    3. ``SearchMembers`` inside each mutual group — the web UI flow;
    4. global ``SearchPeer`` for the username.

    Phone-number handles never match ``nick``, so they are accepted only when
    exactly one profile came back for that exact numeric query.
    """
    from bale import bale_pb2 as pb

    username = normalize_username(username)
    wanted = username.casefold()

    search = pb.SearchContactsRequest()
    search.request = username
    found = await client.call(USERS_SERVICE, "SearchContacts", search, timeout=timeout)
    if found is None:
        raise CollectionError("Bale returned an empty profile lookup.", "empty_user_lookup")

    matches = [
        (
            int(getattr(user, "id", 0) or 0),
            int(getattr(user, "accessHash", 0) or 0),
        )
        for user in (getattr(found, "users", ()) or ())
        if _wrapped(getattr(user, "nick", None)).lstrip("@").casefold() == wanted
        and int(getattr(user, "id", 0) or 0)
    ]
    unique = list(dict.fromkeys(matches))
    if unique:
        if len(unique) != 1:
            raise CollectionError("Bale returned multiple exact profile matches.", "ambiguous_target")
        uid, access_hash = unique[0]
        if not access_hash:
            access_hash = _candidate_pairs(found).get(uid, 0)
        return ResolvedTarget(username, uid, MATCH_EXACT_NICK, access_hash)

    candidates = _candidate_pairs(found)
    if is_numeric_identifier(username):
        if not candidates:
            # An empty payload is intermittent for valid phone handles, so this
            # stays transient rather than being treated as "not found".
            raise CollectionError("Bale returned no profile for this numeric identifier.", "empty_user_lookup")
        if len(candidates) > 1:
            raise CollectionError("Bale returned multiple profiles for this numeric identifier.", "ambiguous_target")
        uid, access_hash = next(iter(candidates.items()))
        return ResolvedTarget(username, uid, MATCH_NUMERIC_UNIQUE_PROFILE, access_hash)

    verified = await _verified_candidate(client, candidates, wanted, timeout)
    if verified is not None:
        return ResolvedTarget(username, verified[0], MATCH_PROFILE_NICK, verified[1])

    for group_id in dict.fromkeys(int(value) for value in group_hints):
        member_pairs = await _search_members(client, group_id, username, timeout)
        verified = await _verified_candidate(client, member_pairs, wanted, timeout)
        if verified is not None:
            return ResolvedTarget(username, verified[0], MATCH_PROFILE_NICK, verified[1])

    peer_pairs = await _search_peers(client, username, timeout)
    verified = await _verified_candidate(client, peer_pairs, wanted, timeout)
    if verified is not None:
        return ResolvedTarget(username, verified[0], MATCH_PROFILE_NICK, verified[1])

    raise CollectionError("No exact profile match was returned by Bale.", "target_not_found")


async def ensure_group_handle(
    client: Any,
    group_id: int,
    access_hash: int = 0,
    timeout: float = 20.0,
) -> GroupHandle:
    """Return a usable group access hash, asking Bale when Phase 02 had none."""
    if int(access_hash or 0) > 1:
        return GroupHandle(int(group_id), int(access_hash))

    from bale import bale_pb2 as pb

    request = pb.GetFullGroupRequest()
    request.peer.groupId = int(group_id)
    request.peer.accessHash = int(access_hash or 0) or 1
    response = await client.call(GROUPS_SERVICE, "GetFullGroup", request, timeout=timeout)
    if response is None or not _has(response, "fullGroup"):
        raise CollectionError("Bale did not return details for this group.", "group_unavailable")
    full = response.fullGroup
    resolved_id = int(getattr(full, "id", 0) or 0) or int(group_id)
    resolved_hash = (
        int(getattr(full, "accessHash", 0) or 0)
        or int(access_hash or 0)
        or 1
    )
    title = str(getattr(full, "title", "") or "") or None
    nick = getattr(full, "nick", None)
    username = str(getattr(nick, "value", nick) or "").strip().lstrip("@") or None
    is_member = None
    if _has(full, "isMember"):
        is_member = bool(getattr(full.isMember, "value", False))
    return GroupHandle(resolved_id, resolved_hash, title, is_member, username)


# --------------------------------------------------------------------------- #
# Search strategy
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Page:
    """One page of collected messages plus the cursor for the next page."""

    messages: list[dict[str, Any]]
    next_state: bytes | None = None
    before_date: int | None = None
    reported_total: int = 0
    skipped: int = 0
    raw_entries: int = 0
    oldest_date: int | None = None


def _build_query(group_id: int, group_access_hash: int, sender_uid: int) -> Any:
    """Build the verified search filter for one sender inside one conversation.

    A flat ``searchSender`` condition returns zero results on Bale, while an
    ``orQuery`` that carries the sender and the conversation together is
    resolved as "this person's messages in this chat" (verified against live
    data). Keep this structure: it is the only working shape found.
    """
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


def _build_search_probe_queries(
    group_id: int, group_access_hash: int, sender_uid: int,
    probe_text: str | None = None,
) -> list[tuple[str, Any]]:
    """Build read-only query variants to identify Bale's effective scope filter."""
    from bale import bale_pb2 as pb

    variants: list[tuple[str, Any]] = []
    # The only sender filter that works: sender + conversation inside orQuery.
    variants.append(("or_sender_peer", _build_query(group_id, group_access_hash, sender_uid)))

    sender_only = pb.AndQuery()
    sender_only.searchSender.userId = int(sender_uid)
    variants.append(("sender_only", sender_only))

    peer_only = pb.AndQuery()
    peer = peer_only.searchPeerCondition.peer
    peer.type = PEER_CHANNEL
    peer.id = int(group_id)
    peer.accessHash = int(group_access_hash or 0) or 1
    variants.append(("peer_only", peer_only))

    sender_peer = _build_query(group_id, group_access_hash, sender_uid)
    variants.append(("sender_plus_peer", sender_peer))

    for scope in (1, 2):
        scoped_peer_only = pb.AndQuery()
        scoped_peer = scoped_peer_only.searchPeerCondition.peer
        scoped_peer.type = PEER_CHANNEL
        scoped_peer.id = int(group_id)
        scoped_peer.accessHash = int(group_access_hash or 0) or 1
        scoped_peer_only.searchScopeCondition.scope = scope
        variants.append((f"peer_scope_{scope}", scoped_peer_only))

        scoped = pb.AndQuery()
        scoped.searchSender.userId = int(sender_uid)
        scoped.searchScopeCondition.scope = scope
        variants.append((f"sender_plus_scope_{scope}", scoped))

        scoped_peer = _build_query(group_id, group_access_hash, sender_uid)
        scoped_peer.searchScopeCondition.scope = scope
        variants.append((f"sender_peer_scope_{scope}", scoped_peer))

    if probe_text and probe_text.strip():
        text_only = pb.AndQuery()
        text_only.searchPieceText.query = probe_text.strip().encode("utf-8")
        variants.append(("text_only", text_only))

        text_peer = pb.AndQuery()
        text_peer.searchPieceText.query = probe_text.strip().encode("utf-8")
        text_peer.searchPeerCondition.peer.type = PEER_CHANNEL
        text_peer.searchPeerCondition.peer.id = int(group_id)
        text_peer.searchPeerCondition.peer.accessHash = int(group_access_hash or 0) or 1
        variants.append(("text_plus_peer", text_peer))

        sender_text = pb.AndQuery()
        sender_text.searchSender.userId = int(sender_uid)
        sender_text.searchPieceText.query = probe_text.strip().encode("utf-8")
        variants.append(("sender_plus_text", sender_text))

        sender_text_peer = _build_query(group_id, group_access_hash, sender_uid)
        sender_text_peer.searchPieceText.query = probe_text.strip().encode("utf-8")
        variants.append(("sender_text_plus_peer", sender_text_peer))

    return variants


async def diagnose_search(
    client: Any,
    *,
    group_id: int,
    group_access_hash: int,
    sender_uid: int,
    probe_text: str | None = None,
    timeout: float = 20.0,
) -> list[dict[str, int | str | bool]]:
    """Compare search-filter variants without exposing message contents or IDs."""
    from bale import bale_pb2 as pb

    diagnostics: list[dict[str, int | str | bool]] = []
    for name, query in _build_search_probe_queries(
        group_id, group_access_hash, sender_uid, probe_text,
    ):
        request = pb.SearchMessagesRequest()
        request.query.CopyFrom(query)
        response = await client.call(
            SEARCH_SERVICE, "SearchMessages", request, timeout=timeout,
        )
        hits = list(getattr(response, "searchResults", ()) or ()) if response is not None else []
        sender_matches = 0
        group_matches = 0
        for item in hits:
            if not _has(item, "result"):
                continue
            result = item.result
            sender_matches += int(int(getattr(result, "senderId", 0) or 0) == int(sender_uid))
            peer = getattr(result, "peer", None)
            same_group = (
                peer is not None
                and int(getattr(peer, "type", 0) or 0) == PEER_CHANNEL
                and int(getattr(peer, "id", 0) or 0) == int(group_id)
            )
            group_matches += int(same_group)
        diagnostics.append({
            "variant": name,
            "raw": len(hits),
            "reported_total": int(getattr(response, "resultCount", 0) or 0) if response is not None else 0,
            "sender_matches": sender_matches,
            "group_matches": group_matches,
            "sender_and_group_matches": sum(
                1 for item in hits
                if _has(item, "result")
                and int(getattr(item.result, "senderId", 0) or 0) == int(sender_uid)
                and int(getattr(getattr(item.result, "peer", None), "type", 0) or 0) == PEER_CHANNEL
                and int(getattr(getattr(item.result, "peer", None), "id", 0) or 0) == int(group_id)
            ),
            "has_cursor": bool(
                response is not None
                and _has(response, "loadMoreState")
                and getattr(response.loadMoreState, "value", b"")
            ),
        })
    return diagnostics


def message_from_search(
    hit: Any,
    group_id: int,
    *,
    group_access_hash: int = 0,
    sender_access_hash: int = 0,
    group_username: str | None = None,
    group_type: int = 0,
    link_template: str = MESSAGE_LINK_TEMPLATE,
    private_link_template: str = PRIVATE_MESSAGE_LINK_TEMPLATE,
) -> dict[str, Any]:
    """Normalize one ``SearchResult.result`` into a plain message record."""
    sender_id = int(getattr(hit, "senderId", 0) or 0)
    content = hit.content if _has(hit, "content") else None
    kind, text, media, variant = describe_content(content)
    rid = int(getattr(hit, "rid", 0) or 0)
    date = int(getattr(hit, "date", 0) or 0)
    return {
        "rid": rid,
        "date": date,
        "sender_id": sender_id,
        "kind": kind,
        "text": text,
        "media": media,
        "link": build_message_link(
            group_id, group_username, rid, date,
            group_type=group_type,
            link_template=link_template,
            private_link_template=private_link_template,
        ),
        "reply_to_rid": None,
        "edited_at": None,
        "raw_variant": variant,
        "source": "search",
        "group_id": int(group_id),
        # Bale exposes no per-message access hash; keep the conversation hash
        # (Telethon's ``message.chat.access_hash`` analogue) and the sender's.
        "access_hash": int(group_access_hash or 0),
        "sender_access_hash": int(sender_access_hash or 0),
    }


async def search_page(
    client: Any,
    *,
    group_id: int,
    group_access_hash: int,
    sender_uid: int,
    load_more_state: bytes | None = None,
    timeout: float = 20.0,
    from_date: int = 0,
    since_date: int = 0,
    sender_access_hash: int = 0,
    group_username: str | None = None,
    group_type: int = 0,
    link_template: str = MESSAGE_LINK_TEMPLATE,
    private_link_template: str = PRIVATE_MESSAGE_LINK_TEMPLATE,
) -> Page:
    """Ask Bale for one page of this sender's messages in this group."""
    from bale import bale_pb2 as pb

    query = _build_query(group_id, group_access_hash, sender_uid)
    if load_more_state:
        request = pb.SearchMessageMoreRequest()
        request.loadMoreState.value = load_more_state
        request.query.CopyFrom(query)
        method = "SearchMessageMore"
    else:
        request = pb.SearchMessagesRequest()
        request.query.CopyFrom(query)
        method = "SearchMessages"

    response = await client.call(SEARCH_SERVICE, method, request, timeout=timeout)
    if response is None:
        raise CollectionError("Bale returned no search response.", "empty_search_page")

    hits = list(getattr(response, "searchResults", ()) or ())
    messages: list[dict[str, Any]] = []
    skipped = 0
    for hit in hits:
        if not _has(hit, "result"):
            skipped += 1
            continue
        result = hit.result
        message = message_from_search(
            result, group_id,
            group_access_hash=group_access_hash,
            sender_access_hash=sender_access_hash,
            group_username=group_username,
            group_type=group_type,
            link_template=link_template,
            private_link_template=private_link_template,
        )
        result_peer = getattr(result, "peer", None)
        same_group = (
            result_peer is not None
            and int(getattr(result_peer, "type", 0) or 0) == PEER_CHANNEL
            and int(getattr(result_peer, "id", 0) or 0) == int(group_id)
        )
        # Bale rids are signed int64 and are frequently negative once the high
        # bit is set; only a missing (0) rid is invalid. Rejecting negatives
        # silently dropped about half of the target's messages.
        if not message["rid"] or message["sender_id"] != int(sender_uid) or not same_group:
            skipped += 1
            continue
        if since_date and message["date"] and message["date"] < int(since_date):
            skipped += 1
            continue
        if from_date and message["date"] and message["date"] > int(from_date):
            skipped += 1
            continue
        messages.append(message)

    next_state = None
    if _has(response, "loadMoreState"):
        raw_state = bytes(getattr(response.loadMoreState, "value", b"") or b"")
        next_state = raw_state or None

    return Page(
        messages=messages,
        next_state=next_state,
        reported_total=int(getattr(response, "resultCount", 0) or 0),
        skipped=skipped,
        raw_entries=len(hits),
        oldest_date=min(
            (int(getattr(hit.result, "date", 0) or 0) for hit in hits if _has(hit, "result")),
            default=None,
        ),
    )


# --------------------------------------------------------------------------- #
# History strategy
# --------------------------------------------------------------------------- #

def message_from_history(
    entry: Any,
    group_id: int,
    *,
    group_access_hash: int = 0,
    sender_access_hash: int = 0,
    group_username: str | None = None,
    group_type: int = 0,
    link_template: str = MESSAGE_LINK_TEMPLATE,
    private_link_template: str = PRIVATE_MESSAGE_LINK_TEMPLATE,
) -> dict[str, Any]:
    """Normalize one ``History`` entry into a plain message record."""
    content = entry.message if _has(entry, "message") else None
    kind, text, media, variant = describe_content(content)
    reply_to_rid = None
    if _has(entry, "quotedMessage"):
        reply_to_rid = _wrapped_int(entry.quotedMessage, "messageId")
    rid = int(getattr(entry, "rid", 0) or 0)
    date = int(getattr(entry, "date", 0) or 0)
    return {
        "rid": rid,
        "date": date,
        "sender_id": int(getattr(entry, "senderUid", 0) or 0),
        "kind": kind,
        "text": text,
        "media": media,
        "link": build_message_link(
            group_id, group_username, rid, date,
            group_type=group_type,
            link_template=link_template,
            private_link_template=private_link_template,
        ),
        "reply_to_rid": reply_to_rid,
        "edited_at": _wrapped_int(entry, "editedAt"),
        "raw_variant": variant,
        "source": "history",
        "group_id": int(group_id),
        "access_hash": int(group_access_hash or 0),
        "sender_access_hash": int(sender_access_hash or 0),
    }


async def history_page(
    client: Any,
    *,
    group_id: int,
    group_access_hash: int,
    sender_uid: int,
    before_date: int | None = None,
    limit: int = 50,
    timeout: float = 20.0,
    since_date: int = 0,
    sender_access_hash: int = 0,
    group_username: str | None = None,
    group_type: int = 0,
    link_template: str = MESSAGE_LINK_TEMPLATE,
    private_link_template: str = PRIVATE_MESSAGE_LINK_TEMPLATE,
) -> Page:
    """Read one page of group history and keep only this sender's messages."""
    from bale import bale_pb2 as pb

    current_date = INITIAL_BEFORE_DATE if before_date is None else int(before_date)
    request = pb.LoadHistoryRequest()
    peer = request.peer
    peer.type = PEER_CHANNEL
    peer.id = int(group_id)
    peer.accessHash = int(group_access_hash or 0) or 1
    request.date = current_date
    request.loadMode = HISTORY_LOAD_MODE
    request.limit = min(MAX_HISTORY_PAGE_SIZE, max(1, int(limit)))

    response = await client.call(MESSAGING_SERVICE, "LoadHistory", request, timeout=timeout)
    if response is None:
        raise CollectionError("Bale returned no history response.", "empty_search_page")

    entries = list(getattr(response, "history", ()) or ())
    messages: list[dict[str, Any]] = []
    skipped = 0
    for entry in entries:
        message = message_from_history(
            entry, group_id,
            group_access_hash=group_access_hash,
            sender_access_hash=sender_access_hash,
            group_username=group_username,
            group_type=group_type,
            link_template=link_template,
            private_link_template=private_link_template,
        )
        if since_date and message["date"] and message["date"] < int(since_date):
            skipped += 1
            continue
        if not message["rid"] or message["sender_id"] != int(sender_uid):
            skipped += 1
            continue
        messages.append(message)

    dates = [int(getattr(entry, "date", 0) or 0) for entry in entries]
    valid_dates = [value for value in dates if value > 0]
    oldest = min(valid_dates) if valid_dates else None
    next_before_date = oldest if oldest is not None and oldest != current_date else None
    if since_date and oldest is not None and oldest <= int(since_date):
        # The next page would only contain messages older than the cutoff.
        next_before_date = None

    return Page(
        messages=messages,
        before_date=next_before_date,
        skipped=skipped,
        raw_entries=len(entries),
        oldest_date=oldest,
    )
