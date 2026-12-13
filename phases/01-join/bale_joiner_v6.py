#!/usr/bin/env python3
"""
Bale Joiner v6 - a small, readable group/channel joiner for Bale
================================================================

Takes one (or more) public username / invite link and joins it with the
logged-in Bale account.  This is the Phase-1 building block of the OSINT
pipeline: get a session into the groups we are allowed to study.

Examples
--------
  python bale_joiner_v6.py --login
  python bale_joiner_v6.py "@example_group"
  python bale_joiner_v6.py "https://ble.ir/join/ExampleCaseToken"
  python bale_joiner_v6.py "@group1" "@group2" --dry-run
  python bale_joiner_v6.py invite:ExampleCaseToken

Design rules
------------
* One explicit CLI target == one explicit join request.  There is no hidden
  mass-join list and no automatic discovery here.
* The destination is resolved and printed *before* joining.
* Membership is verified independently after the join RPC, because bale-sdk
  hides some server errors behind empty protobuf responses.
* Username matches are only accepted when GetFullGroup confirms the exact
  nick.  A fuzzy search hit is never joined silently.
* Invite tokens are case-sensitive and are never lowercased or guessed.
* Tokens, `.env`, logs and state are never written into git (see .gitignore).

Only use this on accounts and groups you own or are authorised to test.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import logging.handlers
import os
import re
import shlex
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
TOKEN_FILE = BASE_DIR / ".bale_token"
RESULTS_FILE = LOG_DIR / "results.jsonl"

__version__ = "6.0.0"

GROUPS_SVC = "bale.groups.v1.Groups"
SEARCH_SVC = "bale.search.v1.Search"

PEER_USER = 1
PEER_GROUP = 2
PUBLIC_HASH = 1  # symbolic access_hash used by Bale for public groups/channels

# Bale's public web hosts.  Invite links look like https://ble.ir/join/<token>
BALE_HOSTS = {
    "ble.ir", "www.ble.ir", "web.ble.ir",
    "bale.ai", "www.bale.ai", "web.bale.ai",
}

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,64}$")
INVITE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{6,256}$")
FLOOD_RE = re.compile(r"flood|rate[\s_-]?limit|too[\s_-]?many|\b429\b|slow[\s_-]?down", re.I)
AUTH_RE = re.compile(
    r"unauthori[sz]ed|unauthenticated|invalid[\s_-]?token|token[\s_-]?(?:expired|invalid)|\b401\b",
    re.I,
)

log = logging.getLogger("bale_joiner_v6")


# --------------------------------------------------------------------------- errors
class JoinerError(RuntimeError):
    """A transport/RPC problem that prevented a reliable answer."""


class AuthError(JoinerError):
    """The session token was rejected or expired."""


class TargetError(JoinerError):
    """The target could not be resolved to a verified destination."""


# --------------------------------------------------------------------------- targets
@dataclass
class Target:
    raw: str
    kind: str          # "username" | "invite"
    value: str         # username (lowercase) or exact invite token

    def describe(self) -> str:
        return f"@{self.value}" if self.kind == "username" else f"invite:{self.value}"


def _username_target(raw: str, name: str) -> Target:
    name = name.strip().lstrip("@")
    if not USERNAME_RE.match(name):
        raise ValueError(f"invalid Bale username: {name!r}")
    return Target(raw=raw, kind="username", value=name.lower())


def parse_target(raw: str) -> Target:
    """Parse a username, a ble.ir profile link, or an invite link.

    Accepted forms
      @name
      name
      https://ble.ir/name
      https://ble.ir/join/TOKEN
      ble.ir/join/TOKEN
      join/TOKEN
      invite:TOKEN       (force invite interpretation)
      username:name      (force username interpretation)

    Invite tokens keep their exact case.  Usernames are case-insensitive.
    """
    text = (raw or "").strip().strip("\"'")
    if not text:
        raise ValueError("empty target")
    low = text.lower()

    if low.startswith("invite:"):
        token = text.split(":", 1)[1].strip()
        if not INVITE_TOKEN_RE.match(token):
            raise ValueError(f"invalid invite token: {token!r}")
        return Target(raw=raw, kind="invite", value=token)

    if low.startswith(("user:", "username:")):
        return _username_target(raw, text.split(":", 1)[1])

    if text.startswith("@"):
        return _username_target(raw, text)

    if low.startswith("join/"):
        token = text.split("/", 1)[1]
        if not INVITE_TOKEN_RE.match(token):
            raise ValueError(f"invalid invite token: {token!r}")
        return Target(raw=raw, kind="invite", value=token)

    candidate = text if "://" in text else "https://" + text
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower()
    if host in BALE_HOSTS:
        parts = [p for p in parsed.path.split("/") if p]
        if not parts:
            raise ValueError(f"Bale link has no username or invite token: {raw!r}")
        if parts[0].lower() == "join":
            if len(parts) < 2:
                raise ValueError(f"invite link has no token: {raw!r}")
            token = parts[1]
            if not INVITE_TOKEN_RE.match(token):
                raise ValueError(f"invalid invite token: {token!r}")
            return Target(raw=raw, kind="invite", value=token)
        return _username_target(raw, parts[0])

    # A bare string is treated as a username.  To force an invite token use
    # the "invite:" prefix (never guess: tokens are case-sensitive).
    return _username_target(raw, text)


# --------------------------------------------------------------------------- model
@dataclass
class Destination:
    id: int
    title: str
    kind: str                  # "group" | "channel"
    members: Optional[int]
    is_member: Optional[bool]
    access_hash: int = 0
    nick: Optional[str] = None
    via: str = ""


@dataclass
class JoinOutcome:
    member: Optional[bool]
    answered: bool


# --------------------------------------------------------------------------- small helpers
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path: Path, obj: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        os.replace(tmp, path)
    except Exception as exc:  # noqa: BLE001 - logging must never break a run
        log.warning("could not write %s: %s", path, exc)


def append_jsonl(path: Path, obj: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
    except Exception as exc:  # noqa: BLE001
        log.warning("could not append %s: %s", path, exc)


def load_env_file(path: Path) -> None:
    """Tiny .env loader; real environment variables always win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def env_num(name: str, default, cast=float):
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return cast(raw)
    except ValueError:
        log.warning("bad value for %s=%r, using %s", name, raw, default)
        return default


