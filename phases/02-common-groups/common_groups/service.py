"""Bale RPC operations for the profile's native mutual-groups feature."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,64}$")
USERS_SERVICE = "bale.users.v1.Users"
GROUPS_SERVICE = "bale.groups.v1.Groups"


class CommonGroupsError(RuntimeError):
    """A lookup could not be completed reliably."""

    def __init__(self, message: str, code: str = "lookup_failed"):
        super().__init__(message)
        self.code = code


def normalize_username(value: str) -> str:
    username = (value or "").strip()
    if username.startswith("@"):
        username = username[1:]
    if not USERNAME_RE.fullmatch(username):
        raise ValueError("Invalid Bale username. Expected @username.")
    return username


def _wrapped(value: Any) -> str:
    if value is None:
        return ""
    return str(getattr(value, "value", value) or "")


def resolve_user(response: Any, username: str) -> tuple[int, int]:
    wanted = username.casefold()
    peers = {
        int(getattr(peer, "uid", 0) or 0): int(getattr(peer, "accessHash", 0) or 0)
        for peer in (getattr(response, "userPeers", ()) or ())
        if int(getattr(peer, "uid", 0) or 0)
    }
    matches: list[tuple[int, int]] = []
    for user in getattr(response, "users", ()) or ():
        nick = _wrapped(getattr(user, "nick", None)).lstrip("@").casefold()
        uid = int(getattr(user, "id", 0) or 0)
        if uid and nick == wanted:
            matches.append((uid, int(getattr(user, "accessHash", 0) or peers.get(uid, 0))))
    unique = list(dict.fromkeys(matches))
    if not unique:
        raise CommonGroupsError("No exact profile username match was returned by Bale.", "user_not_found")
    if len(unique) != 1:
        raise CommonGroupsError("Bale returned multiple exact profile matches.", "ambiguous_user")
    return unique[0]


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
            # Bale's returned nickname is preserved, but no URL is inferred
            # until the platform's public-link convention is independently verified.
            "public_link": None,
            "is_member": _optional_wrapper(getattr(group, "isMember", None)) if group else None,
            "members_count": _optional_wrapper(getattr(group, "membersCount", None)) if group else None,
            "group_type": getattr(group, "groupType", None) if group else None,
            "owner_uid": _optional_wrapper(getattr(group, "ownerUid", None)) if group else None,
            "is_hidden": _optional_wrapper(getattr(group, "isHidden", None)) if group else None,
            "can_send_message": _optional_wrapper(getattr(group, "canSendMessage", None)) if group else None,
            "is_suspended": _optional_wrapper(getattr(group, "isSuspend", None)) if group else None,
            "discussion_group_enabled": _optional_wrapper(getattr(group, "discussionGroupEnabled", None)) if group else None,
            "linked_group_id": _optional_wrapper(getattr(group, "linkedGroupPeerId", None)) if group else None,
            "access_hash": int(getattr(peer, "accessHash", 0) or 0) or None,
        })
    return groups


def _optional_wrapper(value: Any) -> Any:
    """Return a protobuf wrapper value, preserving absent fields as None."""
    if value is None:
        return None
    return getattr(value, "value", value)


async def find_common_groups(client: Any, username: str, timeout: float = 20.0) -> dict[str, Any]:
    """Resolve one exact username and ask Bale for profile mutual groups."""
    from bale import bale_pb2 as pb

    username = normalize_username(username)
    search = pb.SearchContactsRequest()
    search.request = username
    found = await client.call(USERS_SERVICE, "SearchContacts", search, timeout=timeout)
    if found is None:
        raise CommonGroupsError("Bale returned an empty username lookup response.", "empty_user_lookup")

    profile_response = found
    exact_in_search = any(
        _wrapped(getattr(user, "nick", None)).lstrip("@").casefold() == username.casefold()
        for user in (getattr(found, "users", ()) or ())
    )
    if not exact_in_search:
        peers = list(getattr(found, "userPeers", ()) or ())
        if peers:
            request = pb.LoadUsersRequest()
            for peer in peers:
                item = request.peers.add()
                item.uid = int(getattr(peer, "uid", 0) or 0)
                item.accessHash = int(getattr(peer, "accessHash", 0) or 0)
            loaded = await client.call(USERS_SERVICE, "LoadUsers", request, timeout=timeout)
            if loaded is not None:
                profile_response = type("ResolvedProfiles", (), {
                    "users": list(getattr(found, "users", ()) or ()) + list(getattr(loaded, "users", ()) or ()),
                    "userPeers": peers,
                })()
    uid, access_hash = resolve_user(profile_response, username)

    mutual_request = pb.GetMutualGroupsRequest()
    mutual_request.peer.uid = uid
    mutual_request.peer.accessHash = access_hash
    mutual = await client.call(GROUPS_SERVICE, "GetMutualGroups", mutual_request, timeout=timeout)
    if mutual is None:
        raise CommonGroupsError("Bale returned an empty mutual-groups response.", "empty_mutual_groups")

    load_request = pb.LoadGroupsRequest()
    for peer in getattr(mutual, "groups", ()) or ():
        item = load_request.peers.add()
        item.groupId = int(getattr(peer, "groupId", 0) or 0)
        item.accessHash = int(getattr(peer, "accessHash", 0) or 0)
    details = None
    if len(load_request.peers):
        details = await client.call(GROUPS_SERVICE, "LoadGroups", load_request, timeout=timeout)

    groups = groups_from_response(mutual, details)
    return {
        "target": f"@{username}",
        "source": "Bale Groups.GetMutualGroups",
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": len(groups),
        "groups": groups,
    }
