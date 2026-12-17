"""Parallel, resumable join execution across multiple Bale sessions."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Callable

from .checkpoint import Checkpoint, CheckpointError
from .config import Settings
from .exports import append_result, build_progress, write_progress
from .input_loader import LoadedPlan
from .joiner import join_group
from .models import GroupTask, SessionAccount, now_iso

PERMANENT_RESULTS = {"INVITE_REQUIRED", "NOT_FOUND", "JOIN_NOT_CONFIRMED", "FORBIDDEN"}


class ManagerError(RuntimeError):
    """The manager cannot run with the given inputs."""


def _task(record: dict[str, Any]) -> GroupTask:
    return GroupTask(
        session=str(record.get("session") or ""),
        key=str(record.get("key") or ""),
        group_id=int(record.get("group_id") or 0) or None,
        username=str(record.get("username") or "") or None,
        title=str(record.get("title") or ""),
        access_hash=int(record.get("access_hash") or 0),
        origin=str(record.get("origin") or "") or None,
    )


class JoinManager:
    """Runs one worker per session; each worker owns its session queue."""

    def __init__(
        self,
        *,
        client_factory: Callable[[str], Any],
        plan: LoadedPlan,
        checkpoint: Checkpoint,
        accounts: list[SessionAccount],
        settings: Settings,
        logger: logging.Logger,
        progress_path: Path | None = None,
        results_path: Path | None = None,
    ):
        self.client_factory = client_factory
        self.plan = plan
        self.checkpoint = checkpoint
        self.accounts = accounts
        self.settings = settings
        self.logger = logger
        self.progress_path = progress_path or settings.progress_file
        self.results_path = results_path or settings.results_file
        self.started_at = now_iso()
        self._write_lock = asyncio.Lock()

    # ------------------------------------------------------------------ #
    # One cycle
    # ------------------------------------------------------------------ #

    async def run_cycle(self) -> dict[str, Any]:
        session_queues: dict[str, int] = {}
        for account in self.accounts:
            session_queues[account.name] = len(self.checkpoint.pending(account.name))
        total_pending = sum(session_queues.values())
        missing = [
            session.name for session in self.plan.sessions
            if session.enabled and self.checkpoint.pending(session.name)
            and session.name not in {account.name for account in self.accounts}
        ]
        for name in missing:
            self.logger.warning("Session has pending work but no usable token; session=%s", name)
        self.logger.info(
            "Cycle started; sessions=%d pending=%d workers=%d",
            len(self.accounts), total_pending, self.settings.max_workers,
        )
        if not self.accounts or total_pending == 0:
            self.write_progress(finished=False)
            return self.summary()

        semaphore = asyncio.Semaphore(max(1, self.settings.max_workers))
        tasks = [
            asyncio.create_task(self._worker(account, semaphore))
            for account in self.accounts
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for account, outcome in zip(self.accounts, results):
            if isinstance(outcome, Exception):
                self.logger.error(
                    "Worker crashed; session=%s type=%s", account.name, type(outcome).__name__,
                )
        self.write_progress(finished=False)
        summary = self.summary()
        self.logger.info(
            "Cycle finished; joined=%d already=%d dry_run=%d failed=%d rejected=%d pending=%d",
            summary["joined"], summary["already_member"], summary["dry_run"],
            summary["failed"], summary["rejected"], summary["pending"],
        )
        return summary

    # ------------------------------------------------------------------ #
    # One session worker
    # ------------------------------------------------------------------ #

    async def _worker(self, account: SessionAccount, semaphore: asyncio.Semaphore) -> None:
        async with semaphore:
            pending = self.checkpoint.pending(account.name)
            if not pending:
                return
            client = self.client_factory(account.token)
            try:
                await client.connect()
            except Exception as exc:  # noqa: BLE001 - one session must not stop the cycle
                self.logger.error(
                    "Session could not connect; session=%s type=%s", account.name, type(exc).__name__,
                )
                return
            try:
                for index, record in enumerate(pending, 1):
                    if self.settings.request_delay and index > 1:
                        await asyncio.sleep(self.settings.request_delay)
                    stop = await self._process_group(client, account, record, index, len(pending))
                    if stop:
                        break
            finally:
                try:
                    await client.close()
                except Exception:  # noqa: BLE001 - close is best-effort
                    pass

    # ------------------------------------------------------------------ #
    # One group
    # ------------------------------------------------------------------ #

    async def _process_group(
        self,
        client: Any,
        account: SessionAccount,
        record: dict[str, Any],
        index: int,
        total: int,
    ) -> bool:
        """Process one assignment; returns True when the session must stop."""
        task = _task(record)
        attempts = int(record.get("attempts") or 0)
        run_attempt = 0
        while True:
            attempts += 1
            run_attempt += 1
            self.checkpoint.update(
                account.name, task.key,
                status="in_progress",
                attempts=attempts,
                started_at=record.get("started_at") or now_iso(),
                reason_code=None,
            )
            result = await join_group(
                client, task,
                timeout=self.settings.rpc_timeout,
                dry_run=self.settings.dry_run,
            )
            self._log_result(account, task, result, attempts, index, total)
            self._append_result(account, task, result, attempts)
            await self._write_progress_async(finished=False)

            if result.success:
                self.checkpoint.update(
                    account.name, task.key,
                    status="success", result=result.status, reason_code=None,
                    finished_at=now_iso(),
                )
                return False
            if result.status == "AUTH_ERROR":
                self.checkpoint.update(
                    account.name, task.key,
                    status="failed", result="AUTH_ERROR", reason_code="auth_error",
                    finished_at=now_iso(),
                )
                self.logger.critical(
                    "Session authentication failed; stopping this session; session=%s", account.name,
                )
                return True
            if result.retryable and run_attempt <= self.settings.max_retries:
                wait = max(
                    float(result.retry_after or 0.0),
                    self.settings.retry_backoff * (2 ** max(0, run_attempt - 1)),
                )
                self.logger.warning(
                    "Retrying join; group=%s session=%s code=%s attempt=%d/%d wait=%.1fs",
                    task.group_id, account.name, result.status, run_attempt,
                    self.settings.max_retries + 1, wait,
                )
                await asyncio.sleep(wait)
                if result.status == "TRANSIENT":
                    try:
                        await client.close()
                        await client.connect()
                        self.logger.info("Session reconnected; session=%s", account.name)
                    except Exception as exc:  # noqa: BLE001 - next attempt reports it
                        self.logger.warning(
                            "Reconnect failed; session=%s type=%s", account.name, type(exc).__name__,
                        )
                continue

            status = "rejected" if result.status in PERMANENT_RESULTS else "failed"
            self.checkpoint.update(
                account.name, task.key,
                status=status, result=result.status,
                reason_code=result.status.casefold(), finished_at=now_iso(),
            )
            return False

    # ------------------------------------------------------------------ #
    # Progress / reporting
    # ------------------------------------------------------------------ #

    def summary(self) -> dict[str, Any]:
        summary = {
            "assigned": len(self.checkpoint.groups()),
            "joined": 0,
            "already_member": 0,
            "dry_run": 0,
            "failed": 0,
            "rejected": 0,
            "pending": 0,
        }
        for item in self.checkpoint.groups():
            status = str(item.get("status") or "pending")
            result = str(item.get("result") or "")
            if status == "success":
                if result == "JOINED":
                    summary["joined"] += 1
                elif result == "ALREADY_MEMBER":
                    summary["already_member"] += 1
                else:
                    summary["dry_run"] += 1
            elif status == "failed":
                summary["failed"] += 1
            elif status == "rejected":
                summary["rejected"] += 1
            else:
                summary["pending"] += 1
        summary["sessions"] = len(self.plan.sessions)
        return summary

    def progress_payload(self, *, finished: bool) -> dict[str, Any]:
        return build_progress(
            self.plan, self.checkpoint,
            started_at=self.started_at, dry_run=self.settings.dry_run, finished=finished,
        )

    def write_progress(self, *, finished: bool) -> None:
        write_progress(self.progress_path, self.progress_payload(finished=finished))

    async def _write_progress_async(self, *, finished: bool) -> None:
        # Serialize concurrent workers so the atomic progress file is not fought over.
        async with self._write_lock:
            self.write_progress(finished=finished)

    # ------------------------------------------------------------------ #
    # Logging / results
    # ------------------------------------------------------------------ #

    def _log_result(
        self, account: SessionAccount, task: GroupTask,
        result: Any, attempts: int, index: int, total: int,
    ) -> None:
        level = logging.INFO if result.success else logging.WARNING
        self.logger.log(
            level,
            "Group result; session=%s progress=%d/%d group=%s status=%s attempts=%d",
            account.name, index, total, task.group_id or task.username or task.key,
            result.status, attempts,
        )

    def _append_result(
        self, account: SessionAccount, task: GroupTask, result: Any, attempts: int,
    ) -> None:
        record = {
            "time": now_iso(),
            "session": account.name,
            "group_key": task.key,
            "group_id": task.group_id,
            "username": task.username,
            "title": task.title,
            "status": result.status,
            "detail": result.detail,
            "group_id_result": result.group_id,
            "attempts": attempts,
            "dry_run": self.settings.dry_run,
        }
        append_result(self.results_path, record)
