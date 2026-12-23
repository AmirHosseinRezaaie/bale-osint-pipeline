#!/usr/bin/env python3
"""
Bale Joiner - a small, readable group/channel joiner for Bale
============================================================

Takes one (or more) public username / invite link and joins it with the
logged-in Bale account.  This is the Phase-1 building block of the OSINT
pipeline: get a session into the groups we are allowed to study.

Examples
--------
  python bale_joiner.py --login
  python bale_joiner.py "@example_group"
  python bale_joiner.py "https://ble.ir/join/ExampleCaseToken"
  python bale_joiner.py "@group1" "@group2" --dry-run
  python bale_joiner.py invite:ExampleCaseToken

Design rules
------------
* One explicit CLI target == one explicit join request.  There is no hidden
  mass-join list and no automatic discovery here.
* The destination is resolved and printed *before* joining when Bale exposes it.
  An explicit invite token is still submitted to JoinGroup if Bale hides the
  preview; membership is verified independently afterward.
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
import csv
import hashlib
import json
import logging
import logging.handlers
import os
import re
import shutil
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
TOKEN_FILE = BASE_DIR / ".bale_token"
RESULTS_FILE = LOG_DIR / "results.jsonl"

# Current Bale web client build, observed on web.bale.ai on 2026-12-24.
# bale-sdk 0.1.1 still sends 155103 and Bale rejects that build during phone
# login with an "update Bale" message instead of sending the SMS code.
BALE_WEB_APP_VERSION = "199482"

CHROME_LOGIN_URL = "https://web.bale.ai/"

GROUPS_SVC = "bale.groups.v1.Groups"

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
TRANSIENT_RE = re.compile(
    r"unavailable|deadline exceeded|temporarily unavailable|connection (?:reset|closed|aborted|refused)|"
    r"network is unreachable|transport is closing|socket|\beof\b|try again",
    re.I,
)
AUTH_RE = re.compile(
    r"unauthori[sz]ed|unauthenticated|invalid[\s_-]?token|token[\s_-]?(?:expired|invalid)|\b401\b",
    re.I,
)

log = logging.getLogger("bale_joiner")


# --------------------------------------------------------------------------- errors
class JoinerError(RuntimeError):
    """A transport/RPC problem that prevented a reliable answer."""


class AuthError(JoinerError):
    """The session token was rejected or expired."""


class TransportError(JoinerError):
    """A transient RPC/connection failure that should be retried by the queue."""


class TargetError(JoinerError):
    """The target could not be resolved to a verified destination."""


class ResolutionUncertainError(TargetError):
    """The resolver could not obtain a usable answer from Bale."""


class RateLimitError(JoinerError):
    """Bale asked the client to slow down."""

    def __init__(self, message: str, retry_after: Optional[float] = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


# --------------------------------------------------------------------------- targets
@dataclass
class Target:
    raw: str
    kind: str          # "username" | "invite"
    value: str         # username (lowercase) or exact invite token

    def describe(self) -> str:
        if self.kind == "username":
            return f"@{self.value}"
        digest = hashlib.sha256(self.value.encode("utf-8")).hexdigest()[:8]
        return f"invite:[redacted]#{digest}"


@dataclass
class InputTarget:
    row: int
    raw: str
    target: Optional[Target] = None
    error: Optional[str] = None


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
    previewed: bool = True


@dataclass
class JoinOutcome:
    member: Optional[bool]
    answered: bool


# --------------------------------------------------------------------------- small helpers
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path: Path | str, obj: Any) -> None:
    path = Path(path)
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


def write_failed_report(path: Path, records: list[dict]) -> None:
    """Write a private, Excel-friendly CSV containing failed targets and reasons."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ("row", "target", "status", "reason", "title", "destination_kind", "time")
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