def jwt_expiry(token: str) -> Optional[float]:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        exp = claims.get("exp")
        return float(exp) if exp is not None else None
    except Exception:  # noqa: BLE001 - malformed token is handled by the server
        return None


def _opt_value(message: Any, field: str):
    """Return wrapper-field .value if present, else None (safe on all protos)."""
    try:
        if message is not None and message.HasField(field):
            return getattr(message, field).value
    except Exception:  # noqa: BLE001
        pass
    return None


def _chat_kind(group_type: int) -> str:
    # Bale uses groupType=1 for channels in the responses seen so far.
    return "channel" if int(group_type or 0) == 1 else "group"


def _destination_from_group(group: Any, via: str) -> Destination:
    nick = _opt_value(group, "nick")
    return Destination(
        id=int(getattr(group, "id", 0) or 0),
        title=getattr(group, "title", "") or "",
        kind=_chat_kind(getattr(group, "groupType", 0)),
        members=_opt_value(group, "membersCount"),
        is_member=_opt_value(group, "isMember"),
        access_hash=int(getattr(group, "accessHash", 0) or 0),
        nick=(nick.lstrip("@").lower() if isinstance(nick, str) and nick else None),
        via=via,
    )


def _member_of_group(group: Any) -> Optional[bool]:
    member = _opt_value(group, "isMember")
    return bool(member) if member is not None else None


