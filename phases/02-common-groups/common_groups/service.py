"""Bale RPC operations for the profile's native mutual-groups feature."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,64}$")
USERS_SERVICE = "bale.users.v1.Users"
GROUPS_SERVICE = "bale.groups.v1.Groups"
MATCH_EXACT_NICK = "exact_nick"
MATCH_NUMERIC_UNIQUE_PROFILE = "numeric_unique_profile"


class CommonGroupsError(RuntimeError):
    """A lookup could not be completed reliably."""

    def __init__(self, message: str, code: str = "lookup_failed"):
        super().__init__(message)
        self.code = code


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


def _wrapped(value: Any) -> str:
    if value is None:
        return ""
    return str(getattr(value, "value", value) or "")


@dataclass(frozen=True)
class ResolvedProfile:
    """One profile plus how Bale proved its identity in this response."""

    uid: int
    access_hash: int
    method: str


def _peer_hashes(response: Any) -> dict[int, int]:
    return {
        int(getattr(peer, "uid", 0) or 0): int(getattr(peer, "accessHash", 0) or 0)
        for peer in (getattr(response, "userPeers", ()) or ())
        if int(getattr(peer, "uid", 0) or 0)
    }


def _numeric_candidates(response: Any) -> dict[int, int]:
    """Collect every profile Bale returned for one exact numeric query."""
    peers = _peer_hashes(response)
    candidates: dict[int, int] = {}
    for user in getattr(response, "users", ()) or ():
        uid = int(getattr(user, "id", 0) or 0)
        if uid:
            candidates[uid] = int(getattr(user, "accessHash", 0) or 0) or peers.get(uid, 0)
    # SearchContacts can return a valid UserPeer even when the matching User
    # object is missing. A unique peer from this exact numeric query is the most
    # reliable identifier/hash pair Bale supplied. A peer hash of 0 never
    # overwrites a hash that a User object already provided.
    for uid, access_hash in peers.items():
        candidates[uid] = access_hash or candidates.get(uid, 0)
    return candidates


def resolve_profile(response: Any, username: str) -> ResolvedProfile:
    """Resolve exactly one profile, refusing partial or ambiguous matches.

    Normal usernames require an exact ``nick`` match. A phone-number handle can
    never match ``nick`` (Bale returns the account's regular username), so it is
    accepted only when Bale returned exactly one profile for that exact numeric
    query. An empty payload is reported as ``empty_user_lookup`` so the batch
    runner treats it as transient instead of rejecting a valid handle.
    """
    wanted = username.casefold()
    peers = _peer_hashes(response)
    matches: list[tuple[int, int]] = []
    for user in getattr(response, "users", ()) or ():
        nick = _wrapped(getattr(user, "nick", None)).lstrip("@").casefold()
        uid = int(getattr(user, "id", 0) or 0)
        if uid and nick == wanted:
            matches.append((uid, int(getattr(user, "accessHash", 0) or peers.get(uid, 0))))
    unique = list(dict.fromkeys(matches))
    if unique:
        if len(unique) != 1:
            raise CommonGroupsError("Bale returned multiple exact profile matches.", "ambiguous_user")
        uid, access_hash = unique[0]
        if not access_hash:
            raise CommonGroupsError(
                "Bale resolved the profile but did not return an access hash.",
                "missing_access_hash",
            )
        return ResolvedProfile(uid, access_hash, MATCH_EXACT_NICK)

    if is_numeric_identifier(username):
        # Never apply this fallback to normal usernames.
        candidates = _numeric_candidates(response)
        if not candidates:
            # An empty payload cannot be told apart from an unknown number, and
            # Bale's search index returns an empty payload intermittently for
            # valid handles. Keep it transient; the batch runner retries it and
            # never marks the row as a permanent rejection.
            raise CommonGroupsError(
                "Bale returned no profile for this numeric identifier.",
                "empty_user_lookup",
            )
        if len(candidates) > 1:
            raise CommonGroupsError(
                "Bale returned multiple profiles for this numeric identifier.",
                "ambiguous_user",
            )
        uid, access_hash = next(iter(candidates.items()))
        if not access_hash:
            raise CommonGroupsError(
                "Bale resolved the numeric profile but did not return an access hash.",
                "missing_access_hash",
            )
        return ResolvedProfile(uid, access_hash, MATCH_NUMERIC_UNIQUE_PROFILE)

    raise CommonGroupsError("No exact profile username match was returned by Bale.", "user_not_found")


def resolve_user(response: Any, username: str) -> tuple[int, int]:
    """Return ``(uid, access_hash)`` for one resolved profile."""
    profile = resolve_profile(response, username)
    return profile.uid, profile.access_hash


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


async def _load_profiles(client: Any, response: Any, timeout: float) -> Any:
    """Load the User objects behind the peers returned by SearchContacts."""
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


def _merge_profiles(found: Any, loaded: Any) -> Any:
    """Combine the search response with the extra User objects from LoadUsers."""
    return type("ResolvedProfiles", (), {
        "users": list(getattr(found, "users", ()) or ()) + list(getattr(loaded, "users", ()) or ()),
        "userPeers": list(getattr(found, "userPeers", ()) or ()),
    })()


async def find_common_groups(client: Any, username: str, timeout: float = 20.0) -> dict[str, Any]:
    """Resolve one exact identifier and ask Bale for profile mutual groups."""
    from bale import bale_pb2 as pb

    username = normalize_username(username)
    numeric = is_numeric_identifier(username)
    search = pb.SearchContactsRequest()
    search.request = username
    found = await client.call(USERS_SERVICE, "SearchContacts", search, timeout=timeout)
    if found is None:
        raise CommonGroupsError("Bale returned an empty username lookup response.", "empty_user_lookup")

    resolution = None
    failure: CommonGroupsError | None = None
    try:
        resolution = resolve_profile(found, username)
    except CommonGroupsError as exc:
        failure = exc

    # Only a profile whose User object is missing from the search response needs
    # a second RPC. Numeric handles never pay for it once SearchContacts already
    # produced one unambiguous peer: that extra call returned an empty user list
    # intermittently and caused false failures for phone-number handles.
    if resolution is None and failure is not None and failure.code in {"user_not_found", "missing_access_hash"}:
        loaded = await _load_profiles(client, found, timeout)
        if loaded is not None:
            try:
                resolution = resolve_profile(_merge_profiles(found, loaded), username)
            except CommonGroupsError as exc:
                failure = exc
    if resolution is None:
        raise failure

    uid, access_hash = resolution.uid, resolution.access_hash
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
        "identifier_type": "numeric" if numeric else "username",
        "match_method": resolution.method,
        "source": "Bale Groups.GetMutualGroups",
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": len(groups),
        "groups": groups,
    }