def write_retry_input(path: Path, suffix: str, targets: list[str]) -> None:
    """Write retry targets in the same file format as the original input."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if suffix == ".txt":
        path.write_text("".join(f"{target}\n" for target in targets), encoding="utf-8")
    elif suffix == ".csv":
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["url"])
            writer.writerows([[target] for target in targets])
    elif suffix == ".xlsx":
        from openpyxl import Workbook

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Targets"
        sheet.append(["url"])
        for target in targets:
            sheet.append([target])
        workbook.save(path)
        workbook.close()
    elif suffix == ".json":
        path.write_text(json.dumps({"targets": targets}, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        raise ValueError(f"unsupported retry input format {suffix!r}")


def build_failure_exports(
    entries: list[InputTarget], results: list[dict], checkpoint: Optional[dict]
) -> tuple[list[dict], list[str]]:
    """Combine this run with checkpoint outcomes and retain original input strings."""
    successful = {"JOINED", "ALREADY_MEMBER", "DRY_RUN", "DUPLICATE"}
    processed = dict((checkpoint or {}).get("processed", {}))
    invalid_by_row: dict[int, dict] = {}
    for record in results:
        if record.get("status") == "INVALID_INPUT":
            invalid_by_row[int(record.get("row", 0))] = record
        elif record.get("target_sha256") and record.get("status") != "DUPLICATE":
            processed[record["target_sha256"]] = record

    report: list[dict] = []
    retry_targets: list[str] = []
    exported: set[str] = set()
    for entry in entries:
        if entry.target is None:
            invalid = invalid_by_row.get(entry.row)
            if invalid:
                report.append({
                    "row": entry.row,
                    "target": safe_input_label(entry.raw),
                    "status": "INVALID_INPUT",
                    "reason": invalid.get("detail", "invalid target"),
                    "title": "",
                    "destination_kind": "",
                    "time": invalid.get("time", ""),
                })
            continue

        fingerprint = target_fingerprint(entry.target)
        if fingerprint in exported:
            continue
        exported.add(fingerprint)
        outcome = processed.get(fingerprint)
        if not outcome or outcome.get("status") in successful:
            continue
        status = str(outcome.get("status", "ERROR"))
        report.append({
            "row": entry.row,
            # Invite tokens stay redacted in the reason report; the private retry
            # input below preserves the exact original string for re-use.
            "target": safe_target_label(entry.target),
            "status": status,
            "reason": outcome.get("detail", "no reason was recorded"),
            "title": outcome.get("title", ""),
            "destination_kind": outcome.get("destination_kind", ""),
            "time": outcome.get("time", ""),
        })
        retry_targets.append(entry.raw)
    return report, retry_targets


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _cell_text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def safe_parse_error(raw: str, error: BaseException) -> str:
    message = str(error).replace(raw, "[redacted input]")
    if "invite" in raw.lower() or "/join/" in raw.lower() or "join/" in raw.lower():
        message = re.sub(r"invalid invite token: ['\"][^'\"]*['\"]", "invalid invite token: '[redacted]'", message, flags=re.I)
    return message


def safe_input_label(raw: str) -> str:
    """Keep invalid input identifiable without exposing an invite token."""
    value = (raw or "").strip()
    if value.lower().startswith("invite:"):
        return "invite:[redacted]"
    if value.lower().startswith("join/"):
        return "join/[redacted]"
    return re.sub(r"(?i)(/join/)[^/?#]+", r"\1[redacted]", value)


def _records_from_rows(rows: list[list[Any]]) -> list[tuple[int, str]]:
    """Extract a link column from tabular rows; fall back to column one."""
    if not rows:
        return []
    header = [_cell_text(value).lower() for value in rows[0]]
    aliases = {"url", "link", "target", "username", "invite", "لینک", "نشانی", "هدف"}
    column = next((index for index, name in enumerate(header) if name in aliases), 0)
    start = 1 if any(name in aliases for name in header) else 0
    result: list[tuple[int, str]] = []
    for row_index, row in enumerate(rows[start:], start=start + 1):
        if column >= len(row):
            continue
        value = _cell_text(row[column])
        if value and not value.startswith("#"):
            result.append((row_index, value))
    return result


def load_input_targets(path: Path) -> list[InputTarget]:
    """Read TXT, CSV, XLSX or JSON input and retain row-level parse errors."""
    if not path.is_file():
        raise ValueError(f"input file does not exist: {path}")
    suffix = path.suffix.lower()
    records: list[tuple[int, str]] = []
    if suffix == ".txt":
        for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            value = line.strip()
            if value and not value.startswith("#"):
                records.append((line_no, value))
    elif suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            sample = handle.read(8192)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            records = _records_from_rows(list(csv.reader(handle, dialect)))
    elif suffix == ".xlsx":
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise ValueError("XLSX support requires openpyxl; run pip install -r requirements.txt") from exc
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            sheet = workbook.active
            records = _records_from_rows([list(row) for row in sheet.iter_rows(values_only=True)])
        finally:
            workbook.close()
    elif suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        values = payload.get("targets", []) if isinstance(payload, dict) else payload
        if not isinstance(values, list):
            raise ValueError("JSON input must be a list or an object with a 'targets' list")
        for row_no, item in enumerate(values, 1):
            if isinstance(item, str):
                value = item.strip()
            elif isinstance(item, dict):
                value = next((_cell_text(item.get(key)) for key in ("url", "link", "target") if item.get(key)), "")
            else:
                value = ""
            if value and not value.startswith("#"):
                records.append((row_no, value))
    else:
        raise ValueError(f"unsupported input format {suffix!r}; use .txt, .csv, .xlsx or .json")

    result: list[InputTarget] = []
    for row_no, raw in records:
        try:
            result.append(InputTarget(row=row_no, raw=raw, target=parse_target(raw)))
        except ValueError as exc:
            safe_error = safe_parse_error(raw, exc)
            result.append(InputTarget(row=row_no, raw=raw, error=safe_error))
    return result


def target_fingerprint(target: Target) -> str:
    return hashlib.sha256(f"{target.kind}:{target.value}".encode("utf-8")).hexdigest()


def load_checkpoint(
    path: Path, source: Path, source_hash: str, reset: bool = False,
    account_id: Optional[str] = None,
) -> dict:
    if reset and path.exists():
        path.unlink()
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or not isinstance(state.get("processed"), dict):
            raise ValueError("checkpoint file has an invalid structure; use --reset-state to start over")
        if state.get("source_sha256") != source_hash:
            raise ValueError("input file changed since the checkpoint was created; use --reset-state to start over")
        if account_id is not None and state.get("account_fingerprint") != account_id:
            raise ValueError("checkpoint belongs to a different or unidentified Bale account; use --reset-state to start over")
        return state
    return {
        "schema": 2,
        "source_file": source.name,
        "source_sha256": source_hash,
        "account_fingerprint": account_id,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "processed": {},
        "rate_limit_attempts": {},
    }


def save_checkpoint(path: Path, state: dict) -> None:
    state["updated_at"] = now_iso()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    os.replace(temporary, path)


def safe_target_label(target: Target) -> str:
    return target.describe()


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


def account_fingerprint(token: str) -> str:
    """Stable checkpoint scope; prefer an account claim, never store the token."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        for key in ("sub", "user_id", "userId", "uid", "account_id", "accountId"):
            value = claims.get(key)
            if value is not None and str(value).strip():
                return hashlib.sha256(f"bale-account:{value}".encode("utf-8")).hexdigest()
    except Exception:  # noqa: BLE001 - opaque/non-JWT tokens use a token fingerprint
        pass
    return hashlib.sha256(f"bale-token:{token}".encode("utf-8")).hexdigest()


def retry_after_seconds(error: BaseException) -> Optional[float]:
    """Extract a server retry hint when the SDK exposes one."""
    for name in ("retry_after", "retry_after_seconds", "retryAfter"):
        value = getattr(error, name, None)
        try:
            if value is not None and float(value) >= 0:
                return float(value)
        except (TypeError, ValueError):
            continue
    match = re.search(r"(?:retry[-_ ]?after|retry in|flood wait)\D{0,16}(\d+(?:\.\d+)?)", str(error), re.I)
    return float(match.group(1)) if match else None


def rate_limit_wait(attempt: int, server_wait: Optional[float] = None) -> float:
    if server_wait is not None:
        return max(10.0, float(server_wait)) + 10.0
    return min(10 * (2 ** min(max(0, attempt - 1), 7)), 900)