# --------------------------------------------------------------------------- joiner
class Joiner:
    """Resolve -> print -> join -> verify.  Sequential and intentionally small."""

    def __init__(
        self,
        client: Any,
        *,
        timeout: float = 15.0,
        attempts: int = 3,
        dry_run: bool = False,
    ) -> None:
        from bale import bale_pb2 as pb  # imported late so --help works without the SDK

        self.client = client
        self.pb = pb
        self.timeout = timeout
        self.attempts = max(1, int(attempts))
        self.dry_run = dry_run
        self.join_calls = 0

    # ------------------------------------------------------------------ RPC
    async def call(self, service: str, method: str, request: Any):
        """Call an RPC with retries.  Returns (response, empty)."""
        last_error: Optional[BaseException] = None
        for attempt in range(1, self.attempts + 1):
            try:
                log.debug("RPC %s.%s (attempt %d/%d)", service, method, attempt, self.attempts)
                response = await self.client.call(
                    service, method, request, timeout=self.timeout
                )
                empty = response is None or (
                    hasattr(response, "ListFields") and not response.ListFields()
                )
                return response, bool(empty)
            except JoinerError:
                raise
            except (asyncio.TimeoutError, TimeoutError, OSError) as exc:
                last_error = exc
                log.warning("RPC %s.%s failed (%s: %s)", service, method, type(exc).__name__, exc)
            except Exception as exc:  # noqa: BLE001 - transport errors have many shapes
                text = str(exc)
                if AUTH_RE.search(text):
                    raise AuthError(
                        "Bale rejected the session token. Run with --login to get a fresh token."
                    ) from exc
                if FLOOD_RE.search(text):
                    last_error = exc
                    log.warning("RPC %s.%s looks rate-limited: %s", service, method, text)
                else:
                    last_error = exc
                    log.warning("RPC %s.%s failed: %s", service, method, text)
            if attempt < self.attempts:
                await asyncio.sleep(min(2 ** attempt, 10))
        raise JoinerError(
            f"{service}.{method} failed after {self.attempts} attempt(s): "
            f"{type(last_error).__name__ if last_error else 'unknown'}: {last_error}"
        )

    # ------------------------------------------------------------------ resolve
    async def _search(self, username: str, peer_type: Optional[int]):
        pb = self.pb
        request = pb.SearchPeerRequest()
        if peer_type is not None:
            request.query.add().searchPeerTypeCondition.peerType = peer_type
        request.query.add().searchPieceText.query = username.encode("utf-8")
        response, empty = await self.call(SEARCH_SVC, "SearchPeer", request)
        if empty or response is None:
            return [], True

        hashes = {
            int(getattr(gp, "groupId", 0) or 0): int(getattr(gp, "accessHash", 0) or 0)
            for gp in getattr(response, "groupPeers", [])
        }
        candidates = []
        for item in getattr(response, "searchResults", []):
            peer = item.peer
            gid = int(getattr(peer, "id", 0) or 0)
            if not gid:
                continue
            candidates.append(
                {
                    "id": gid,
                    "title": getattr(item, "title", "") or "",
                    "ptype": int(getattr(peer, "type", 0) or 0),
                    "hash": hashes.get(gid, 0),
                }
            )
        return candidates, False

    async def _full_group(self, gid: int, access_hash: int = 0):
        pb = self.pb
        request = pb.GetFullGroupRequest()
        request.peer.groupId = gid
        if access_hash:
            request.peer.accessHash = access_hash
        response, empty = await self.call(GROUPS_SVC, "GetFullGroup", request)
        if empty or response is None or not response.HasField("fullGroup"):
            return None
        return _destination_from_group(response.fullGroup, via="GetFullGroup")

    async def _full_group_any(self, gid: int, known_hash: int = 0) -> Optional[Destination]:
        tried = set()
        for access_hash in (known_hash, PUBLIC_HASH, 0):
            if access_hash in tried:
                continue
            tried.add(access_hash)
            try:
                info = await self._full_group(gid, access_hash)
            except AuthError:
                raise
            except JoinerError as exc:
                log.debug("GetFullGroup(%s, hash=%s) failed: %s", gid, access_hash, exc)
                continue
            if info is not None:
                return info
        return None

    async def resolve_username(self, username: str) -> Destination:
        """Search @name and accept only an exact GetFullGroup nick match."""
        wanted = username.lstrip("@").lower()
        seen: dict[int, dict] = {}
        search_was_empty = False

        # Bale's peerType filter is not a reliable "only groups" filter; the
        # v4 diagnostics saw real groups under 1/3 and without a filter too.
        for peer_type in (PEER_GROUP, 1, 3, None):
            candidates, empty = await self._search(wanted, peer_type)
            search_was_empty = search_was_empty or empty
            for candidate in candidates:
                cid = candidate["id"]
                if cid in seen:
                    continue
                seen[cid] = candidate
                if candidate["ptype"] == PEER_USER:
                    log.debug("skip user/bot candidate id=%s title=%r", cid, candidate["title"])
                    continue

                info = await self._full_group_any(cid, candidate["hash"])
                if info is None:
                    log.info("candidate id=%s %r: GetFullGroup returned no data", cid, candidate["title"])
                    continue
                if info.nick == wanted:
                    info.via = f"search(peerType={peer_type}) + GetFullGroup nick"
                    return info
                if info.nick:
                    log.info(
                        "skip candidate id=%s %r: nick=%r is not @%s",
                        cid, candidate["title"], info.nick, wanted,
                    )

        if not seen and search_was_empty:
            raise TargetError(
                f"could not resolve @{wanted}: Bale returned empty search responses. "
                "This can be a hidden server error/rate limit, not proof that the group is missing."
            )
        raise TargetError(
            f"could not confirm @{wanted}: no search hit passed the exact GetFullGroup nick check."
        )

    async def preview_invite(self, token: str) -> Destination:
        pb = self.pb
        request = pb.GetGroupPreviewRequest()
        request.token = token
        response, empty = await self.call(GROUPS_SVC, "GetGroupPreview", request)
        if empty or response is None or not response.HasField("group"):
            raise TargetError(
                "invite preview returned no destination. The token may be invalid/expired, "
                "or Bale may have hidden a server error behind an empty response."
            )
        destination = _destination_from_group(response.group, via="invite preview")
        if not destination.id:
            raise TargetError("invite preview returned a destination without an id")
        return destination

    async def resolve(self, target: Target) -> Destination:
        if target.kind == "invite":
            return await self.preview_invite(target.value)
        return await self.resolve_username(target.value)

    # ------------------------------------------------------------------ join
    async def _verify_public(self, destination: Destination) -> Optional[bool]:
        info = await self._full_group_any(destination.id, destination.access_hash)
        if info is not None and info.is_member is not None:
            return info.is_member
        return None

    async def _join_public(self, destination: Destination) -> JoinOutcome:
        pb = self.pb
        request = pb.JoinPublicGroupRequest()
        request.peer.type = PEER_GROUP
        request.peer.id = destination.id

        answered = False
        try:
            self.join_calls += 1
            response, empty = await self.call(GROUPS_SVC, "JoinPublicGroup", request)
            if not empty and response is not None and response.HasField("group"):
                answered = True
                if _member_of_group(response.group) is True:
                    return JoinOutcome(member=True, answered=True)
        except AuthError:
            raise
        except JoinerError as exc:
            log.warning("join RPC failed (%s); verifying membership anyway", exc)

        member = await self._verify_public(destination)
        return JoinOutcome(member=member, answered=answered or member is not None)

    async def _verify_invite(self, token: str) -> Optional[bool]:
        pb = self.pb
        request = pb.GetGroupPreviewRequest()
        request.token = token
        try:
            response, empty = await self.call(GROUPS_SVC, "GetGroupPreview", request)
        except AuthError:
            raise
        except JoinerError as exc:
            log.warning("invite membership check failed: %s", exc)
            return None
        if empty or response is None or not response.HasField("group"):
            return None
        return _member_of_group(response.group)

    async def _join_invite(self, token: str) -> JoinOutcome:
        pb = self.pb
        request = pb.JoinGroupRequest()
        request.token = token

        answered = False
        try:
            self.join_calls += 1
            response, empty = await self.call(GROUPS_SVC, "JoinGroup", request)
            if not empty and response is not None and response.HasField("group"):
                answered = True
                if _member_of_group(response.group) is True:
                    return JoinOutcome(member=True, answered=True)
        except AuthError:
            raise
        except JoinerError as exc:
            log.warning("invite join RPC failed (%s); verifying membership anyway", exc)

        member = await self._verify_invite(token)
        return JoinOutcome(member=member, answered=answered or member is not None)

    # ------------------------------------------------------------------ one target
    def _result(
        self,
        target: Target,
        status: str,
        detail: str,
        destination: Optional[Destination] = None,
        elapsed: float = 0.0,
    ) -> dict:
        record = {
            "time": now_iso(),
            "target": target.raw,
            "kind": target.kind,
            "status": status,
            "detail": detail,
            "elapsed_s": round(elapsed, 2),
        }
        if destination is not None:
            record.update(
                {
                    "id": destination.id,
                    "title": destination.title,
                    "destination_kind": destination.kind,
                    "members": destination.members,
                    "via": destination.via,
                }
            )
        append_jsonl(RESULTS_FILE, record)
        log.info(
            "RESULT %-40s %-18s %s%s",
            target.raw,
            status,
            detail,
            f" | {destination.title!r}" if destination and destination.title else "",
        )
        return record

    async def join_target(self, target: Target) -> dict:
        started = time.monotonic()
        try:
            destination = await self.resolve(target)
        except TargetError as exc:
            return self._result(target, "NOT_FOUND", str(exc), elapsed=time.monotonic() - started)
        except JoinerError as exc:
            return self._result(target, "ERROR", str(exc), elapsed=time.monotonic() - started)

        log.info(
            "DESTINATION id=%s title=%r kind=%s members=%s via=%s",
            destination.id,
            destination.title,
            destination.kind,
            destination.members,
            destination.via,
        )

        if destination.is_member:
            return self._result(
                target, "ALREADY_MEMBER", "account is already a member",
                destination, time.monotonic() - started,
            )

        if self.dry_run:
            return self._result(
                target, "DRY_RUN", "resolved only; no join request was sent",
                destination, time.monotonic() - started,
            )

        try:
            if target.kind == "invite":
                outcome = await self._join_invite(target.value)
            else:
                outcome = await self._join_public(destination)
        except JoinerError as exc:
            return self._result(target, "ERROR", str(exc), destination, time.monotonic() - started)

        elapsed = time.monotonic() - started
        if outcome.member is True:
            return self._result(target, "JOINED", "membership verified", destination, elapsed)
        if outcome.member is False:
            return self._result(
                target, "JOIN_NOT_CONFIRMED",
                "join answered but isMember=false (admin approval or restriction?)",
                destination, elapsed,
            )
        if outcome.answered:
            return self._result(
                target, "JOINED_UNVERIFIED",
                "join call answered, but membership could not be independently checked",
                destination, elapsed,
            )
        return self._result(
            target, "UNCERTAIN",
            "join was not confirmed; Bale may have returned a hidden server error",
            destination, elapsed,
        )


