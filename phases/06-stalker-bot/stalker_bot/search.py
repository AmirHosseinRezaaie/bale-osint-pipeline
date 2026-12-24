"""Global Bale message search across every connected user session.

The search itself mirrors what the Bale client shows: a flat text query sent via
``SearchMessages`` / ``SearchMessageMore`` across every user token. Results are
deduplicated, classified and sorted with public results first (so every page
starts with clickable messages), then by relevance/activity.

Only messages from public channels/groups have usable Bale links. Private groups
and direct chats are shown without a link and are pushed to the final pages.

Search result state is intentionally kept in memory only; the bot does not store
searched messages in SQLite.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .config import Settings

SEARCH_SERVICE = "bale.search.v1.Search"
GROUPS_SERVICE = "bale.groups.v1.Groups"
PEER_USER = 1
PEER_CHANNEL = 2
SNIPPET_LENGTH = 110
URL_RE = re.compile(r"(?:https?://|www\.|t\.me/|ble\.ir/|telegram\.me/)", re.I)
_SAFE_NICK_RE = re.compile(r"[^A-Za-z0-9_]+")
_MARKDOWN_SAFE_RE = re.compile(r"[\*\u005f`]+")
_LINK_LABEL_SAFE_RE = re.compile(r"[\[\]\r\n]+")

# key -> (emoji, Persian label).  The order is the order of the filter buttons.
SEARCH_FILTERS: dict[str, tuple[str, str]] = {
    "all": ("🌐", "همه"),
    "group": ("👥", "گروه"),
    "channel": ("📢", "کانال"),
    "bot": ("🤖", "ربات"),
    "photo": ("🖼", "تصویر"),
    "video": ("🎬", "ویدیو"),
    "text": ("📄", "متن"),
    "web": ("🔗", "وب"),
    "audio": ("🎧", "صدا"),
    "chat": ("💬", "گفتگو"),
}

_MEDIA_EXT_KINDS = (
    ("documentExPhoto", "photo"),
    ("documentExVideo", "video"),
    ("documentExVoice", "audio"),
    ("documentExAudio", "audio"),
    ("documentExGif", "video"),
)

_TEXT_VARIANTS = ("textMessage", "longTextMessage")


@dataclass(frozen=True)
class SessionToken:
    """A user session token; never include ``token`` in repr or logs."""

    label: str
    token: str

    def __repr__(self) -> str:
        return f"SessionToken(label={self.label!r}, token=<redacted>)"


@dataclass
class SearchHit:
    rid: int
    date: int
    peer_type: int
    peer_id: int
    peer_kind: str
    peer_title: str
    peer_username: str
    sender_id: int
    sender_name: str
    text: str
    snippet: str
    category: str
    types: frozenset[str]
    link: str
    score: int = 0

    @property
    def emoji(self) -> str:
        return SEARCH_FILTERS.get(self.category, ("📄", "پیام"))[0]

    def render(self) -> str:
        label = escape_snippet(self.snippet)
        if not label:
            label = "پیام"
        source = self.peer_username or self.peer_title
        source_line = f"\n   ↳ {escape_snippet(source)}" if source else ""
        if self.link:
            return f"{self.emoji} [{label}]({self.link}){source_line}"
        return f"{self.emoji} {label}{source_line}"


@dataclass
class SearchOutcome:
    hits: list[SearchHit] = field(default_factory=list)
    sessions_ok: int = 0
    sessions_failed: int = 0
    errors: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #


def _has(message: Any, name: str) -> bool:
    if message is None:
        return False
    try:
        return bool(message.HasField(name))
    except (ValueError, AttributeError):
        return False


def _wrapped_text(value: Any) -> str:
    if value is None:
        return ""
    return str(getattr(value, "value", value) or "")


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def escape_snippet(text: str) -> str:
    """Make a snippet safe for Bale Markdown link labels."""
    value = normalize_text(text)
    value = _LINK_LABEL_SAFE_RE.sub(" ", value)
    value = value.replace("[", "(").replace("]", ")")
    value = _MARKDOWN_SAFE_RE.sub(" ", value)
    return normalize_text(value)


def safe_keyword(keyword: str) -> str:
    return _MARKDOWN_SAFE_RE.sub("", normalize_text(keyword))


def truncate_snippet(text: str, limit: int = SNIPPET_LENGTH) -> str:
    value = normalize_text(text)
    if len(value) <= limit:
        return value
    cut = value[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;،؛") + " …"


def snippet_for(text: str, keyword: str, limit: int = SNIPPET_LENGTH) -> str:
    """Keep the searched keyword visible by taking a window around it."""
    value = normalize_text(text)
    if len(value) <= limit:
        return value
    needle = keyword.casefold()
    position = value.casefold().find(needle) if needle else -1
    if position < 0:
        return truncate_snippet(value, limit)
    start = max(0, position - max(0, (limit - len(keyword)) // 2))
    if start > 0 and " " in value[start:position + len(keyword)]:
        start = value.find(" ", start)
        if start < 0 or start > position:
            start = max(0, position - max(0, (limit - len(keyword)) // 2))
    end = min(len(value), start + limit)
    snippet = value[start:end].strip(" ,.;،؛")
    if start > 0:
        snippet = "… " + snippet
    if end < len(value):
        snippet = snippet + " …"
    return snippet


def safe_nick(nick: str) -> str:
    return _SAFE_NICK_RE.sub("", str(nick or "").lstrip("@"))


# --------------------------------------------------------------------------- #
# Session loading
# --------------------------------------------------------------------------- #


def _token_from_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig").strip().splitlines()[0].strip()
    except (OSError, UnicodeError, IndexError):
        return ""


def _manifest_tokens(settings: Settings) -> list[tuple[str, str]]:
    path = settings.search_sessions_file
    if path is None or not Path(path).is_file():
        return []
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return []
    raw_sessions = payload.get("sessions") if isinstance(payload, dict) else payload
    if not isinstance(raw_sessions, list):
        return []

    candidates = [
        settings.search_sessions_dir,
        settings.search_sessions_dir.parent,
    ]
    found: list[tuple[str, str]] = []
    for index, item in enumerate(raw_sessions, 1):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip() or f"session-{index}"
        if item.get("enabled") is False:
            continue
        token_file = item.get("token_file")
        names: list[Path] = []
        if token_file:
            raw = Path(str(token_file)).expanduser()
            if raw.is_absolute():
                names.append(raw)
            else:
                names.extend(base / raw for base in candidates)
        else:
            names.extend(base / f"{name}.token" for base in candidates)
        token = ""
        for candidate in names:
            if candidate.is_file():
                token = _token_from_file(candidate)
                if token:
                    break
        if token:
            found.append((name, token))
    return found


def _directory_tokens(directory: Path, prefix: str) -> list[tuple[str, str]]:
    if directory is None or not Path(directory).is_dir():
        return []
    out: list[tuple[str, str]] = []
    for path in sorted(Path(directory).glob("*.token")):
        token = _token_from_file(path)
        if token:
            out.append((f"{prefix}:{path.stem}", token))
    return out


def _tokens_file_tokens(settings: Settings) -> list[tuple[str, str]]:
    path = settings.search_tokens_file
    if path is None or not Path(path).is_file():
        return []
    out: list[tuple[str, str]] = []
    try:
        lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return []
    for index, line in enumerate(lines, 1):
        value = line.strip()
        if value and not value.startswith("#"):
            out.append((f"tokens:{index}", value))
    return out


def load_search_tokens(settings: Settings) -> list[SessionToken]:
    """Collect unique user tokens from env, manifest, token file and folders."""
    raw: list[tuple[str, str]] = []
    if settings.search_token.strip():
        raw.append(("env", settings.search_token.strip()))
    raw.extend(_tokens_file_tokens(settings))
    raw.extend(_manifest_tokens(settings))
    raw.extend(_directory_tokens(settings.search_sessions_dir, "sessions"))

    unique: list[SessionToken] = []
    seen: set[str] = set()
    for label, token in raw:
        value = token.strip()
        if not value:
            continue
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        unique.append(SessionToken(label=label, token=value))
    return unique


# --------------------------------------------------------------------------- #
# Protobuf extraction
# --------------------------------------------------------------------------- #


def _document_media_kind(document: Any) -> str | None:
    mime = str(getattr(document, "mimeType", "") or "").lower()
    if mime.startswith("image/"):
        return "photo"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    if _has(document, "ext"):
        ext = document.ext
        for field_name, kind in _MEDIA_EXT_KINDS:
            if _has(ext, field_name):
                return kind
    return None


def _variant_text(variant: Any) -> str:
    for field_name in ("text", "caption", "question", "title", "description"):
        value = getattr(variant, field_name, None)
        if value is None:
            continue
        text = str(value or "").strip()
        if text:
            return text
    return ""


def content_info(content: Any) -> tuple[str, str | None]:
    """Return ``(text, media_kind)`` for one message content object."""
    if content is None:
        return "", None
    for name in _TEXT_VARIANTS:
        if _has(content, name):
            return str(getattr(getattr(content, name), "text", "") or ""), None
    if _has(content, "documentMessage"):
        document = content.documentMessage
        caption = str(getattr(getattr(document, "caption", None), "text", "") or "")
        if not caption:
            caption = str(getattr(document, "caption", "") or "")
        media = _document_media_kind(document)
        if not caption:
            caption = str(getattr(document, "name", "") or "")
        return caption, media
    if _has(content, "stickerMessage") or _has(content, "animatedStickerMessage"):
        return "", "photo"
    if _has(content, "liveMessage"):
        return _variant_text(getattr(content, "liveMessage")), "video"
    # Remaining variants (polls, templates, service messages, ...) still carry
    # text in one of the common fields.
    for field in (
        "serviceMessage", "pollMessage", "templateMessage", "templateMessageResponse",
        "jsonMessage", "protectedMessage", "streamedMessage", "story", "giftPacketMessage",
        "premiumMessage", "newPremiumMessage", "boughtPremiumMessage",
    ):
        if _has(content, field):
            return _variant_text(getattr(content, field)), None
    return "", None


def has_link_preview(content: Any) -> bool:
    if content is None:
        return False
    for name in _TEXT_VARIANTS:
        if _has(content, name):
            variant = getattr(content, name)
            if _has(variant, "ext") and _has(variant.ext, "textLinkPreview"):
                return True
    return False


def collect_peer_maps(
    response: Any,
    groups: dict[int, dict[str, Any]],
    users: dict[int, dict[str, Any]],
) -> None:
    for group in getattr(response, "groups", ()) or ():
        gid = int(getattr(group, "id", 0) or 0)
        if not gid:
            continue
        groups[gid] = {
            "title": str(getattr(group, "title", "") or ""),
            "nick": safe_nick(_wrapped_text(getattr(group, "nick", ""))),
            "group_type": int(getattr(group, "groupType", 0) or 0),
        }
    for user in getattr(response, "users", ()) or ():
        uid = int(getattr(user, "id", 0) or 0)
        if not uid:
            continue
        users[uid] = {
            "title": str(getattr(user, "name", "") or ""),
            "nick": safe_nick(_wrapped_text(getattr(user, "nick", ""))),
            "is_bot": bool(getattr(user, "isBot", False)),
        }


def _peer_category(peer_type: int, peer_id: int, groups: dict[int, dict[str, Any]],
                   users: dict[int, dict[str, Any]]) -> tuple[str, str, str, str]:
    """Return ``(kind, title, nick, sender_name)`` for a result peer."""
    if peer_type == PEER_CHANNEL:
        info = groups.get(peer_id, {})
        kind = "channel" if int(info.get("group_type", 0) or 0) == 1 else "group"
        return kind, str(info.get("title") or ""), str(info.get("nick") or ""), ""
    if peer_type == PEER_USER:
        info = users.get(peer_id, {})
        kind = "bot" if info.get("is_bot") else "chat"
        return kind, str(info.get("title") or ""), str(info.get("nick") or ""), str(info.get("title") or "")
    return "chat", "", "", ""


def _build_link(settings: Settings, peer_type: int, peer_id: int, nick: str,
                rid: int, date: int) -> str:
    """Return a public message link, or ``""`` when the peer is not public.

    Bale's private-group/direct-chat routes do not make a message reachable for
    other users, so those results must stay unlinked instead of producing a
    link that ends in "message does not exist".
    """
    nick = safe_nick(nick)
    if peer_type != PEER_CHANNEL or not nick:
        return ""
    return settings.search_link_template.format(
        nick=nick, rid=rid, peer_id=peer_id, peer_type=peer_type, date=date,
    )


def _make_hit(
    result: Any,
    keyword: str,
    groups: dict[int, dict[str, Any]],
    users: dict[int, dict[str, Any]],
    settings: Settings,
) -> SearchHit:
    peer = getattr(result, "peer", None)
    peer_type = int(getattr(peer, "type", 0) or 0)
    peer_id = int(getattr(peer, "id", 0) or 0)
    rid = int(getattr(result, "rid", 0) or 0)
    date = int(getattr(result, "date", 0) or 0)
    sender_id = int(getattr(result, "senderId", 0) or 0)
    content = result.content if _has(result, "content") else None
    text, media = content_info(content)
    text = normalize_text(text)
    has_url = bool(URL_RE.search(text)) or has_link_preview(content)

    kind, peer_title, nick, _ = _peer_category(peer_type, peer_id, groups, users)
    sender_name = ""
    if sender_id:
        sender = users.get(sender_id)
        if sender:
            sender_name = str(sender.get("title") or sender.get("nick") or "")
    if not text:
        label = {"photo": "تصویر", "video": "ویدیو", "audio": "صدا"}.get(media or "", "پیام")
        text = f"[{label}]" if media else (peer_title or "پیام")

    content_category = media or ("web" if has_url else "text")
    types = {content_category, kind}
    if media:
        primary = media
    elif has_url:
        primary = "web"
    elif kind == "bot":
        primary = "bot"
    elif kind == "chat":
        primary = "chat"
    else:
        primary = "text"

    score = text.casefold().count(keyword.casefold()) if keyword else 0
    link = _build_link(settings, peer_type, peer_id, nick, rid, date)
    return SearchHit(
        rid=rid,
        date=date,
        peer_type=peer_type,
        peer_id=peer_id,
        peer_kind=kind,
        peer_title=peer_title,
        peer_username=nick,
        sender_id=sender_id,
        sender_name=sender_name,
        text=text,
        snippet=snippet_for(text, keyword),
        category=primary,
        types=frozenset(types),
        link=link,
        score=score,
    )


def extract_hits(
    response: Any,
    keyword: str,
    groups: dict[int, dict[str, Any]],
    users: dict[int, dict[str, Any]],
    settings: Settings,
) -> tuple[list[SearchHit], bytes, int]:
    """Parse one response into hits, the next cursor and the reported total."""
    collect_peer_maps(response, groups, users)
    hits: list[SearchHit] = []
    for item in getattr(response, "searchResults", ()) or ():
        if not _has(item, "result"):
            continue
        hits.append(_make_hit(item.result, keyword, groups, users, settings))
    next_state = b""
    if _has(response, "loadMoreState"):
        raw = getattr(response.loadMoreState, "value", b"") or b""
        next_state = bytes(raw) if isinstance(raw, (bytes, bytearray)) else bytes(str(raw), "utf-8")
    reported = int(getattr(response, "resultCount", 0) or 0)
    return hits, next_state, reported


# --------------------------------------------------------------------------- #
# Search indexing helpers
# --------------------------------------------------------------------------- #


def dedupe_hits(hits: Iterable[SearchHit]) -> list[SearchHit]:
    unique: dict[tuple[int, int, int], SearchHit] = {}
    for hit in hits:
        key = (hit.peer_type, hit.peer_id, hit.rid)
        existing = unique.get(key)
        richness = (
            bool(hit.link),
            bool(hit.peer_username),
            bool(hit.peer_title),
            bool(hit.sender_name),
        )
        existing_richness = (
            (
                bool(existing.link),
                bool(existing.peer_username),
                bool(existing.peer_title),
                bool(existing.sender_name),
            )
            if existing is not None else None
        )
        if existing is None or (hit.score, hit.date, richness) > (
                existing.score, existing.date, existing_richness):
            unique[key] = hit
    return list(unique.values())


def sort_hits(hits: Iterable[SearchHit]) -> list[SearchHit]:
    """Put linkable (public) results first, then rank by relevance/activity."""
    return sorted(
        hits,
        key=lambda hit: (
            0 if hit.link else 1,
            -hit.score,
            -hit.date,
            hit.peer_type,
            hit.peer_id,
            hit.rid,
        ),
    )


def refresh_hit_links(hits: Iterable[SearchHit], settings: Settings) -> list[SearchHit]:
    """Rebuild links from the stored peer fields.

    Older archive entries may still contain a private ``/c/`` link. Rebuilding
    them from ``peer_username`` guarantees that only public peers stay linked.
    """
    refreshed = list(hits)
    for hit in refreshed:
        hit.peer_username = safe_nick(hit.peer_username)
        hit.link = _build_link(
            settings, hit.peer_type, hit.peer_id, hit.peer_username, hit.rid, hit.date,
        )
    return refreshed


def filter_hits(hits: Iterable[SearchHit], filter_key: str) -> list[SearchHit]:
    if not filter_key or filter_key == "all":
        return list(hits)
    return [hit for hit in hits if filter_key in hit.types]


def paginate(hits: list[SearchHit], page: int, page_size: int) -> tuple[list[SearchHit], int, int]:
    size = max(1, int(page_size))
    pages = max(1, math.ceil(len(hits) / size))
    current = max(1, min(int(page or 1), pages))
    start = (current - 1) * size
    return hits[start:start + size], current, pages


def render_search_page(
    keyword: str,
    hits: list[SearchHit],
    *,
    page: int,
    pages: int,
    filter_key: str,
    total: int,
    archived: bool = False,
) -> str:
    label = SEARCH_FILTERS.get(filter_key, SEARCH_FILTERS["all"])[1]
    title = (
        f"📂 *آرشیو آخرین جست‌وجو برای «{safe_keyword(keyword)}»*"
        if archived
        else f"🔍 *نتایج جست‌وجو برای «{safe_keyword(keyword)}»*"
    )
    lines = [
        title,
        "━━━━━━━━━━━━━━━",
        f"🔎 فیلتر: {label}  •  📊 {total:,} نتیجه  •  📄 صفحه {page}/{pages}",
        "",
    ]
    if not hits:
        lines.append("برای این فیلتر پیامی پیدا نشد.")
    else:
        lines.append("\n\n".join(hit.render() for hit in hits))
    lines.extend([
        "",
        "━━━━━━━━━━━━━━━",
        "مرتب‌سازی: ارتباط و فعالیت",
    ])
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Engine
# --------------------------------------------------------------------------- #


def _build_query(pb: Any, keyword: str, scope: int | None) -> Any:
    query = pb.AndQuery()
    query.searchPieceText.query = keyword.strip().encode("utf-8")
    if scope is not None:
        query.searchScopeCondition.scope = int(scope)
    return query


class SearchEngine:
    def __init__(self, settings: Settings, logger: logging.Logger):
        self.settings = settings
        self.logger = logger

    # ------------------------------------------------------------------ #
    # Public synchronous entry used by the bot polling thread
    # ------------------------------------------------------------------ #

    def search(self, keyword: str) -> SearchOutcome:
        tokens = load_search_tokens(self.settings)
        if not tokens:
            self.logger.warning("Search skipped; no connected user session token")
            return SearchOutcome(errors=["no_tokens"])
        try:
            return asyncio.run(self._search_sessions(tokens, keyword))
        except Exception as exc:  # noqa: BLE001 - bot boundary
            self.logger.error("Search failed; type=%s", type(exc).__name__)
            return SearchOutcome(sessions_failed=len(tokens), errors=["search_failed"])

    async def _search_sessions(self, tokens: list[SessionToken], keyword: str) -> SearchOutcome:
        semaphore = asyncio.Semaphore(max(1, self.settings.search_concurrency))
        tasks = [
            self._search_one(token, keyword, semaphore)
            for token in tokens
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        outcome = SearchOutcome()
        collected: list[SearchHit] = []
        for token, result in zip(tokens, results):
            if isinstance(result, Exception):
                outcome.sessions_failed += 1
                outcome.errors.append("session_failed")
                self.logger.warning("Search session failed; session=%s type=%s",
                                    token.label, type(result).__name__)
                continue
            hits, failed = result
            if failed:
                outcome.sessions_failed += 1
                outcome.errors.append("session_failed")
            else:
                outcome.sessions_ok += 1
                collected.extend(hits)
        outcome.hits = sort_hits(dedupe_hits(collected))[:self.settings.search_max_results]
        self.logger.info(
            "Search completed; sessions_ok=%d sessions_failed=%d hits=%d",
            outcome.sessions_ok, outcome.sessions_failed, len(outcome.hits),
        )
        return outcome

    async def _search_one(
        self,
        token: SessionToken,
        keyword: str,
        semaphore: asyncio.Semaphore,
    ) -> tuple[list[SearchHit], bool]:
        async with semaphore:
            try:
                from bale import BaleClient
            except Exception:
                self.logger.error("bale-sdk is not installed; search unavailable")
                return [], True
            client = BaleClient(token.token)
            try:
                await client.connect()
                hits = await self._search_with_client(client, keyword)
                return hits, False
            except Exception as exc:  # noqa: BLE001 - one session must not stop others
                self.logger.warning("Search session failed; session=%s type=%s",
                                    token.label, type(exc).__name__)
                return [], True
            finally:
                try:
                    await client.close()
                except Exception:  # noqa: BLE001 - close is best effort
                    pass

    async def _search_with_client(self, client: Any, keyword: str) -> list[SearchHit]:
        from bale import bale_pb2 as pb

        groups: dict[int, dict[str, Any]] = {}
        users: dict[int, dict[str, Any]] = {}
        used_scope: int | None = None
        query = None
        first_response = None
        for scope in (None, 1, 2):
            candidate = _build_query(pb, keyword, scope)
            request = pb.SearchMessagesRequest()
            request.query.CopyFrom(candidate)
            try:
                response = await client.call(
                    SEARCH_SERVICE, "SearchMessages", request,
                    timeout=self.settings.search_timeout,
                )
            except Exception:  # try the next scope if this one is rejected
                continue
            if response is None:
                continue
            first_response = response
            query = candidate
            used_scope = scope
            if (getattr(response, "searchResults", None) or
                    int(getattr(response, "resultCount", 0) or 0) > 0):
                break
        if first_response is None or query is None:
            raise RuntimeError("SearchMessages did not return a usable response")

        hits: list[SearchHit] = []
        page_hits, cursor, _ = extract_hits(first_response, keyword, groups, users, self.settings)
        hits.extend(page_hits)
        last_cursor = cursor
        pages = 1
        while (cursor and pages < self.settings.search_max_pages
               and len(hits) < self.settings.search_max_results):
            request = pb.SearchMessageMoreRequest()
            request.loadMoreState.value = cursor
            request.query.CopyFrom(query)
            try:
                response = await client.call(
                    SEARCH_SERVICE, "SearchMessageMore", request,
                    timeout=self.settings.search_timeout,
                )
            except Exception:
                # Keep the pages already collected if a later cursor fails.
                break
            if response is None:
                break
            page_hits, cursor, _ = extract_hits(response, keyword, groups, users, self.settings)
            if not page_hits:
                break
            hits.extend(page_hits)
            pages += 1
            if cursor == last_cursor:
                break
            last_cursor = cursor
        if used_scope is not None:
            self.logger.debug("Search scope used; scope=%s pages=%d", used_scope, pages)
        return await self._enrich_peer_metadata(client, hits)

    async def _enrich_peer_metadata(self, client: Any, hits: list[SearchHit]) -> list[SearchHit]:
        """Resolve public usernames for groups that SearchMessages omitted."""
        group_ids = sorted({
            hit.peer_id for hit in hits
            if hit.peer_type == 2 and hit.peer_id
        })
        if not group_ids:
            return hits
        from bale import bale_pb2 as pb

        metadata: dict[int, dict[str, Any]] = {}
        for start in range(0, len(group_ids), 50):
            request = pb.LoadGroupsRequest()
            for group_id in group_ids[start:start + 50]:
                item = request.peers.add()
                item.groupId = group_id
                item.accessHash = 0
            try:
                response = await client.call(
                    GROUPS_SERVICE, "LoadGroups", request,
                    timeout=self.settings.search_timeout,
                )
            except Exception:
                break
            if response is None:
                break
            for group in getattr(response, "groups", ()) or ():
                group_id = int(getattr(group, "id", 0) or 0)
                if not group_id:
                    continue
                metadata[group_id] = {
                    "title": str(getattr(group, "title", "") or ""),
                    "nick": safe_nick(_wrapped_text(getattr(group, "nick", ""))),
                    "group_type": int(getattr(group, "groupType", 0) or 0),
                }
        if not metadata:
            return hits
        for hit in hits:
            info = metadata.get(hit.peer_id)
            if info is None or hit.peer_type != 2:
                continue
            kind = "channel" if int(info.get("group_type", 0) or 0) == 1 else "group"
            nick = str(info.get("nick") or "")
            hit.peer_kind = kind
            hit.peer_title = str(info.get("title") or "")
            hit.peer_username = nick
            hit.link = _build_link(
                self.settings, hit.peer_type, hit.peer_id, nick, hit.rid, hit.date,
            )
            content_types = set(hit.types) - {"group", "channel", "bot", "chat"}
            hit.types = frozenset(content_types | {kind})
        return hits
