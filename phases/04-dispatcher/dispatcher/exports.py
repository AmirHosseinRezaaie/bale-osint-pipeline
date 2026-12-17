"""Plan exports, per-session queues and plan verification for Phase 04."""
from __future__ import annotations

import csv
import ctypes
import io
import json
import os
import time
from pathlib import Path
from typing import Any

from .models import DispatchPlan, SessionAssignment, sanitize_name


class PlanFileError(RuntimeError):
    """A plan cannot be written or verified safely."""


def _atomic_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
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


def plan_json(plan: DispatchPlan) -> str:
    return json.dumps(plan.to_dict(), ensure_ascii=False, indent=2) + "\n"


def write_plan(plan: DispatchPlan, plan_file: Path) -> Path:
    plan_file = plan_file.expanduser().resolve()
    _atomic_text(plan_file, plan_json(plan))
    return plan_file


def _queue_lines(assignment: SessionAssignment) -> str:
    lines = []
    for group in assignment.groups:
        record = group.queue_record() | {"key": group.key}
        lines.append(json.dumps(record, ensure_ascii=False))
    return "\n".join(lines) + ("\n" if lines else "")


def write_queues(plan: DispatchPlan, output_dir: Path) -> list[Path]:
    """Write one JSONL queue per non-empty session and remove stale queues."""
    queues_dir = output_dir / "queues"
    queues_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    expected: set[Path] = set()
    for assignment in plan.assignments:
        if not assignment.groups:
            continue
        path = queues_dir / f"{sanitize_name(assignment.session.name)}.jsonl"
        _atomic_text(path, _queue_lines(assignment))
        written.append(path)
        expected.add(path.resolve())
    for stale in queues_dir.glob("*.jsonl"):
        if stale.resolve() not in expected:
            try:
                stale.unlink()
            except OSError:
                pass
    return written


def write_assignments_csv(plan: DispatchPlan, output_dir: Path) -> Path:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["session", "group_key", "group_id", "username", "title", "origin"])
    for assignment in plan.assignments:
        for group in assignment.groups:
            writer.writerow([
                assignment.session.name,
                group.key,
                group.group_id or "",
                group.username or "",
                group.title,
                group.origin or "",
            ])
    for group in plan.unassigned:
        writer.writerow(["<unassigned>", group.key, group.group_id or "",
                         group.username or "", group.title, group.origin or ""])
    path = output_dir / "assignments.csv"
    _atomic_text(path, buffer.getvalue())
    return path


def load_plan(plan_file: Path) -> dict[str, Any]:
    plan_file = plan_file.expanduser().resolve()
    if not plan_file.is_file():
        raise PlanFileError("Plan file was not found.")
    try:
        payload = json.loads(plan_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PlanFileError("Plan file is unreadable or invalid JSON.") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise PlanFileError("Unsupported plan schema version.")
    return payload


def verify_plan(
    plan_file: Path,
    *,
    groups_fingerprint: str,
    sessions_fingerprint: str,
    max_groups_per_session: int,
    reserved_slots: int,
    strategy: str,
) -> tuple[bool, list[str]]:
    """Check that an existing plan still matches the current inputs and constraints."""
    payload = load_plan(plan_file)
    reasons: list[str] = []
    inputs = payload.get("inputs") or {}
    constraints = payload.get("constraints") or {}
    if inputs.get("groups_sha256") != groups_fingerprint:
        reasons.append("groups file changed")
    if inputs.get("sessions_sha256") != sessions_fingerprint:
        reasons.append("sessions manifest changed")
    if constraints.get("max_groups_per_session") != max_groups_per_session:
        reasons.append("max_groups_per_session changed")
    if constraints.get("reserved_slots") != reserved_slots:
        reasons.append("reserved_slots changed")
    if payload.get("strategy") != strategy:
        reasons.append("strategy changed")
    if payload.get("status") != "ok":
        reasons.append(f"plan status is {payload.get('status')}")
    return (not reasons, reasons)


def plan_summary(plan: DispatchPlan) -> dict[str, Any]:
    return {
        "plan_id": plan.plan_id,
        "status": plan.status,
        "strategy": plan.strategy,
        "limit": plan.limit,
        "reserved": plan.reserved,
        "overflow": plan.overflow,
        "groups": plan.total_count,
        "assigned": plan.assigned_count,
        "unassigned": len(plan.unassigned),
        "sessions": [
            {
                "name": assignment.session.name,
                "assigned": assignment.load,
                "capacity": assignment.session.capacity(plan.limit, plan.reserved),
                "enabled": assignment.session.enabled,
            }
            for assignment in plan.assignments
        ],
    }


class PlanLock:
    """Prevent two planners writing the same plan file simultaneously."""

    def __init__(self, plan_file: Path):
        self.path = plan_file.with_name(plan_file.name + ".lock")
        self.acquired = False

    def __enter__(self) -> "PlanLock":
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
                raise PlanFileError("This plan file is locked by another process.")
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
        # On Windows os.kill(pid, 0) terminates the process, so query the handle.
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        kernel32.GetExitCodeProcess.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied means it exists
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