# --------------------------------------------------------------------------- session
def save_token(token: str) -> None:
    if TOKEN_FILE.exists():
        backup = TOKEN_FILE.with_name(f"{TOKEN_FILE.name}.bak-{int(time.time())}")
        try:
            os.replace(TOKEN_FILE, backup)
            log.warning("old token moved to %s", backup.name)
        except OSError as exc:
            log.warning("could not back up old token: %s", exc)
    TOKEN_FILE.write_text(token, encoding="utf-8")
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except OSError:
        pass


def do_login(phone: Optional[str], save: bool = True) -> str:
    from bale import auth

    if not phone:
        phone = input("Phone (international, e.g. 989120000000): ")
    digits = re.sub(r"\D", "", phone or "")
    if not digits:
        raise JoinerError("invalid phone number")

    result = auth.login(int(digits), lambda: input("SMS code: ").strip())
    if save:
        save_token(result.access_token)
        log.info("login OK user_id=%s; token saved to %s", result.user_id, TOKEN_FILE.name)
    else:
        log.warning("login OK (--no-save): token kept in memory only")
    return result.access_token


def pick_token(args: argparse.Namespace) -> Optional[str]:
    candidates = [
        ("--token", (args.token or "").strip()),
        ("BALE_TOKEN", os.getenv("BALE_TOKEN", "").strip()),
        (TOKEN_FILE.name, TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.exists() else ""),
    ]
    for source, token in candidates:
        if not token:
            continue
        expiry = jwt_expiry(token)
        if expiry is not None:
            remaining = expiry - time.time()
            if remaining <= 0:
                log.warning("token from %s looks expired (%.1f h ago); trying anyway", source, -remaining / 3600)
            else:
                log.info("token from %s; valid for about %.1f day(s)", source, remaining / 86400)
        return token
    return None


