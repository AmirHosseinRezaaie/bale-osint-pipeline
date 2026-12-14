"""Bale RPC operations for collecting one person's messages per group.

Two read-only strategies are implemented:

* ``search`` — the same flow the Bale web UI uses (open a group, search, pick
  the person). It is targeted, so it is the default.
* ``history`` — page through the group history and keep only the target's
  messages. Slower, but independent of the search index.

Both only read messages that Bale already shows to the authenticated account.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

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
    if _has(content, "stickerMessage"):
        return "sticker", None, None, "stickerMessage"
    if _has(content, "animatedStickerMessage"):
        return "sticker", None, None, "animatedStickerMessage"
    if _has(content, "serviceMessage"):
        text = str(getattr(content.serviceMessage, "text", "") or "") or None
        return "service", text, None, "serviceMessage"
    if _has(content, "emptyMessage"):
        return "empty", None, None, "emptyMessage"
    variant = _populated_variant(content)
    if variant is None:
        return "empty", None, None, None
    return "unknown", None, None, variant


# --------------------------------------------------------------------------- #
# Target and group resolution
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class ResolvedTarget:
    username: str
    uid: int
    method: str


@dataclass(frozen=True)
class GroupHandle:
    group_id: int
    access_hash: int
    title: str | None = None
    is_member: bool | None = None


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
) -> int | None:
    """Return the single candidate whose real profile ``nick`` matches exactly."""
    from bale import bale_pb2 as pb

    verified: list[int] = []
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
            verified.append(int(uid))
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
        int(getattr(user, "id", 0) or 0)
        for user in (getattr(found, "users", ()) or ())
        if _wrapped(getattr(user, "nick", None)).lstrip("@").casefold() == wanted
        and int(getattr(user, "id", 0) or 0)
    ]
    unique = list(dict.fromkeys(matches))
    if unique:
        if len(unique) != 1:
            raise CollectionError("Bale returned multiple exact profile matches.", "ambiguous_target")
        return ResolvedTarget(username, unique[0], MATCH_EXACT_NICK)

    candidates = _candidate_pairs(found)
    if is_numeric_identifier(username):
        if not candidates:
            # An empty payload is intermittent for valid phone handles, so this
            # stays transient rather than being treated as "not found".
            raise CollectionError("Bale returned no profile for this numeric identifier.", "empty_user_lookup")
        if len(candidates) > 1:
            raise CollectionError("Bale returned multiple profiles for this numeric identifier.", "ambiguous_target")
        return ResolvedTarget(username, next(iter(candidates)), MATCH_NUMERIC_UNIQUE_PROFILE)

    verified = await _verified_candidate(client, candidates, wanted, timeout)
    if verified is not None:
        return ResolvedTarget(username, verified, MATCH_PROFILE_NICK)

    for group_id in dict.fromkeys(int(value) for value in group_hints):
        member_pairs = await _search_members(client, group_id, username, timeout)
        verified = await _verified_candidate(client, member_pairs, wanted, timeout)
        if verified is not None:
            return ResolvedTarget(username, verified, MATCH_PROFILE_NICK)

    peer_pairs = await _search_peers(client, username, timeout)
    verified = await _verified_candidate(client, peer_pairs, wanted, timeout)
    if verified is not None:
        return ResolvedTarget(username, verified, MATCH_PROFILE_NICK)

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
    is_member = None
    if _has(full, "isMember"):
        is_member = bool(getattr(full.isMember, "value", False))
    return GroupHandle(resolved_id, resolved_hash, title, is_member)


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


def _build_query(group_id: int, group_access_hash: int, sender_uid: int) -> Any:
    """Build the search filter: this group + this sender, no text query."""
    from bale import bale_pb2 as pb

    query = pb.AndQuery()
    peer = query.searchPeerCondition.peer
    peer.type = PEER_CHANNEL
    peer.id = int(group_id)
    peer.accessHash = int(group_access_hash or 0) or 1
    query.searchSender.userId = int(sender_uid)
    return query


def message_from_search(hit: Any, group_id: int) -> dict[str, Any]:
    """Normalize one ``SearchResult.result`` into a plain message record."""
    sender_id = int(getattr(hit, "senderId", 0) or 0)
    content = hit.content if _has(hit, "content") else None
    kind, text, media, variant = describe_content(content)
    return {
        "rid": int(getattr(hit, "rid", 0) or 0),
        "date": int(getattr(hit, "date", 0) or 0),
        "sender_id": sender_id,
        "kind": kind,
        "text": text,
        "media": media,
        "reply_to_rid": None,
        "edited_at": None,
        "raw_variant": variant,
        "source": "search",
        "group_id": int(group_id),
    }


async def search_page(
    client: Any,
    *,
    group_id: int,
    group_access_hash: int,
    sender_uid: int,
    load_more_state: bytes | None = None,
    timeout: float = 20.0,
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
        message = message_from_search(hit.result, group_id)
        if message["rid"] <= 0 or message["sender_id"] != int(sender_uid):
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
    )


# --------------------------------------------------------------------------- #
# History fallback strategy
# --------------------------------------------------------------------------- #

def message_from_history(entry: Any, group_id: int) -> dict[str, Any]:
    """Normalize one ``History`` entry into a plain message record."""
    content = entry.message if _has(entry, "message") else None
    kind, text, media, variant = describe_content(content)
    reply_to_rid = None
    if _has(entry, "quotedMessage"):
        reply_to_rid = _wrapped_int(entry.quotedMessage, "messageId")
    return {
        "rid": int(getattr(entry, "rid", 0) or 0),
        "date": int(getattr(entry, "date", 0) or 0),
        "sender_id": int(getattr(entry, "senderUid", 0) or 0),
        "kind": kind,
        "text": text,
        "media": media,
        "reply_to_rid": reply_to_rid,
        "edited_at": _wrapped_int(entry, "editedAt"),
        "raw_variant": variant,
        "source": "history",
        "group_id": int(group_id),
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
    request.limit = max(1, int(limit))

    response = await client.call(MESSAGING_SERVICE, "LoadHistory", request, timeout=timeout)
    if response is None:
        raise CollectionError("Bale returned no history response.", "empty_search_page")

    entries = list(getattr(response, "history", ()) or ())
    messages: list[dict[str, Any]] = []
    skipped = 0
    for entry in entries:
        message = message_from_history(entry, group_id)
        if since_date and message["date"] and message["date"] < int(since_date):
            skipped += 1
            continue
        if message["rid"] <= 0 or message["sender_id"] != int(sender_uid):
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
    )
