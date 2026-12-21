"""Atomic, resumable multi-target/per-group collection checkpoint."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .input_loader import Phase2Input

SCHEMA_VERSION = 2
PENDING_STATUSES = {"pending", "in_progress", "failed"}
TARGET_PENDING_STATUSES = {"pending", "in_progress", "failed"}


class CheckpointError(RuntimeError):
    """Checkpoint cannot be safely resumed or written."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        if temporary.exists():
            temporary.unlink(missing_ok=True)


def encode_state(state: bytes | None) -> str | None:
    """Store the opaque search cursor as a JSON-safe string."""
    return base64.b64encode(state).decode("ascii") if state else None


def decode_state(value: Any) -> bytes | None:
    """Decode a stored cursor; a damaged cursor restarts the group safely."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return base64.b64decode(value.encode("ascii"), validate=True) or None
    except (ValueError, UnicodeError):
        return None


class Checkpoint:
    def __init__(self, path: Path, payload: dict[str, Any]):
        self.path = path
        self.payload = payload

    # ------------------------------------------------------------------ #
    # Construction / resume
    # ------------------------------------------------------------------ #

    @classmethod
    def open(
        cls,
        path: Path,
        source: Phase2Input,
        usernames: list[str],
        *,
        resume: bool = True,
        allow_input_change: bool = False,
        refresh: bool = False,
        users_file: str | None = None,
        run_id: str | None = None,
    ) -> "Checkpoint":
        path = path.expanduser().resolve()
        if path.exists() and resume:
            payload = cls._migrate(cls._load_existing(path))
            cls._prepare(
                payload, source, usernames,
                allow_input_change=allow_input_change,
                users_file=users_file,
            )
            if refresh:
                cls._mark_refresh(payload)
            payload["updated_at"] = _now()
            instance = cls(path, payload)
            instance.save()
            return instance

        payload = {
            "schema_version": SCHEMA_VERSION,
            "created_at": _now(),
            "updated_at": _now(),
            "run_id": run_id,
            "input_file": source.path.name,
            "input_sha256": source.sha256,
            "users_file": users_file,
            "targets": [],
        }
        for username in usernames:
            if source.has_user(username):
                payload["targets"].append(cls._target_for(source, username))
            else:
                payload["targets"].append(cls._skipped_target(username))
        instance = cls(path, payload)
        instance.save()
        return instance

    @staticmethod
    def _load_existing(path: Path) -> dict[str, Any]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise CheckpointError("Checkpoint is unreadable or contains invalid JSON.") from exc
        if not isinstance(payload, dict):
            raise CheckpointError("Checkpoint root must be a JSON object.")
        return payload

    @classmethod
    def _migrate(cls, payload: dict[str, Any]) -> dict[str, Any]:
        version = payload.get("schema_version")
        if version not in {1, SCHEMA_VERSION}:
            raise CheckpointError("Unsupported checkpoint schema version.")
        payload.setdefault("run_id", None)
        payload.setdefault("users_file", None)
        targets = payload.get("targets")
        if not isinstance(targets, list) or not all(isinstance(item, dict) for item in targets):
            raise CheckpointError("Checkpoint targets are missing or malformed.")
        for target in targets:
            target.setdefault("status", cls._derive_target_status(target))
            target.setdefault("reason_code", None)
            target.setdefault("attempts", 0)
            target.setdefault("started_at", None)
            target.setdefault("finished_at", None)
            target.setdefault("updated_at", _now())
            groups = target.get("groups")
            if not isinstance(groups, list):
                raise CheckpointError("Checkpoint groups are missing or malformed.")
            for group in groups:
                group.setdefault("methods_tried", [])
                group.setdefault("primary_method", None)
                group.setdefault("method_used", None)
                group.setdefault("newest_date", None)
                group.setdefault("oldest_date", None)
                group.setdefault("scanned", 0)
                group.setdefault("truncated", False)
                group.setdefault("load_more_state", None)
                group.setdefault("before_date", None)
        payload["schema_version"] = SCHEMA_VERSION
        return payload

    @staticmethod
    def _derive_target_status(target: dict[str, Any]) -> str:
        groups = target.get("groups") or []
        if not groups:
            return "skipped"
        statuses = {str(group.get("status", "pending")) for group in groups}
        if statuses <= {"success"}:
            return "success"
        if "pending" in statuses or "in_progress" in statuses:
            return "pending"
        return "failed"

    @classmethod
    def _prepare(
        cls,
        payload: dict[str, Any],
        source: Phase2Input,
        usernames: list[str],
        *,
        allow_input_change: bool,
        users_file: str | None,
    ) -> None:
        saved_sha = payload.get("input_sha256")
        if saved_sha != source.sha256:
            if not allow_input_change:
                raise CheckpointError(
                    "Phase 02 export differs from the saved checkpoint; "
                    "use --reset-checkpoint or --allow-input-change."
                )
            payload["input_sha256"] = source.sha256
            payload["input_file"] = source.path.name
        payload["users_file"] = users_file or payload.get("users_file")

        existing = {str(item.get("username", "")).casefold(): item for item in payload["targets"]}
        for username in usernames:
            key = username.casefold()
            if key in existing:
                target = existing[key]
                if not source.has_user(username):
                    continue
                cls._merge_groups(target, source, username, allow_input_change)
                continue
            if not source.has_user(username):
                payload["targets"].append(cls._skipped_target(username))
                continue
            target = cls._target_for(source, username)
            payload["targets"].append(target)
            existing[key] = target

    @classmethod
    def _merge_groups(
        cls,
        target: dict[str, Any],
        source: Phase2Input,
        username: str,
        allow_input_change: bool,
    ) -> None:
        expected = {group.group_id: group for group in source.groups_for(username)}
        saved = {int(item.get("group_id", 0) or 0): item for item in target.get("groups", [])}
        changed = False
        for group_id, ref in expected.items():
            existing = saved.get(group_id)
            if existing is None:
                continue
            for key, value in (
                ("username", ref.username), ("title", ref.title),
                ("group_type", ref.group_type),
            ):
                if value and existing.get(key) != value:
                    existing[key] = value
                    changed = True
        if set(expected) == set(saved):
            if changed:
                target["updated_at"] = _now()
            return
        if not allow_input_change:
            raise CheckpointError(
                "Checkpoint groups do not match the Phase 02 export; "
                "use --reset-checkpoint or --allow-input-change."
            )
        for group_id, ref in expected.items():
            if group_id not in saved:
                target["groups"].append(cls._new_group(ref))
        target["updated_at"] = _now()

    @staticmethod
    def _mark_refresh(payload: dict[str, Any]) -> None:
        for target in payload.get("targets", []):
            if target.get("status") in {"success", "skipped"}:
                target["status"] = "pending"
                target["reason_code"] = None
                target["finished_at"] = None
                target["updated_at"] = _now()
            for group in target.get("groups", []):
                if group.get("status") != "success":
                    continue
                group.update({
                    "status": "pending",
                    "reason_code": None,
                    "truncated": False,
                    "pages": 0,
                    "scanned": 0,
                    "load_more_state": None,
                    "before_date": None,
                    "finished_at": None,
                    "updated_at": _now(),
                })

    @classmethod
    def _target_for(cls, source: Phase2Input, username: str) -> dict[str, Any]:
        record = source.record_for(username)
        return {
            "username": record.username,
            "uid": None,
            "identifier_type": None,
            "match_method": None,
            "access_hash": 0,
            "status": "pending",
            "reason_code": None,
            "attempts": 0,
            "started_at": None,
            "finished_at": None,
            "updated_at": _now(),
            "groups": [cls._new_group(group) for group in record.groups],
        }

    @staticmethod
    def _skipped_target(username: str) -> dict[str, Any]:
        return {
            "username": username,
            "uid": None,
            "identifier_type": None,
            "match_method": None,
            "access_hash": 0,
            "status": "skipped",
            "reason_code": "not_in_phase2",
            "attempts": 0,
            "started_at": None,
            "finished_at": None,
            "updated_at": _now(),
            "groups": [],
        }

    @staticmethod
    def _new_group(group: Any) -> dict[str, Any]:
        return {
            "group_id": group.group_id,
            "title": group.title,
            "username": group.username,
            "group_type": group.group_type,
            "access_hash": group.access_hash,
            "members_count": group.members_count,
            "is_member": group.is_member,
            "status": "pending",
            "collected": 0,
            "reported_total": 0,
            "pages": 0,
            "scanned": 0,
            "methods_tried": [],
            "primary_method": None,
            "method_used": None,
            "newest_date": None,
            "oldest_date": None,
            "load_more_state": None,
            "before_date": None,
            "attempts": 0,
            "reason_code": None,
            "truncated": False,
            "started_at": None,
            "finished_at": None,
            "updated_at": _now(),
        }

    # ------------------------------------------------------------------ #
    # Persistence
    # ------------------------------------------------------------------ #

    def save(self) -> None:
        self.payload["updated_at"] = _now()
        _atomic_json(self.path, self.payload)

    # ------------------------------------------------------------------ #
    # Accessors
    # ------------------------------------------------------------------ #

    def targets(self) -> list[dict[str, Any]]:
        return list(self.payload.get("targets", []))

    def target(self, username: str) -> dict[str, Any]:
        for item in self.payload.get("targets", []):
            if str(item.get("username", "")).casefold() == username.casefold():
                return item
        raise CheckpointError("Checkpoint does not contain this target.")

    def groups(self, username: str) -> list[dict[str, Any]]:
        return list(self.target(username).get("groups", []))

    def group(self, username: str, group_id: int) -> dict[str, Any] | None:
        return next(
            (item for item in self.groups(username) if int(item.get("group_id", 0)) == group_id),
            None,
        )

    def pending_groups(self, username: str) -> list[dict[str, Any]]:
        return [
            item for item in self.groups(username)
            if item.get("status") in PENDING_STATUSES
        ]

    def pending_targets(self) -> list[dict[str, Any]]:
        return [
            item for item in self.targets()
            if item.get("status") in TARGET_PENDING_STATUSES and item.get("groups")
        ]

    def update_target(self, username: str, **changes: Any) -> None:
        record = self.target(username)
        record.update(changes)
        record["updated_at"] = _now()
        self.save()

    def update_group(self, username: str, group_id: int, **changes: Any) -> None:
        record = self.group(username, group_id)
        if record is None:
            raise CheckpointError("Checkpoint does not contain this group.")
        record.update(changes)
        record["updated_at"] = _now()
        self.save()

    def summary(self, username: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.groups(username):
            status = str(item.get("status", "unknown"))
            counts[status] = counts.get(status, 0) + 1
        return counts

    def global_summary(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.targets():
            status = str(item.get("status", "unknown"))
            counts[status] = counts.get(status, 0) + 1
        return counts


class CheckpointLock:
    """Prevent two processes from writing the same checkpoint simultaneously."""

    def __init__(self, checkpoint_path: Path):
        self.path = checkpoint_path.with_name(checkpoint_path.name + ".lock")
        self.acquired = False

    @staticmethod
    def _pid_is_running(pid: int) -> bool:
        if pid <= 0:
            return False
        if os.name == "nt":
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
            kernel32.GetExitCodeProcess.restype = ctypes.c_int
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = ctypes.c_int
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return ctypes.get_last_error() == 5  # access denied means process exists
            try:
                exit_code = ctypes.c_ulong()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return True
                return exit_code.value == 259  # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def __enter__(self) -> "CheckpointLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"pid": os.getpid(), "created_at": _now()})
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            stale = False
            try:
                current = json.loads(self.path.read_text(encoding="utf-8"))
                pid = int(current.get("pid", -1))
                if pid <= 0:
                    raise ValueError("invalid lock pid")
                stale = not self._pid_is_running(pid)
            except Exception:  # noqa: BLE001 - malformed/old lock can be reclaimed
                try:
                    stale = time.time() - self.path.stat().st_mtime > 86400
                except OSError:
                    stale = True
            if not stale:
                raise CheckpointError("This checkpoint is locked by another running process.")
            self.path.unlink(missing_ok=True)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        self.acquired = True
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        if self.acquired:
            self.path.unlink(missing_ok=True)
            self.acquired = False