# --------------------------------------------------------------------------- run
async def run(args: argparse.Namespace, token: str, targets: list[Target]) -> dict:
    from bale import BaleClient

    started = now_iso()
    client = BaleClient(token)
    log.info("connecting to Bale ...")
    await client.connect()
    log.info("connected")
    try:
        joiner = Joiner(
            client,
            timeout=args.timeout,
            attempts=args.attempts,
            dry_run=args.dry_run,
        )
        results = []
        for index, target in enumerate(targets):
            if index and args.delay > 0:
                log.info("waiting %.1fs before the next target", args.delay)
                await asyncio.sleep(args.delay)
            results.append(await joiner.join_target(target))
    finally:
        try:
            await client.close()
        except Exception as exc:  # noqa: BLE001
            log.debug("close failed: %s", exc)

    counts: dict[str, int] = {}
    for record in results:
        counts[record["status"]] = counts.get(record["status"], 0) + 1
    summary = {
        "started": started,
        "finished": now_iso(),
        "dry_run": bool(args.dry_run),
        "counts": counts,
        "results": results,
    }
    write_json(args.json_out, summary)
    log.info("summary: %s", counts)
    log.info("full result written to %s", args.json_out)
    return summary


def setup_logging(verbose: bool = False) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    level = logging.DEBUG if verbose else logging.INFO
    formatter = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", "%H:%M:%S")

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level)

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(level)
    console.setFormatter(formatter)
    root.addHandler(console)

    file_handler = logging.handlers.RotatingFileHandler(
        LOG_DIR / "joiner.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", "%Y-%m-%d %H:%M:%S")
    )
    root.addHandler(file_handler)

    for noisy in ("bale", "websockets"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Join Bale groups/channels by @username or invite link.",
        epilog='Example: python bale_joiner_v6.py "@example_group"',
    )
    parser.add_argument("targets", nargs="*", help="@username, ble.ir/name, ble.ir/join/TOKEN, or invite:TOKEN")
    parser.add_argument("--login", action="store_true", help="login with phone + SMS code and save the token")
    parser.add_argument("--phone", help="phone number for --login (international form)")
    parser.add_argument("--no-save", action="store_true", help="with --login: keep the token in memory only")
    parser.add_argument("--token", help="access token (default: BALE_TOKEN or .bale_token)")
    parser.add_argument("--dry-run", action="store_true", help="resolve and print the destination; never join")
    parser.add_argument("--timeout", type=float, default=env_num("RPC_TIMEOUT", 15.0), help="per-RPC timeout in seconds")
    parser.add_argument("--attempts", type=int, default=env_num("RPC_ATTEMPTS", 3, int), help="RPC attempts per call")
    parser.add_argument("--delay", type=float, default=env_num("JOIN_DELAY", 2.0), help="delay between targets in seconds")
    parser.add_argument("--json-out", default=str(LOG_DIR / "last_run.json"), help="summary JSON path")
    parser.add_argument("--verbose", action="store_true", help="debug logging")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    load_env_file(BASE_DIR / ".env")
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(args.verbose)

    try:
        import bale  # noqa: F401
    except ImportError:
        log.error("bale-sdk is not installed. Run: python -m pip install -r requirements.txt")
        return 2

    raw_targets = list(args.targets)
    if not raw_targets:
        env_targets = os.getenv("TARGETS", "").strip()
        if env_targets:
            raw_targets = shlex.split(env_targets)

    if args.login:
        try:
            token = do_login(args.phone, save=not args.no_save)
        except JoinerError as exc:
            log.error("%s", exc)
            return 2
        except (EOFError, KeyboardInterrupt):
            log.error("login cancelled")
            return 130
    else:
        token = ""

    if not raw_targets:
        parser.error(
            "no target given (positional target, TARGETS in .env, or --login alone). "
            'In PowerShell, quote targets starting with @: "@example_group"'
        )
    if not token:
        token = pick_token(args) or ""
    if not token:
        log.error("no Bale token found. Run: python bale_joiner_v6.py --login")
        return 2

    try:
        targets = [parse_target(item) for item in raw_targets]
    except ValueError as exc:
        log.error("invalid target: %s", exc)
        return 2

    log.info("targets: %s", ", ".join(t.describe() for t in targets))
    try:
        summary = asyncio.run(run(args, token, targets))
    except KeyboardInterrupt:
        log.warning("interrupted by user")
        return 130
    except Exception as exc:  # noqa: BLE001
        log.error("run failed: %s: %s", type(exc).__name__, exc, exc_info=args.verbose)
        return 1

    bad = {
        status for status in summary.get("counts", {})
        if status not in {"JOINED", "ALREADY_MEMBER", "DRY_RUN"}
    }
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
