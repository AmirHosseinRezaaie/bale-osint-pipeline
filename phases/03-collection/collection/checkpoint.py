"""Atomic, resumable per-target/per-group collection checkpoint."""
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

SCHEMA_VERSION = 1
PENDING_STATUSES = {"pending", "in_progress", "failed"}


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
        target: str,
        resume: bool = True,
    ) -> "Checkpoint":
        path = path.expanduser().resolve()
        if path.exists() and resume:
            payload = cls._load_existing(path)
            cls._validate(payload, source, target)
            payload["updated_at"] = _now()
            return cls(path, payload)

        record = source.record_for(target)
        payload = {
            "schema_version": SCHEMA_VERSION,
            "created_at": _now(),
            "updated_at": _now(),
            "input_file": source.path.name,
            "input_sha256": source.sha256,
            "targets": [cls._new_target(record.username, record.groups)],
        }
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

    @staticmethod
    def _validate(payload: dict[str, Any], source: Phase2Input, target: str) -> None:
        if payload.get("schema_version") != SCHEMA_VERSION:
            raise CheckpointError("Unsupported checkpoint schema version.")
        if payload.get("input_sha256") != source.sha256:
            raise CheckpointError(
                "Phase 02 export differs from the saved checkpoint; "
                "use --reset-checkpoint to start over."
            )
        targets = payload.get("targets")
        if not isinstance(targets, list) or not all(isinstance(item, dict) for item in targets):
            raise CheckpointError("Checkpoint targets are missing or malformed.")
        current = next(
            (item for item in targets if str(item.get("username", "")).casefold() == target.casefold()),
            None,
        )
        if current is None:
            raise CheckpointError("Checkpoint does not contain this target; use --reset-checkpoint.")
        groups = current.get("groups")
        if not isinstance(groups, list) or not all(isinstance(item, dict) for item in groups):
            raise CheckpointError("Checkpoint groups are missing or malformed.")
        expected = {group.group_id for group in source.groups_for(target)}
        saved = {int(item.get("group_id", 0) or 0) for item in groups}
        if expected != saved:
            raise CheckpointError(
                "Checkpoint groups do not match the Phase 02 export; use --reset-checkpoint."
            )

    @staticmethod
    def _new_target(username: str, groups: list[Any]) -> dict[str, Any]:
        return {
            "username": username,
            "uid": None,
            "identifier_type": None,
            "match_method": None,
            "updated_at": _now(),
            "groups": [
                {
                    "group_id": group.group_id,
                    "title": group.title,
                    "access_hash": group.access_hash,
                    "members_count": group.members_count,
                    "is_member": group.is_member,
                    "status": "pending",
                    "collected": 0,
                    "reported_total": 0,
                    "pages": 0,
                    "scanned": 0,
                    "method_used": None,
                    "load_more_state": None,
                    "before_date": None,
                    "attempts": 0,
                    "reason_code": None,
                    "truncated": False,
                    "started_at": None,
                    "finished_at": None,
                    "updated_at": _now(),
                }
                for group in groups
            ],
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
        # Failed and interrupted groups are deliberately retried on resume.
        return [
            item for item in self.groups(username)
            if item.get("status") in PENDING_STATUSES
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
