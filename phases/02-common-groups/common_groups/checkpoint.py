"""Atomic, resumable JSON checkpoint for batch common-group lookups."""
from __future__ import annotations

import json
import os
import time
import ctypes
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .input_loader import LoadedInput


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


class Checkpoint:
    def __init__(self, path: Path, payload: dict[str, Any]):
        self.path = path
        self.payload = payload

    @classmethod
    def open(cls, path: Path, source: LoadedInput, resume: bool = True) -> "Checkpoint":
        path = path.expanduser().resolve()
        if path.exists() and resume:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise CheckpointError("Checkpoint is unreadable or contains invalid JSON.") from exc
            if not isinstance(payload, dict):
                raise CheckpointError("Checkpoint root must be a JSON object.")
            if payload.get("schema_version") != 1:
                raise CheckpointError("Unsupported checkpoint schema version.")
            if payload.get("input_sha256") != source.sha256:
                raise CheckpointError("Input file differs from the saved checkpoint; use --reset-checkpoint to start over.")
            saved_records = payload.get("records")
            if (
                not isinstance(saved_records, list)
                or len(saved_records) != len(source.records)
                or any(not isinstance(item, dict) for item in saved_records)
            ):
                raise CheckpointError("Checkpoint records do not match the input file.")
            for saved, current in zip(saved_records, source.records):
                if saved.get("row_number") != current.row_number or saved.get("username") != current.username:
                    raise CheckpointError("Checkpoint records do not match the current input rows.")
            payload["updated_at"] = _now()
            return cls(path, payload)

        records = []
        for item in source.records:
            records.append({
                "row_number": item.row_number,
                "username": item.username,
                "input_value": item.raw_value if item.status == "rejected" else None,
                "status": item.status,
                "reason_code": item.reason_code,
                "duplicate_of": item.duplicate_of,
                "attempts": 0,
                "result": None,
                "updated_at": _now(),
            })
        payload = {
            "schema_version": 1,
            "created_at": _now(),
            "updated_at": _now(),
            "input_file": source.path.name,
            "input_format": source.format,
            "input_sha256": source.sha256,
            "total": len(records),
            "records": records,
        }
        instance = cls(path, payload)
        instance.save()
        return instance

    def save(self) -> None:
        self.payload["updated_at"] = _now()
        _atomic_json(self.path, self.payload)

    def update_record(self, index: int, **changes: Any) -> None:
        record = self.payload["records"][index]
        record.update(changes)
        record["updated_at"] = _now()
        self.save()

    def pending_indices(self) -> list[int]:
        # Failed records are deliberately retried when the same input is resumed.
        return [i for i, record in enumerate(self.payload["records"]) if record.get("status") in {"pending", "in_progress", "failed"}]

    def summary(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for record in self.payload["records"]:
            status = str(record.get("status", "unknown"))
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
