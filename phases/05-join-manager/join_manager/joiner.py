"""Verified join flow for one group and one session.

This is the Phase 01 join logic (resolve with an exact nickname check, join the
public group, then verify membership independently) adapted into Phase 05 so the
manager can call it per task without touching Phase 01's CLI state. Phase 05 is
still independently runnable and uses the same verified RPC sequence.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any

from .models import GroupTask, JoinResult

GROUPS_SVC = "bale.groups.v1.Groups"
USERS_SVC = "bale.users.v1.Users"
PEER_GROUP = 2

_AUTH_RE = re.compile(
    r"unauthenticated|unauthorized|permission[\s_-]?denied|auth(?:entication)?[\s_-]?error|invalid[\s_-]?token|\b401\b",
    re.I,
)
_FLOOD_RE = re.compile(r"flood|rate[\s_-]?limit|too[\s_-]?many|\b429\b|slow[\s_-]?down", re.I)
_RETRY_AFTER_RE = re.compile(r"(?:retry|wait|after)[^\d]{0,12}(\d{1,5})", re.I)


class JoinError(RuntimeError):
    """Base error for the join flow."""

    code = "join_error"
    retryable = False

    def __init__(self, message: str, *, retry_after: float = 0.0) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class AuthError(JoinError):
    code = "auth_error"


class TransportError(JoinError):
    code = "transport_error"
    retryable = True


class RateLimitError(JoinError):
    code = "rate_limited"
    retryable = True


class TargetError(JoinError):
    code = "target_error"


@dataclass(frozen=True)
class Destination:
    id: int
    title: str
    username: str | None
    access_hash: int
    is_member: bool | None
    kind: str = "group"
    members: int | None = None


def _wrapped(value: Any) -> Any:
    return getattr(value, "value", value) if value is not None else None


def _retry_after(exc: BaseException) -> float:
    match = _RETRY_AFTER_RE.search(str(exc))
    if match:
        try:
            return float(match.group(1))
        except (TypeError, ValueError):
            return 0.0
    return 0.0


async def _call(client: Any, service: str, method: str, request: Any, timeout: float) -> Any:
    """Call one RPC and classify transport/auth/rate-limit failures."""
    try:
        return await client.call(service, method, request, timeout=timeout)
    except JoinError:
        raise
    except (asyncio.TimeoutError, TimeoutError, OSError) as exc:
        raise TransportError(f"{method} transport failure: {type(exc).__name__}") from exc
    except Exception as exc:  # noqa: BLE001 - the SDK raises many shapes
        text = str(exc)
        if _AUTH_RE.search(text):
            raise AuthError(f"{method} rejected the session") from exc
        if _FLOOD_RE.search(text):
            raise RateLimitError(f"{method} was rate-limited", retry_after=_retry_after(exc)) from exc
        raise TransportError(f"{method} failed: {type(exc).__name__}") from exc


async def _search_contacts(client: Any, username: str, timeout: float) -> list[dict[str, Any]]:
    from bale import bale_pb2 as pb

    request = pb.SearchContactsRequest()
    request.request = username
    response = await _call(client, USERS_SVC, "SearchContacts", request, timeout)
    if response is None:
        return []
    candidates: list[dict[str, Any]] = []
    for user in getattr(response, "users", ()) or ():
        uid = int(getattr(user, "id", 0) or 0)
        if uid:
            candidates.append({
                "id": uid,
                "access_hash": int(getattr(user, "accessHash", 0) or 0),
                "nick": str(getattr(getattr(user, "nick", None), "value", "") or "").lstrip("@").casefold(),
            })
    for peer in getattr(response, "userPeers", ()) or ():
        uid = int(getattr(peer, "uid", 0) or 0)
        if uid and not any(item["id"] == uid for item in candidates):
            candidates.append({
                "id": uid,
                "access_hash": int(getattr(peer, "accessHash", 0) or 0),
                "nick": "",
            })
    return candidates


async def _full_group(client: Any, group_id: int, access_hash: int, timeout: float) -> Destination | None:
    from bale import bale_pb2 as pb

    full = None
    tried: set[int] = set()
    for candidate in (int(access_hash or 0), 1, 0):
        if candidate in tried:
            continue
        tried.add(candidate)
        request = pb.GetFullGroupRequest()
        request.peer.groupId = int(group_id)
        if candidate:
            request.peer.accessHash = candidate
        response = await _call(client, GROUPS_SVC, "GetFullGroup", request, timeout)
        if response is not None and getattr(response, "HasField", lambda _name: False)("fullGroup"):
            full = response.fullGroup
            break
    if full is None:
        return None
    group_id = int(getattr(full, "id", 0) or 0) or int(group_id)
    nick = str(getattr(getattr(full, "nick", None), "value", "") or "").lstrip("@").casefold()
    group_type = int(getattr(full, "groupType", 0) or 0)
    is_member = _wrapped(getattr(full, "isMember", None))
    return Destination(
        id=group_id,
        title=str(getattr(full, "title", "") or ""),
        username=nick or None,
        access_hash=int(getattr(full, "accessHash", 0) or 0) or int(access_hash or 0),
        is_member=bool(is_member) if is_member is not None else None,
        kind="channel" if group_type == 1 else "group",
        members=_wrapped(getattr(full, "membersCount", None)),
    )


async def resolve_group(client: Any, task: GroupTask, timeout: float) -> Destination:
    """Resolve one assigned group; public usernames require an exact nick match."""
    if task.username:
        wanted = task.username.casefold()
        candidates = await _search_contacts(client, task.username, timeout)
        if not candidates:
            raise TargetError("the group username could not be found")
        exact = [item for item in candidates if item["nick"] == wanted]
        pool = exact or candidates
        for candidate in pool[:5]:
            destination = await _full_group(client, candidate["id"], candidate["access_hash"], timeout)
            if destination is None:
                continue
            if destination.username == wanted:
                return destination
        raise TargetError("no candidate matched the exact group nickname")
    if task.group_id:
        destination = await _full_group(client, task.group_id, task.access_hash, timeout)
        if destination is None:
            raise TargetError("the group could not be resolved")
        return destination
    raise TargetError("the assignment has neither a group id nor a username")


async def join_group(
    client: Any,
    task: GroupTask,
    *,
    timeout: float = 20.0,
    dry_run: bool = False,
) -> JoinResult:
    """Resolve, join (unless already a member) and verify one assignment."""
    from bale import bale_pb2 as pb

    try:
        destination = await resolve_group(client, task, timeout)
    except RateLimitError as exc:
        return JoinResult("RATE_LIMITED", str(exc), retryable=True,
                          retry_after=exc.retry_after, group_id=task.group_id)
    except AuthError as exc:
        return JoinResult("AUTH_ERROR", str(exc), group_id=task.group_id)
    except TransportError as exc:
        return JoinResult("TRANSIENT", str(exc), retryable=True, group_id=task.group_id)
    except TargetError as exc:
        return JoinResult("NOT_FOUND", str(exc), group_id=task.group_id)

    if dry_run:
        return JoinResult("DRY_RUN", "join was not sent", group_id=destination.id,
                          title=destination.title, joined_username=destination.username)
    if destination.is_member is True:
        return JoinResult("ALREADY_MEMBER", "the session is already a member",
                          group_id=destination.id, title=destination.title,
                          joined_username=destination.username)

    joined_username = destination.username or task.username
    if not joined_username:
        return JoinResult(
            "INVITE_REQUIRED",
            "this private group has no public username or invite token in the plan",
            group_id=destination.id, title=destination.title,
        )

    request = pb.JoinPublicGroupRequest()
    request.peer.type = PEER_GROUP
    request.peer.id = destination.id

    answered = False
    try:
        response = await _call(client, GROUPS_SVC, "JoinPublicGroup", request, timeout)
        if response is not None and getattr(response, "HasField", lambda _name: False)("group"):
            answered = True
            if _wrapped(getattr(response.group, "isMember", None)) is True:
                return JoinResult("JOINED", "join confirmed by the response",
                                  group_id=destination.id, title=destination.title,
                                  joined_username=joined_username)
    except RateLimitError as exc:
        return JoinResult("RATE_LIMITED", str(exc), retryable=True,
                          retry_after=exc.retry_after, group_id=destination.id)
    except AuthError as exc:
        return JoinResult("AUTH_ERROR", str(exc), group_id=destination.id)
    except TransportError as exc:
        return JoinResult("TRANSIENT", str(exc), retryable=True, group_id=destination.id)
    except JoinError as exc:
        return JoinResult("JOIN_NOT_CONFIRMED", str(exc), group_id=destination.id,
                          title=destination.title)

    try:
        verified = await _full_group(client, destination.id, destination.access_hash, timeout)
    except RateLimitError as exc:
        return JoinResult("UNCERTAIN", "join sent but verification was rate-limited",
                          retryable=True, retry_after=exc.retry_after,
                          group_id=destination.id, title=destination.title)
    except (AuthError, TransportError):
        return JoinResult("UNCERTAIN", "join sent but verification failed",
                          retryable=True, group_id=destination.id, title=destination.title)

    if verified is not None and verified.is_member is True:
        return JoinResult("JOINED", "membership verified independently",
                          group_id=destination.id, title=destination.title,
                          joined_username=joined_username)
    if verified is not None and verified.is_member is False:
        return JoinResult(
            "JOIN_NOT_CONFIRMED",
            "join answered but the account is not a member (approval or restriction?)",
            group_id=destination.id, title=destination.title,
        )
    return JoinResult("UNCERTAIN", "join state could not be verified", retryable=True,
                      group_id=destination.id, title=destination.title,
                      joined_username=joined_username)