def is_transient_error(error: BaseException) -> bool:
    return isinstance(error, (asyncio.TimeoutError, TimeoutError, OSError)) or bool(
        TRANSIENT_RE.search(str(error))
    )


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
                if method in {"JoinGroup", "GetGroupPreview"}:
                    log.warning("RPC %s.%s failed (%s); invite details redacted", service, method, type(exc).__name__)
                else:
                    log.warning("RPC %s.%s failed (%s: %s)", service, method, type(exc).__name__, exc)
            except Exception as exc:  # noqa: BLE001 - transport errors have many shapes
                text = str(exc)
                if AUTH_RE.search(text):
                    raise AuthError(
                        "Bale rejected the session token. Run with --login to get a fresh token."
                    ) from exc
                if FLOOD_RE.search(text):
                    log.warning("RPC %s.%s was rate-limited; respecting server cooldown", service, method)
                    raise RateLimitError(
                        "Bale returned a rate-limit response; the queue will pause before retrying.",
                        retry_after=retry_after_seconds(exc),
                    ) from exc
                else:
                    last_error = exc
                    if method in {"JoinGroup", "GetGroupPreview"}:
                        log.warning("RPC %s.%s failed (%s); invite details redacted", service, method, type(exc).__name__)
                    else:
                        log.warning("RPC %s.%s failed: %s", service, method, text)
            if attempt < self.attempts:
                await asyncio.sleep(min(2 ** attempt, 10))
        error_detail = type(last_error).__name__ if last_error else "unknown"
        if method not in {"JoinGroup", "GetGroupPreview"}:
            error_detail += f": {last_error}"
        error_type = TransportError if last_error and is_transient_error(last_error) else JoinerError
        raise error_type(f"{service}.{method} failed after {self.attempts} attempt(s): {error_detail}")

    # ------------------------------------------------------------------ resolve
    async def _search_contacts(self, username: str) -> tuple[list[dict], bool]:
        """Resolve a username through the separate Users.SearchContacts RPC."""
        request = self.pb.SearchContactsRequest()
        request.request = username.encode("utf-8")
        response, empty = await self.call("bale.users.v1.Users", "SearchContacts", request)
        if empty or response is None:
            return [], True

        hashes = {
            int(getattr(peer, "groupId", 0) or 0): int(getattr(peer, "accessHash", 0) or 0)
            for peer in getattr(response, "groupPeers", [])
        }
        candidates: dict[int, dict] = {}
        for group in getattr(response, "groups", []):
            gid = int(getattr(group, "id", 0) or 0)
            if gid:
                candidates[gid] = {
                    "id": gid, "title": getattr(group, "title", "") or "",
                    "ptype": PEER_GROUP, "hash": int(getattr(group, "accessHash", 0) or 0),
                }
        for peer in getattr(response, "groupPeers", []):
            gid = int(getattr(peer, "groupId", 0) or 0)
            if gid:
                candidates.setdefault(gid, {
                    "id": gid, "title": "", "ptype": PEER_GROUP, "hash": hashes.get(gid, 0),
                })
        return list(candidates.values()), False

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
            except RateLimitError:
                raise
            except TransportError:
                raise
            except JoinerError as exc:
                log.debug("GetFullGroup(%s, hash=%s) failed: %s", gid, access_hash, exc)
                continue
            if info is not None:
                return info
        return None

    async def resolve_username(self, username: str) -> Destination:
        """Use SearchContacts and accept only an exact GetFullGroup nick match."""
        wanted = username.lstrip("@").lower()
        candidates, empty = await self._search_contacts(wanted)
        if empty:
            raise ResolutionUncertainError(
                f"could not resolve @{wanted}: Users.SearchContacts returned an empty response. "
                "The account connection is not enough to establish whether the username exists; "
                "Bale may have suppressed a server error or restricted this search."
            )
        for candidate in candidates:
            info = await self._full_group_any(candidate["id"], candidate["hash"])
            if info is None:
                log.info("SearchContacts candidate id=%s: GetFullGroup returned no data", candidate["id"])
                continue
            if info.nick == wanted:
                info.via = "Users.SearchContacts + GetFullGroup exact nick"
                return info
            log.info("skip SearchContacts candidate id=%s: nick=%r is not @%s", candidate["id"], info.nick, wanted)

        raise TargetError(f"could not confirm @{wanted}: no SearchContacts result passed the exact GetFullGroup nick check.")

    async def preview_invite(self, token: str) -> Destination:
        pb = self.pb
        request = pb.GetGroupPreviewRequest()
        request.token = token
        response, empty = await self.call(GROUPS_SVC, "GetGroupPreview", request)
        if empty or response is None or not response.HasField("group"):
            # Bale hides the preview for some private groups even though the
            # explicit invite token can still join them.  Keep the token-based
            # join available, but let the caller know the destination is not
            # confirmed before the join RPC.
            log.info(
                "invite preview returned no destination; will still try JoinGroup "
                "with the explicit invite token and verify membership afterward"
            )
            return Destination(
                id=0,
                title="",
                kind="group",
                members=None,
                is_member=None,
                via="invite preview unavailable",
                previewed=False,
            )
        destination = _destination_from_group(response.group, via="invite preview")
        if not destination.id:
            log.info(
                "invite preview returned a destination without an id; will still try "
                "JoinGroup with the explicit invite token"
            )
            destination.via = "invite preview had no id"
            destination.previewed = False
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
        except RateLimitError:
            raise
        except TransportError:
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
        except RateLimitError:
            raise
        except TransportError:
            raise
        except JoinerError as exc:
            log.warning("invite membership check failed (%s); invite details redacted", type(exc).__name__)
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
        except RateLimitError:
            raise
        except TransportError:
            raise
        except JoinerError as exc:
            log.warning("invite join RPC failed (%s); verifying membership anyway", type(exc).__name__)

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
        retry_after: Optional[float] = None,
        retryable: bool = False,
    ) -> dict:
        record = {
            "time": now_iso(),
            "target": safe_target_label(target),
            "target_sha256": target_fingerprint(target),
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
        if retry_after is not None:
            record["retry_after_s"] = max(0.0, float(retry_after))
        if retryable:
            record["retryable"] = True
        append_jsonl(RESULTS_FILE, record)
        log.info(
            "RESULT %-40s %-18s %s%s",
            safe_target_label(target),
            status,
            detail,
            f" | {destination.title!r}" if destination and destination.title else "",
        )
        return record

    async def join_target(self, target: Target) -> dict:
        started = time.monotonic()
        try:
            destination = await self.resolve(target)
        except ResolutionUncertainError as exc:
            return self._result(target, "UNCERTAIN", str(exc), elapsed=time.monotonic() - started)
        except TargetError as exc:
            return self._result(target, "NOT_FOUND", str(exc), elapsed=time.monotonic() - started)
        except AuthError as exc:
            return self._result(target, "AUTH_ERROR", str(exc), elapsed=time.monotonic() - started)
        except RateLimitError as exc:
            return self._result(
                target, "RATE_LIMITED", str(exc), elapsed=time.monotonic() - started,
                retry_after=exc.retry_after,
            )
        except TransportError as exc:
            return self._result(target, "ERROR", str(exc), elapsed=time.monotonic() - started, retryable=True)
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
            if target.kind == "invite" and not destination.previewed:
                return self._result(
                    target, "NOT_FOUND",
                    "invite preview returned no destination; dry-run did not attempt to join",
                    elapsed=time.monotonic() - started,
                )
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
            if isinstance(exc, AuthError):
                return self._result(target, "AUTH_ERROR", str(exc), destination, time.monotonic() - started)
            if isinstance(exc, RateLimitError):
                return self._result(
                    target, "RATE_LIMITED", str(exc), destination, time.monotonic() - started,
                    retry_after=exc.retry_after,
                )
            if isinstance(exc, TransportError):
                return self._result(
                    target, "ERROR", str(exc), destination, time.monotonic() - started,
                    retryable=True,
                )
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


def apply_bale_web_version(version: Optional[str] = None) -> str:
    """Override bale-sdk's outdated web build number for phone login.

    Set the BALE_APP_VERSION environment variable when Bale publishes a newer
    web build.  The SDK's auth module has no public hook for this header, so
    the small internal header factory is wrapped here instead of editing the
    installed package.
    """
    from bale import auth

    chosen = (version or os.getenv("BALE_APP_VERSION", "") or BALE_WEB_APP_VERSION).strip()
    if not re.fullmatch(r"\d{4,9}", chosen):
        raise JoinerError("BALE_APP_VERSION must be a numeric Bale web build number")
    factory = getattr(auth, "_default_headers", None)
    if not callable(factory):
        log.warning("bale-sdk auth header hook not found; cannot override the web build number")
        return chosen
    if getattr(factory, "_bale_web_build", None) == chosen:
        return chosen
    original = getattr(factory, "_bale_original_headers", factory)

    def headers() -> dict:
        values = original()
        values["app_version"] = chosen
        values["mt_app_version"] = chosen
        return values

    headers._bale_original_headers = original  # type: ignore[attr-defined]
    headers._bale_web_build = chosen  # type: ignore[attr-defined]
    auth._default_headers = headers
    log.info("Bale web build for phone login: %s", chosen)
    return chosen


def warn_if_env_token_differs(token: str) -> None:
    env_token = os.getenv("BALE_TOKEN", "").strip()
    if env_token and env_token != token:
        log.warning(
            "BALE_TOKEN is set in the environment/.env and takes priority over %s; "
            "remove it or replace it with the new token before the next run",
            TOKEN_FILE.name,
        )


def do_login(phone: Optional[str], save: bool = True) -> str:
    from bale import auth

    if not phone:
        phone = input("Phone (international, e.g. 989120000000): ")
    digits = re.sub(r"\D", "", phone or "")
    if not digits:
        raise JoinerError("invalid phone number")

    apply_bale_web_version()
    result = auth.login(int(digits), lambda: input("SMS code: ").strip())
    if save:
        save_token(result.access_token)
        log.info("login OK user_id=%s; token saved to %s", result.user_id, TOKEN_FILE.name)
        warn_if_env_token_differs(result.access_token)
    else:
        log.warning("login OK (--no-save): token kept in memory only")
    return result.access_token


# --------------------------------------------------------------------------- chrome login
def find_chrome_executable() -> Optional[Path]:
    """Locate Google Chrome, allowing an explicit CHROME_PATH override."""
    override = os.getenv("CHROME_PATH", "").strip()
    if override:
        candidate = Path(override).expanduser()
        return candidate if candidate.is_file() else None

    candidates: list[Path] = []
    if sys.platform.startswith("win"):
        for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA", "PROGRAMW6432"):
            base = os.getenv(name)
            if base:
                candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
        for name in ("chrome.exe", "chrome"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
    elif sys.platform == "darwin":
        candidates.extend([
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ])
    else:
        for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _local_http_json(port: int, path: str) -> Any:
    """Read a Chrome DevTools endpoint without sending it through a proxy."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def _jwt_claims(token: str) -> Optional[dict]:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except Exception:  # noqa: BLE001 - malformed tokens are ignored
        return None
    return claims if isinstance(claims, dict) else None


def _valid_bale_token(token: str) -> bool:
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        return False
    if not all(re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", part) for part in parts):
        return False
    claims = _jwt_claims(token)
    if claims is None:
        return False
    issuer = str(claims.get("iss") or "").lower()
    if issuer and "bale.ai" not in issuer and "bale.im" not in issuer:
        return False
    if not issuer and "payload" not in claims:
        return False
    expiry = claims.get("exp")
    if expiry is not None:
        try:
            if float(expiry) <= time.time():
                return False
        except (TypeError, ValueError):
            pass
    return True


def _pick_browser_token(candidates: list[dict]) -> Optional[str]:
    best_token: Optional[str] = None
    best_score = -1
    for candidate in candidates:
        token = candidate.get("token") if isinstance(candidate, dict) else None
        if not isinstance(token, str):
            continue
        token = token.strip()
        if not _valid_bale_token(token):
            continue
        key = str(candidate.get("key") or "").lower()
        source = str(candidate.get("source") or "").lower()
        score = 0
        if "token_bale" in key:
            score += 500
        if "access_token" in key:
            score += 450
        if source == "cookie":
            score += 300
        if not score:
            score = 10
        if score > best_score:
            best_score, best_token = score, token
    return best_token


_BROWSER_TOKEN_JS = r"""
(async () => {
  const exactJwt = /^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
  const anyJwt = /eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/;
  const seen = new Set();
  const found = [];
  const add = (source, key, token) => {
    if (!token || seen.has(token)) return;
    seen.add(token);
    found.push({source, key: String(key || ''), token});
  };
  const extract = (value) => {
    if (typeof value !== 'string') return null;
    const text = value.trim();
    if (!text) return null;
    if (exactJwt.test(text)) return text;
    const match = text.match(anyJwt);
    return match ? match[0] : null;
  };
  const scan = (value, depth, key, callback) => {
    if (depth > 5 || value === null || value === undefined) return;
    if (typeof value === 'string') {
      const token = extract(value);
      if (token) callback(key, token);
      return;
    }
    if (Array.isArray(value)) {
      for (let i = 0; i < value.length && i < 1000; i++) {
        scan(value[i], depth + 1, key + '[' + i + ']', callback);
      }
      return;
    }
    if (typeof value === 'object') {
      let entries;
      try { entries = Object.entries(value); } catch (err) { return; }
      for (let i = 0; i < entries.length && i < 1000; i++) {
        const pair = entries[i];
        scan(pair[1], depth + 1, key ? key + '.' + pair[0] : pair[0], callback);
      }
    }
  };
  for (const label of ['localStorage', 'sessionStorage']) {
    try {
      const store = window[label];
      for (let i = 0; i < store.length; i++) {
        const key = store.key(i);
        scan(store.getItem(key), 0, label + ':' + key, (where, token) => add(label, where, token));
      }
    } catch (err) {}
  }
  if (found.length) return found;
  try {
    if (window.indexedDB && indexedDB.databases) {
      const databases = await indexedDB.databases();
      for (const info of databases) {
        if (!info || !info.name) continue;
        let db;
        try {
          db = await new Promise((resolve, reject) => {
            const request = indexedDB.open(info.name);
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => reject(request.error);
          });
        } catch (err) { continue; }
        try {
          for (const storeName of Array.from(db.objectStoreNames)) {
            try {
              await new Promise((resolve) => {
                const transaction = db.transaction(storeName, 'readonly');
                const request = transaction.objectStore(storeName).openCursor();
                let count = 0;
                request.onsuccess = () => {
                  const cursor = request.result;
                  if (!cursor || count >= 2000) { resolve(); return; }
                  count++;
                  let keyText;
                  try {
                    keyText = typeof cursor.key === 'string' ? cursor.key : JSON.stringify(cursor.key);
                  } catch (err) {
                    keyText = String(cursor.key);
                  }
                  const prefix = 'idb:' + info.name + ':' + storeName + ':' + keyText;
                  scan(cursor.value, 0, prefix, (where, token) => add('indexeddb', where, token));
                  cursor.continue();
                };
                request.onerror = () => resolve();
              });
            } catch (err) {}
          }
        } finally {
          db.close();
        }
      }
    }
  } catch (err) {}
  return found;
})()
"""


async def _cdp_call(ws: Any, request_id: int, method: str, params: Optional[dict] = None) -> dict:
    await ws.send(json.dumps({"id": request_id, "method": method, "params": params or {}}))
    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout=15)
        message = json.loads(raw)
        if message.get("id") == request_id:
            if "error" in message:
                error = message["error"]
                raise JoinerError(f"Chrome debugging error for {method}: {error.get('message', error)}")
            return message.get("result", {})


def _bale_page_targets(port: int) -> list[dict]:
    try:
        targets = _local_http_json(port, "/json/list")
    except Exception:  # noqa: BLE001 - Chrome may be starting or closing
        return []
    if not isinstance(targets, list):
        return []
    result = []
    for target in targets:
        if not isinstance(target, dict) or target.get("type") != "page":
            continue
        url = str(target.get("url") or "")
        if re.match(r"^https://(?:[^/]+\.)?bale\.ai(?::\d+)?(?:/|$)", url, re.I):
            result.append(target)
    return result


async def _read_browser_candidates(port: int) -> list[dict]:
    import websockets

    candidates: list[dict] = []
    for target in _bale_page_targets(port):
        ws_url = target.get("webSocketDebuggerUrl")
        if not ws_url:
            continue
        try:
            async with websockets.connect(
                str(ws_url), proxy=None, max_size=None, open_timeout=5
            ) as ws:
                try:
                    result = await _cdp_call(ws, 1, "Runtime.evaluate", {
                        "expression": _BROWSER_TOKEN_JS,
                        "awaitPromise": True,
                        "returnByValue": True,
                    })
                    value = result.get("result", {}).get("value")
                    if isinstance(value, list):
                        for item in value:
                            if isinstance(item, dict) and isinstance(item.get("token"), str):
                                candidates.append(item)
                except Exception:  # noqa: BLE001 - page may be loading or navigating
                    pass
                try:
                    await _cdp_call(ws, 2, "Network.enable", {})
                    cookie_result = await _cdp_call(ws, 3, "Network.getAllCookies", {})
                    for cookie in cookie_result.get("cookies", []):
                        value = cookie.get("value") if isinstance(cookie, dict) else None
                        if not isinstance(value, str):
                            continue
                        token = value.strip()
                        if not _valid_bale_token(token):
                            continue
                        name = str(cookie.get("name") or "")
                        domain = str(cookie.get("domain") or "")
                        if "bale" not in name.lower() and "bale" not in domain.lower():
                            continue
                        candidates.append({
                            "source": "cookie",
                            "key": f"{name}@{domain}",
                            "token": token,
                        })
                except Exception:  # noqa: BLE001 - cookie access is best-effort
                    pass
        except Exception:  # noqa: BLE001 - target may have closed
            continue
        if any(_valid_bale_token(str(item.get("token") or "")) for item in candidates):
            break
    return candidates


async def _wait_for_devtools(profile_dir: Path, proc: subprocess.Popen, timeout: float) -> tuple[int, str]:
    port_file = profile_dir / "DevToolsActivePort"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise JoinerError(
                "Chrome exited before its login window became ready. "
                "Close any other Chrome window using this login profile and try again."
            )
        if port_file.is_file():
            try:
                lines = port_file.read_text(encoding="utf-8").splitlines()
            except OSError:
                lines = []
            if len(lines) >= 2 and lines[0].strip().isdigit():
                return int(lines[0].strip()), lines[1].strip()
        await asyncio.sleep(0.2)
    raise JoinerError("Chrome did not expose its debugging endpoint in time. Close the Chrome window and try again.")


async def _wait_for_browser_token(port: int, proc: subprocess.Popen, timeout: float) -> str:
    deadline = time.monotonic() + timeout
    last_notice = 0.0
    while time.monotonic() < deadline:
        candidates = await _read_browser_candidates(port)
        token = _pick_browser_token(candidates)
        if token:
            log.info("token detected in the Chrome session")
            return token
        if proc.poll() is not None:
            raise JoinerError("Chrome was closed before the Bale login completed.")
        now = time.monotonic()
        if now - last_notice >= 30:
            log.info("waiting for the Bale login in Chrome ...")
            last_notice = now
        await asyncio.sleep(1.0)
    raise JoinerError("Timed out waiting for the Bale login in Chrome. Run --login-browser again.")


async def _close_chrome(port: Optional[int], browser_ws: Optional[str], proc: subprocess.Popen) -> None:
    if port and browser_ws:
        try:
            import websockets
            async with websockets.connect(
                f"ws://127.0.0.1:{port}{browser_ws}", proxy=None, max_size=None, open_timeout=5
            ) as ws:
                await ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
                try:
                    await asyncio.wait_for(ws.recv(), timeout=3)
                except Exception:  # noqa: BLE001 - Chrome may close the socket while shutting down
                    pass
        except Exception:  # noqa: BLE001 - fall back to terminating the launched process
            pass
    if proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass
        try:
            await asyncio.to_thread(proc.wait, 5)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                await asyncio.to_thread(proc.wait, 5)
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            pass


def _remove_temp_profile(profile_dir: Path) -> None:
    for _ in range(10):
        try:
            shutil.rmtree(profile_dir)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.3)
    log.warning("could not remove the temporary Chrome login profile: %s", profile_dir)


async def _browser_login_async(chrome: Path, profile_dir: Path, timeout: float) -> str:
    args = [
        str(chrome),
        "--remote-debugging-port=0",
        "--remote-debugging-address=127.0.0.1",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--new-window",
        CHROME_LOGIN_URL,
    ]
    try:
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise JoinerError(f"Could not start Google Chrome: {exc}") from exc

    port: Optional[int] = None
    browser_ws: Optional[str] = None
    try:
        port, browser_ws = await _wait_for_devtools(profile_dir, proc, 30.0)
        print("Chrome opened. Log in to Bale in the Chrome window (phone + SMS code).", flush=True)
        print(
            "Keep 'remember me' enabled if offered; the token is saved automatically and Chrome then closes.",
            flush=True,
        )
        return await _wait_for_browser_token(port, proc, timeout)
    finally:
        await _close_chrome(port, browser_ws, proc)


def do_browser_login(timeout: float = 600.0) -> str:
    """Log in visually in a real Chrome window and return the Bale token."""
    chrome = find_chrome_executable()
    if chrome is None:
        raise JoinerError(
            "Google Chrome was not found. Install Chrome or set CHROME_PATH to the chrome executable."
        )
    profile_dir = Path(tempfile.mkdtemp(prefix="bale-chrome-login-"))
    try:
        token = asyncio.run(_browser_login_async(chrome, profile_dir, timeout))
    finally:
        _remove_temp_profile(profile_dir)
    save_token(token)
    log.info("browser login OK; token saved to %s", TOKEN_FILE.name)
    warn_if_env_token_differs(token)
    return token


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
async def run(
    args: argparse.Namespace,
    token: str,
    entries: list[InputTarget],
    checkpoint: Optional[dict] = None,
) -> dict:
    from bale import BaleClient

    started = now_iso()
    results: list[dict] = []
    seen: set[str] = set()
    completed_before = 0
    stop_reason = "completed"
    valid_entries = [entry for entry in entries if entry.target is not None]
    if not valid_entries:
        log.warning("input contains no valid targets")
    client = None
    joiner = None
    try:
        if valid_entries:
            client = BaleClient(token)
            connection_attempt = 0
            while True:
                try:
                    log.info("connecting to Bale ...")
                    await client.connect()
                    log.info("connected")
                    break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - transient startup/network failures
                    if AUTH_RE.search(str(exc)):
                        raise AuthError("Bale rejected the session token. Run with --login.") from exc
                    if not is_transient_error(exc):
                        raise
                    connection_attempt += 1
                    wait = min(10 * (2 ** min(connection_attempt - 1, 5)), 300)
                    log.warning("Bale connection failed (%s); retrying in %ss", type(exc).__name__, wait)
                    await asyncio.sleep(wait)
            joiner = Joiner(
                client,
                timeout=args.timeout,
                attempts=args.attempts,
                dry_run=args.dry_run,
            )
        attempted = 0
        for entry in entries:
            target = entry.target
            if target is None:
                record = {
                    "time": now_iso(), "row": entry.row, "target": f"row:{entry.row}",
                    "status": "INVALID_INPUT", "detail": entry.error or "invalid target",
                }
                results.append(record)
                append_jsonl(RESULTS_FILE, record)
                log.error("INPUT row=%s INVALID_INPUT %s", entry.row, record["detail"])
                continue

            fingerprint = target_fingerprint(target)
            if fingerprint in seen:
                record = {
                    "time": now_iso(), "row": entry.row, "target": safe_target_label(target),
                    "target_sha256": fingerprint, "status": "DUPLICATE",
                    "detail": "duplicate target in input; already handled at its first occurrence",
                }
                results.append(record)
                append_jsonl(RESULTS_FILE, record)
                log.info("INPUT row=%s DUPLICATE %s", entry.row, safe_target_label(target))
                continue
            seen.add(fingerprint)

            previous = (checkpoint or {}).get("processed", {}).get(fingerprint, {})
            if previous.get("status") in {"JOINED", "ALREADY_MEMBER"}:
                completed_before += 1
                log.info("RESUME skip row=%s %s status=%s", entry.row, safe_target_label(target), previous["status"])
                continue

            if attempted and args.delay > 0:
                log.info("waiting %.1fs before the next target", args.delay)
                await asyncio.sleep(args.delay)
            assert joiner is not None
            log.info("TARGET row=%s %s", entry.row, safe_target_label(target))
            rate_limit_attempt = int((checkpoint or {}).get("rate_limit_attempts", {}).get(fingerprint, 0))
            transport_attempt = int((checkpoint or {}).get("transport_retry_attempts", {}).get(fingerprint, 0))
            while True:
                try:
                    record = await joiner.join_target(target)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - isolate unexpected target failures
                    detail = str(exc)
                    if target.kind == "invite":
                        detail = detail.replace(target.value, "[redacted invite]")
                    record = joiner._result(target, "ERROR", f"unexpected {type(exc).__name__}: {detail}")
                record["row"] = entry.row
                if record.get("status") == "RATE_LIMITED":
                    rate_limit_attempt += 1
                    server_wait = record.get("retry_after_s")
                    wait = rate_limit_wait(rate_limit_attempt, server_wait)
                    log.warning(
                        "RATE_LIMITED row=%s; pausing %.1fs (attempt %d), then rechecking membership and retrying",
                        entry.row, wait, rate_limit_attempt,
                    )
                    if checkpoint is not None:
                        checkpoint.setdefault("processed", {})[fingerprint] = record
                        checkpoint.setdefault("rate_limit_attempts", {})[fingerprint] = rate_limit_attempt
                        save_checkpoint(Path(args.state_file), checkpoint)
                    await asyncio.sleep(wait)
                    continue
                if record.get("retryable"):
                    transport_attempt += 1
                    wait = min(5 * (2 ** min(transport_attempt - 1, 6)), 300)
                    log.warning(
                        "temporary RPC failure for row=%s; reconnecting and retrying in %ss (attempt %d)",
                        entry.row, wait, transport_attempt,
                    )
                    if checkpoint is not None:
                        checkpoint.setdefault("processed", {})[fingerprint] = record
                        checkpoint.setdefault("transport_retry_attempts", {})[fingerprint] = transport_attempt
                        save_checkpoint(Path(args.state_file), checkpoint)
                    await asyncio.sleep(wait)
                    try:
                        await client.close()
                    except Exception:  # noqa: BLE001 - reconnect proceeds regardless
                        pass
                    reconnect_attempt = 0
                    reconnect_failed = False
                    while True:
                        client = BaleClient(token)
                        try:
                            await client.connect()
                            log.info("Bale connection restored")
                            break
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:  # noqa: BLE001 - keep recovering transient outages
                            if AUTH_RE.search(str(exc)):
                                record = joiner._result(
                                    target, "AUTH_ERROR", "Bale rejected the session token. Run with --login."
                                )
                                reconnect_failed = True
                                break
                            if not is_transient_error(exc):
                                record = joiner._result(
                                    target, "ERROR", f"reconnect failed: {type(exc).__name__}"
                                )
                                reconnect_failed = True
                                break
                            reconnect_attempt += 1
                            reconnect_wait = min(10 * (2 ** min(reconnect_attempt - 1, 5)), 300)
                            log.warning("reconnect failed (%s); retrying in %ss", type(exc).__name__, reconnect_wait)
                            await asyncio.sleep(reconnect_wait)
                    if reconnect_failed:
                        if record.get("status") == "ERROR":
                            stop_reason = "connection_failed"
                        break
                    joiner.client = client
                    continue
                break

            results.append(record)
            attempted += 1
            if checkpoint is not None:
                checkpoint.setdefault("processed", {})[fingerprint] = record
                checkpoint.setdefault("rate_limit_attempts", {}).pop(fingerprint, None)
                checkpoint.setdefault("transport_retry_attempts", {}).pop(fingerprint, None)
                save_checkpoint(Path(args.state_file), checkpoint)
            if record.get("status") == "AUTH_ERROR":
                stop_reason = "authentication_failed"
                log.error("stopping queue because Bale rejected the session token")
                break
            if stop_reason == "connection_failed":
                log.error("stopping queue because the connection could not be restored")
                break
    finally:
        if client is not None:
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
        "input_file": Path(args.input_file).name if args.input_file else None,
        "resume_skipped": completed_before,
        "stop_reason": stop_reason,
        "counts": counts,
        "results": results,
    }
    write_json(args.json_out, summary)
    if checkpoint is not None:
        checkpoint["last_run"] = {
            "started": started, "finished": summary["finished"],
            "counts": counts, "stop_reason": stop_reason,
        }
        save_checkpoint(Path(args.state_file), checkpoint)
    if args.input_file:
        report, retry_targets = build_failure_exports(entries, results, checkpoint)
        report_path = LOG_DIR / "failed_with_reasons.csv"
        retry_path = LOG_DIR / f"failed_targets{Path(args.input_file).suffix.lower()}"
        write_failed_report(report_path, report)
        write_retry_input(retry_path, Path(args.input_file).suffix.lower(), retry_targets)
        summary["failed_report_file"] = str(report_path)
        summary["retry_input_file"] = str(retry_path)
        summary["failed_targets"] = len(retry_targets)
        summary["failure_report_rows"] = len(report)
        write_json(args.json_out, summary)
        log.info("failed targets with reasons written to %s (%d row(s))", report_path, len(report))
        log.info("retry input written to %s (%d target(s))", retry_path, len(retry_targets))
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
        epilog='Example: python bale_joiner.py "@example_group"',
    )
    parser.add_argument("targets", nargs="*", help="@username, ble.ir/name, ble.ir/join/TOKEN, or invite:TOKEN")
    parser.add_argument("--login", action="store_true",
                        help="login with phone + SMS code, save the token, and then process targets")
    parser.add_argument("--login-only", action="store_true",
                        help="login with phone + SMS code, save the token, and exit without processing targets")
    parser.add_argument("--login-browser", action="store_true",
                        help="open real Chrome, log in there manually, and save the browser-issued token")
    parser.add_argument("--browser-timeout", type=float, default=600.0,
                        help="seconds to wait for the manual login in Chrome (default: 600)")
    parser.add_argument("--phone", help="phone number for --login (international form)")
    parser.add_argument("--no-save", action="store_true", help="with --login: keep the token in memory only")
    parser.add_argument("--token", help="access token (default: BALE_TOKEN or .bale_token)")
    parser.add_argument("--input-file", default=os.getenv("INPUT_FILE", "").strip() or None,
                        help="read targets from .txt, .csv, .xlsx or .json (default: INPUT_FILE in .env)")
    parser.add_argument("--state-file", default=os.getenv("STATE_FILE", "logs/progress.json"),
                        help="private JSON checkpoint used to resume an interrupted input-file run")
    parser.add_argument("--reset-state", action="store_true",
                        help="discard the old checkpoint and start a fresh input-file run")
    parser.add_argument("--validate-input", action="store_true",
                        help="parse and validate the input file without connecting to Bale")
    parser.add_argument("--dry-run", action="store_true", help="resolve and print the destination; never join")
    parser.add_argument("--timeout", type=float, default=env_num("RPC_TIMEOUT", 15.0), help="per-RPC timeout in seconds")
    parser.add_argument("--attempts", type=int, default=env_num("RPC_ATTEMPTS", 3, int), help="RPC attempts per call")
    parser.add_argument("--delay", type=float, default=env_num("JOIN_DELAY", 2.0), help="delay between targets in seconds")
    parser.add_argument("--json-out", default=str(LOG_DIR / "last_run.json"), help="summary JSON path")
    parser.add_argument("--verbose", action="store_true", help="debug logging")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    load_env_file(BASE_DIR / ".env")
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(args.verbose)

    if args.login_browser:
        if args.browser_timeout <= 0:
            parser.error("--browser-timeout must be positive")
        try:
            do_browser_login(timeout=args.browser_timeout)
        except JoinerError as exc:
            log.error("%s", exc)
            return 2
        except (EOFError, KeyboardInterrupt):
            log.error("login cancelled")
            return 130
        log.info("browser login complete; exiting without processing targets")
        return 0

    if args.login_only:
        try:
            do_login(args.phone, save=not args.no_save)
        except JoinerError as exc:
            log.error("%s", exc)
            return 2
        except (EOFError, KeyboardInterrupt):
            log.error("login cancelled")
            return 130
        log.info("login complete; token saved; exiting without processing targets")
        return 0

    checkpoint = None
    input_path: Optional[Path] = None
    if args.targets:
        args.input_file = None
        entries = []
        for row_no, raw in enumerate(args.targets, 1):
            try:
                entries.append(InputTarget(row=row_no, raw=raw, target=parse_target(raw)))
            except ValueError as exc:
                entries.append(InputTarget(row=row_no, raw=raw, error=safe_parse_error(raw, exc)))
        if args.validate_input:
            valid = sum(entry.target is not None for entry in entries)
            invalid = len(entries) - valid
            log.info("argument validation: valid=%d invalid=%d", valid, invalid)
            for entry in entries:
                if entry.error:
                    log.error("INPUT argument=%d INVALID_INPUT %s", entry.row, entry.error)
            return 0 if invalid == 0 else 1
    elif args.input_file:
        input_path = Path(args.input_file)
        if not input_path.is_absolute():
            input_path = BASE_DIR / input_path
        try:
            entries = load_input_targets(input_path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            log.error("could not read input file: %s", exc)
            return 2
        log.info("input file: %s (%d row(s))", input_path.name, len(entries))
        if args.validate_input:
            valid = sum(entry.target is not None for entry in entries)
            invalid = len(entries) - valid
            log.info("input validation: valid=%d invalid=%d", valid, invalid)
            for entry in entries:
                if entry.error:
                    log.error("INPUT row=%s INVALID_INPUT %s", entry.row, entry.error)
            return 0 if invalid == 0 else 1
    else:
        parser.error("provide positional targets or set INPUT_FILE in .env")

    if not entries:
        log.error("input contains no targets")
        return 2

    if not args.validate_input:
        try:
            import bale  # noqa: F401
        except ImportError:
            log.error("bale-sdk is not installed. Run: python -m pip install -r requirements.txt")
            return 2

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

    if not token:
        token = pick_token(args) or ""
    if not token:
        log.error("no Bale token found. Run: python bale_joiner.py --login-only or --login-browser")
        return 2

    if input_path is not None:
        try:
            state_path = Path(args.state_file)
            if not state_path.is_absolute():
                state_path = BASE_DIR / state_path
            args.state_file = str(state_path)
            checkpoint = load_checkpoint(
                state_path, input_path, sha256_file(input_path), reset=args.reset_state,
                account_id=account_fingerprint(token),
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            log.error("could not load checkpoint: %s", exc)
            return 2

    log.info("targets loaded: %d (%d invalid)", len(entries), sum(entry.target is None for entry in entries))
    try:
        summary = asyncio.run(run(args, token, entries, checkpoint=checkpoint))
    except KeyboardInterrupt:
        log.warning("interrupted by user")
        return 130
    except Exception as exc:  # noqa: BLE001
        log.error("run failed: %s: %s", type(exc).__name__, exc, exc_info=args.verbose)
        return 1

    bad = {
        status for status in summary.get("counts", {})
        if status not in {"JOINED", "ALREADY_MEMBER", "DRY_RUN", "DUPLICATE"}
    }
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
