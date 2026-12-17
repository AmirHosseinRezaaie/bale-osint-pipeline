"""Load the Phase 04 dispatch plan, session manifest and local tokens."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import GroupTask, SessionAccount

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,64}$")


class InputFileError(RuntimeError):
    """A join-manager input cannot be read safely."""


@dataclass
class PlanSession:
    name: str
    enabled: bool
    token_file: str | None
    groups: list[GroupTask] = field(default_factory=list)


@dataclass
class LoadedPlan:
    path: Path
    sha256: str
    plan_id: str
    status: str
    sessions: list[PlanSession]
    unassigned: int = 0

    @property
    def groups(self) -> int:
        return sum(len(session.groups) for session in self.sessions)

    def session_names(self) -> list[str]:
        return [session.name for session in self.sessions]


@dataclass(frozen=True)
class ManifestSession:
    name: str
    token_file: str | None
    enabled: bool


@dataclass
class LoadedManifest:
    path: Path
    sha256: str
    sessions: list[ManifestSession]
    rejected: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class TokenIssue:
    session: str
    reason: str


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _group_task(session: str, entry: Any) -> GroupTask | None:
    if not isinstance(entry, dict):
        return None
    group_id = _as_int(entry.get("group_id"))
    username = entry.get("username")
    username = str(username).strip().lstrip("@") if username else None
    if username and not USERNAME_RE.fullmatch(username):
        username = None
    key = entry.get("key")
    if not isinstance(key, str) or not key:
        if group_id:
            key = f"id:{group_id}"
        elif username:
            key = f"username:{username.casefold()}"
        else:
            return None
    return GroupTask(
        session=session,
        key=key,
        group_id=group_id,
        username=username or None,
        title=str(entry.get("title") or ""),
        access_hash=_as_int(entry.get("access_hash")) or 0,
        origin=str(entry.get("origin")) if entry.get("origin") else None,
    )


def load_plan(path: Path) -> LoadedPlan:
    """Read the Phase 04 ``dispatch_plan.json`` contract.

    This module never imports Phase 04 code; the JSON contract is the boundary.
    """
    path = path.expanduser().resolve()
    if not path.is_file():
        raise InputFileError("Dispatch plan was not found. Run Phase 04 first or check PLAN_FILE.")
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InputFileError("Dispatch plan is unreadable or invalid JSON.") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise InputFileError("Unsupported dispatch plan schema version.")
    plan_id = payload.get("plan_id")
    if not isinstance(plan_id, str) or not plan_id:
        raise InputFileError("Dispatch plan has no plan_id.")
    status = str(payload.get("status") or "unknown")
    if status not in {"ok", "insufficient_capacity"}:
        raise InputFileError("Dispatch plan has an unknown status.")
    raw_sessions = payload.get("sessions")
    if not isinstance(raw_sessions, list):
        raise InputFileError("Dispatch plan has no sessions list.")

    sessions: list[PlanSession] = []
    seen_sessions: set[str] = set()
    for raw in raw_sessions:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        if not name or name.casefold() in seen_sessions:
            continue
        seen_sessions.add(name.casefold())
        groups: list[GroupTask] = []
        seen_groups: set[str] = set()
        for entry in raw.get("groups") or []:
            task = _group_task(name, entry)
            if task is None or task.key in seen_groups:
                continue
            seen_groups.add(task.key)
            groups.append(task)
        sessions.append(PlanSession(
            name=name,
            enabled=bool(raw.get("enabled", True)),
            token_file=str(raw.get("token_file")) if raw.get("token_file") else None,
            groups=groups,
        ))
    if not sessions:
        raise InputFileError("Dispatch plan contains no sessions.")
    if not any(session.groups for session in sessions):
        raise InputFileError("Dispatch plan contains no assigned groups.")

    unassigned = 0
    totals = payload.get("totals")
    if isinstance(totals, dict):
        unassigned = int(totals.get("unassigned", 0) or 0)
    return LoadedPlan(
        path=path, sha256=_digest(path), plan_id=plan_id, status=status,
        sessions=sessions, unassigned=unassigned,
    )


def load_manifest(path: Path) -> LoadedManifest:
    """Read the local session manifest (name + token_file), never the tokens."""
    path = path.expanduser().resolve()
    if not path.is_file():
        raise InputFileError("Sessions manifest was not found. Check SESSIONS_FILE or use --sessions.")
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InputFileError("Sessions manifest is unreadable or invalid JSON.") from exc
    raw_sessions = payload.get("sessions") if isinstance(payload, dict) else payload
    if not isinstance(raw_sessions, list):
        raise InputFileError("Sessions manifest must be a list or {'sessions': [...]}.")

    sessions: list[ManifestSession] = []
    rejected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_sessions, 1):
        if not isinstance(raw, dict):
            rejected.append({"row": index, "reason": "session_not_object"})
            continue
        name = str(raw.get("name") or "").strip()
        if not name:
            rejected.append({"row": index, "reason": "missing_name"})
            continue
        if name.casefold() in seen:
            rejected.append({"row": index, "reason": "duplicate_name"})
            continue
        seen.add(name.casefold())
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            enabled = True
        token_file = raw.get("token_file")
        sessions.append(ManifestSession(
            name=name,
            token_file=str(token_file).strip() if token_file else None,
            enabled=enabled,
        ))
    if not sessions:
        raise InputFileError("Sessions manifest contains no usable sessions.")
    return LoadedManifest(
        path=path, sha256=_digest(path), sessions=sessions, rejected=rejected,
    )


def _token_path(manifest: ManifestSession, tokens_dir: Path) -> Path:
    if manifest.token_file:
        candidate = Path(manifest.token_file).expanduser()
        return candidate.resolve() if candidate.is_absolute() else (tokens_dir.parent / candidate).resolve()
    return (tokens_dir / f"{manifest.name}.token").resolve()


def resolve_accounts(
    manifest: LoadedManifest,
    plan: LoadedPlan,
    tokens_dir: Path,
    *,
    session_filter: tuple[str, ...] = (),
) -> tuple[list[SessionAccount], list[TokenIssue]]:
    """Match plan sessions with manifest entries and load their local tokens."""
    plan_sessions = {session.name.casefold(): session for session in plan.sessions}
    wanted = {name.casefold() for name in session_filter}
    accounts: list[SessionAccount] = []
    issues: list[TokenIssue] = []
    seen: set[str] = set()

    for item in manifest.sessions:
        key = item.name.casefold()
        if wanted and key not in wanted:
            continue
        plan_session = plan_sessions.get(key)
        if plan_session is None:
            issues.append(TokenIssue(item.name, "not_in_plan"))
            continue
        if not item.enabled or not plan_session.enabled:
            issues.append(TokenIssue(item.name, "disabled"))
            continue
        token_path = _token_path(item, tokens_dir)
        if not token_path.is_file():
            issues.append(TokenIssue(item.name, "missing_token"))
            continue
        try:
            token = token_path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            issues.append(TokenIssue(item.name, "unreadable_token"))
            continue
        if not token or "\n" in token or "\r" in token:
            issues.append(TokenIssue(item.name, "invalid_token"))
            continue
        accounts.append(SessionAccount(
            name=item.name, token=token, token_file=token_path, enabled=True,
        ))
        seen.add(key)

    for plan_session in plan.sessions:
        key = plan_session.name.casefold()
        if wanted and key not in wanted:
            continue
        if key in seen:
            continue
        if not plan_session.enabled:
            continue
        if any(issue.session.casefold() == key for issue in issues):
            continue
        issues.append(TokenIssue(plan_session.name, "not_in_manifest"))
    return accounts, issues
