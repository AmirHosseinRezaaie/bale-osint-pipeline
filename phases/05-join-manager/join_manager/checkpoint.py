"""Atomic checkpoint for Phase 05 (joined groups per session)."""
from __future__ import annotations

import ctypes
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .input_loader import LoadedPlan
from .models import GroupTask

SCHEMA_VERSION = 1
PENDING_STATUSES = {"pending", "in_progress", "failed"}
SUCCESS_STATUSES = {"success"}
REJECTED_STATUSES = {"rejected"}


class CheckpointError(RuntimeError):
    """Checkpoint cannot be resumed or written safely."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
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
        plan: LoadedPlan,
        *,
        resume: bool = True,
        reset: bool = False,
        allow_plan_change: bool = False,
    ) -> "Checkpoint":
        path = path.expanduser().resolve()
        if path.exists() and resume and not reset:
            payload = cls._load_existing(path)
            if payload.get("schema_version") != SCHEMA_VERSION:
                raise CheckpointError("Unsupported checkpoint schema version.")
            if payload.get("plan_id") != plan.plan_id:
                if not allow_plan_change:
                    raise CheckpointError(
                        "Dispatch plan changed since the last run; "
                        "use --reset-checkpoint or --allow-plan-change."
                    )
                payload = cls._merge_plan(payload, plan)
            payload["updated_at"] = _now()
            instance = cls(path, payload)
            instance.save()
            return instance

        payload = {
            "schema_version": SCHEMA_VERSION,
            "created_at": _now(),
            "updated_at": _now(),
            "plan_file": plan.path.name,
            "plan_id": plan.plan_id,
            "plan_sha256": plan.sha256,
            "sessions": [session.name for session in plan.sessions],
            "groups": [
                cls._record(task)
                for session in plan.sessions
                for task in session.groups
            ],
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
        if not isinstance(payload.get("groups"), list):
            raise CheckpointError("Checkpoint groups are missing or malformed.")
        return payload

    @classmethod
    def _merge_plan(cls, payload: dict[str, Any], plan: LoadedPlan) -> dict[str, Any]:
        existing = {
            (str(item.get("session")), str(item.get("key"))): item
            for item in payload.get("groups", [])
            if isinstance(item, dict)
        }
        merged: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for session in plan.sessions:
            for task in session.groups:
                identity = (task.session, task.key)
                if identity in seen:
                    continue
                seen.add(identity)
                merged.append(existing.get(identity) or cls._record(task))
        payload.update({
            "plan_file": plan.path.name,
            "plan_id": plan.plan_id,
            "plan_sha256": plan.sha256,
            "sessions": [session.name for session in plan.sessions],
            "groups": merged,
            "updated_at": _now(),
        })
        return payload

    @staticmethod
    def _record(task: GroupTask) -> dict[str, Any]:
        return {
            "session": task.session,
            "key": task.key,
            "group_id": task.group_id,
            "username": task.username,
            "title": task.title,
            "access_hash": task.access_hash,
            "origin": task.origin,
            "status": "pending",
            "result": None,
            "reason_code": None,
            "attempts": 0,
            "started_at": None,
            "finished_at": None,
            "updated_at": _now(),
        }

    # ------------------------------------------------------------------ #
    # Persistence / access
    # ------------------------------------------------------------------ #

    def save(self) -> None:
        self.payload["updated_at"] = _now()
        _atomic_json(self.path, self.payload)

    def groups(self) -> list[dict[str, Any]]:
        return list(self.payload.get("groups", []))

    def group(self, session: str, key: str) -> dict[str, Any] | None:
        for item in self.payload.get("groups", []):
            if str(item.get("session")) == session and str(item.get("key")) == key:
                return item
        return None

    def update(self, session: str, key: str, **changes: Any) -> None:
        record = self.group(session, key)
        if record is None:
            raise CheckpointError("Checkpoint does not contain this group assignment.")
        record.update(changes)
        record["updated_at"] = _now()
        self.save()

    def pending(self, session: str | None = None) -> list[dict[str, Any]]:
        return [
            item for item in self.payload.get("groups", [])
            if item.get("status") in PENDING_STATUSES
            and (session is None or str(item.get("session")) == session)
        ]

    def session_groups(self, session: str) -> list[dict[str, Any]]:
        return [
            item for item in self.payload.get("groups", [])
            if str(item.get("session")) == session
        ]

    def summary(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.payload.get("groups", []):
            status = str(item.get("status") or "unknown")
            counts[status] = counts.get(status, 0) + 1
        return counts

    def result_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.payload.get("groups", []):
            result = item.get("result")
            if result:
                counts[str(result)] = counts.get(str(result), 0) + 1
        return counts

    def session_summary(self, session: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.session_groups(session):
            status = str(item.get("status") or "unknown")
            counts[status] = counts.get(status, 0) + 1
            result = item.get("result")
            if result:
                counts[str(result)] = counts.get(str(result), 0) + 1
        return counts


class CheckpointLock:
    """Prevent two managers writing the same checkpoint simultaneously."""

    def __init__(self, checkpoint_path: Path):
        self.path = checkpoint_path.with_name(checkpoint_path.name + ".lock")
        self.acquired = False

    def __enter__(self) -> "CheckpointLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"pid": os.getpid(), "created_at": time.time()})
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            stale = False
            try:
                current = json.loads(self.path.read_text(encoding="utf-8"))
                pid = int(current.get("pid", -1))
                if pid <= 0:
                    raise ValueError("invalid pid")
                stale = not _pid_is_running(pid)
            except Exception:  # noqa: BLE001 - malformed lock is reclaimable
                stale = True
            if not stale:
                raise CheckpointError("This checkpoint is locked by another process.")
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
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return True
            return exit_code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
