"""Resumable, rate-limited collection of one person's group messages."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .checkpoint import Checkpoint, CheckpointError, decode_state, encode_state
from .config import Settings
from .service import (
    CollectionError,
    ensure_group_handle,
    history_page,
    is_numeric_identifier,
    resolve_target,
    search_page,
)
from .storage import (
    append_messages,
    build_target_payload,
    raw_messages_path,
    read_messages,
    target_json_path,
    write_target_json,
)

# A lookup result that carries no final answer and is worth retrying in this run.
TRANSIENT_CODES = {
    "empty_search_page",
    "empty_user_lookup",
    "rate_limited",
    "rpc_timeout",
    "connection_error",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso_date(ms: Any) -> str:
    try:
        value = int(ms or 0)
        if value <= 0:
            return "-"
        return datetime.fromtimestamp(value / 1000, timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError, OverflowError):
        return "-"


def _rpc_error_code(exc: Exception) -> str:
    name = type(exc).__name__.casefold()
    message = str(exc).casefold()
    if isinstance(exc, TimeoutError) or "timeout" in name or "deadline" in name:
        return "rpc_timeout"
    if any(
        marker in name or marker in message
        for marker in ("unauthenticated", "permissiondenied", "permission denied", "authentication")
    ):
        return "auth_error"
    if isinstance(exc, (ConnectionError, OSError)) or any(
        token in name for token in ("unavailable", "connection", "transport")
    ):
        return "connection_error"
    try:
        code = exc.code()
        code_name = getattr(code, "name", str(code)).upper()
        if "RESOURCE_EXHAUSTED" in code_name:
            return "rate_limited"
        if "UNAUTHENTICATED" in code_name or "PERMISSION_DENIED" in code_name:
            return "auth_error"
        if "DEADLINE_EXCEEDED" in code_name:
            return "rpc_timeout"
        if "UNAVAILABLE" in code_name:
            return "connection_error"
    except Exception:  # noqa: BLE001 - optional SDK/gRPC metadata
        pass
    return "rpc_error"


def _is_retryable(exc: Exception) -> bool:
    return _rpc_error_code(exc) in {"rpc_timeout", "connection_error", "rate_limited"}


def _write_output(
    checkpoint: Checkpoint,
    logger: logging.Logger,
    settings: Settings,
    username: str,
    output_path: Path,
) -> dict[str, Any]:
    payload = build_target_payload(
        checkpoint.target(username),
        checkpoint.groups(username),
        settings.raw_dir,
        method=settings.method,
    )
    write_target_json(output_path, payload)
    logger.info(
        "Output refreshed; messages=%d groups=%d",
        payload["totals"]["messages"],
        payload["totals"]["groups"],
    )
    return payload


async def collect_target(
    client: Any,
    checkpoint: Checkpoint,
    logger: logging.Logger,
    settings: Settings,
    target_username: str,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Collect every pending group of one target, checkpointing after each page."""
    target = checkpoint.target(target_username)
    username = str(target["username"])
    if not target.get("uid"):
        logger.info("Resolving target profile")
        resolved = await resolve_target(
            client, username,
            timeout=settings.rpc_timeout,
            group_hints=[int(group.get("group_id", 0) or 0) for group in checkpoint.groups(username)],
        )
        checkpoint.update_target(
            username,
            uid=resolved.uid,
            identifier_type="numeric" if is_numeric_identifier(username) else "username",
            match_method=resolved.method,
            method=settings.method,
        )
        logger.info("Target resolved; method=%s", resolved.method)
    elif target.get("method") and target.get("method") != settings.method:
        logger.warning(
            "Collection strategy changed; method=%s previous=%s",
            settings.method, target.get("method"),
        )
        checkpoint.update_target(username, method=settings.method)

    if output_path is None:
        output_path = target_json_path(settings.output_dir, username)

    groups = checkpoint.groups(username)
    pending = checkpoint.pending_groups(username)
    if settings.method == "search":
        logger.warning(
            "Strategy 'search' is experimental; it falls back to a history scan "
            "when Bale returns no sender-filtered results"
        )
    logger.info(
        "Collection started; groups=%d resolved=%d pending=%d",
        len(groups), len(groups) - len(pending), len(pending),
    )

    stop_run = False
    for sequence, group in enumerate(pending, 1):
        group_id = int(group.get("group_id", 0) or 0)
        logger.info("Group started; progress=%d/%d group=%d", sequence, len(pending), group_id)
        attempts = int(group.get("attempts", 0) or 0)
        run_attempt = 0
        while True:
            attempts += 1
            run_attempt += 1
            checkpoint.update_group(
                username, group_id,
                status="in_progress",
                attempts=attempts,
                reason_code=None,
                started_at=group.get("started_at") or _now(),
            )
            try:
                await _collect_group(client, checkpoint, logger, settings, username, group_id)
            except CollectionError as exc:
                reason = exc.code
                if reason in TRANSIENT_CODES and run_attempt <= settings.max_retries:
                    delay = settings.retry_backoff * (2 ** max(0, run_attempt - 1))
                    logger.warning(
                        "Transient collection result; group=%d code=%s attempt=%d/%d wait=%.1fs",
                        group_id, reason, run_attempt, settings.max_retries + 1, delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                checkpoint.update_group(
                    username, group_id,
                    status="failed", reason_code=reason, finished_at=_now(),
                )
                logger.error("Group failed; group=%d code=%s", group_id, reason)
                if reason == "auth_error":
                    logger.critical("Collection paused: authentication failed")
                    stop_run = True
                break
            except Exception as exc:  # noqa: BLE001 - per-group isolation is intentional
                reason = _rpc_error_code(exc)
                if _is_retryable(exc) and run_attempt <= settings.max_retries:
                    delay = settings.retry_backoff * (2 ** max(0, run_attempt - 1))
                    logger.warning(
                        "Temporary RPC error; group=%d code=%s attempt=%d/%d wait=%.1fs",
                        group_id, reason, run_attempt, settings.max_retries + 1, delay,
                    )
                    await asyncio.sleep(delay)
                    if reason == "connection_error":
                        try:
                            await client.close()
                            await client.connect()
                            logger.info("Connection restored; group=%d", group_id)
                        except Exception as reconnect_exc:  # noqa: BLE001 - next call reports it
                            logger.warning("Reconnect failed; type=%s", type(reconnect_exc).__name__)
                    continue
                checkpoint.update_group(
                    username, group_id,
                    status="failed", reason_code=reason, finished_at=_now(),
                )
                logger.error("Group failed; group=%d code=%s type=%s", group_id, reason, type(exc).__name__)
                if reason == "auth_error":
                    logger.critical("Collection paused: authentication failed")
                    stop_run = True
                break
            else:
                record = checkpoint.group(username, group_id) or {}
                checkpoint.update_group(
                    username, group_id,
                    status="success", reason_code=None, finished_at=_now(),
                )
                logger.info(
                    "Group done; progress=%d/%d group=%d messages=%d pages=%d",
                    sequence, len(pending), group_id,
                    int(record.get("collected", 0) or 0),
                    int(record.get("pages", 0) or 0),
                )
                break

        _write_output(checkpoint, logger, settings, username, output_path)
        if stop_run:
            break
        if settings.request_delay:
            await asyncio.sleep(settings.request_delay)

    payload = _write_output(checkpoint, logger, settings, username, output_path)
    summary = checkpoint.summary(username)
    truncated = sum(1 for group in checkpoint.groups(username) if group.get("truncated"))
    result = {
        "groups": len(groups),
        "success": summary.get("success", 0),
        "failed": summary.get("failed", 0),
        "pending": summary.get("pending", 0) + summary.get("in_progress", 0),
        "truncated": truncated,
        "messages": payload["totals"]["messages"],
        "output": str(output_path),
    }
    logger.info(
        "Collection finished; groups=%d success=%d failed=%d pending=%d truncated=%d messages=%d",
        result["groups"], result["success"], result["failed"], result["pending"],
        result["truncated"], result["messages"],
    )
    return result


async def _collect_group(
    client: Any,
    checkpoint: Checkpoint,
    logger: logging.Logger,
    settings: Settings,
    username: str,
    group_id: int,
) -> None:
    """Collect one group page by page, persisting every page before continuing."""
    record = checkpoint.group(username, group_id)
    if record is None:
        raise CheckpointError("Checkpoint does not contain this group.")
    if record.get("is_member") is False:
        raise CollectionError("The account is not a member of this group.", "not_member")

    handle = await ensure_group_handle(
        client, group_id, int(record.get("access_hash", 0) or 0), timeout=settings.rpc_timeout,
    )
    if handle.is_member is False:
        raise CollectionError("The account is not a member of this group.", "not_member")
    checkpoint.update_group(
        username, group_id,
        access_hash=handle.access_hash,
        title=handle.title or record.get("title") or "",
    )

    target = checkpoint.target(username)
    sender_uid = int(target.get("uid", 0) or 0)
    if sender_uid <= 0:
        raise CollectionError("The target profile was not resolved.", "target_unresolved")

    raw_path = raw_messages_path(settings.raw_dir, username, group_id)
    seen = {int(item.get("rid", 0) or 0) for item in read_messages(raw_path)}

    # ``collect_target`` marks the group in_progress before this call, so the
    # stored page count (not the status) tells us whether there is progress.
    resuming = int(record.get("pages", 0) or 0) > 0
    method = settings.method
    state = decode_state(record.get("load_more_state")) if (resuming and method == "search") else None
    before_date = record.get("before_date") if (resuming and method == "history") else None
    if not resuming and method == "history" and settings.from_date:
        # Start scanning at FROM_DATE instead of the newest message.
        before_date = int(settings.from_date)
    pages = int(record.get("pages", 0) or 0)
    collected = int(record.get("collected", 0) or 0)
    reported_total = int(record.get("reported_total", 0) or 0)
    scanned = int(record.get("scanned", 0) or 0)
    empty_streak = 0

    while True:
        if method == "history":
            page = await history_page(
                client,
                group_id=group_id,
                group_access_hash=handle.access_hash,
                sender_uid=sender_uid,
                before_date=before_date,
                limit=settings.page_size,
                timeout=settings.rpc_timeout,
                since_date=settings.since_date,
            )
        else:
            page = await search_page(
                client,
                group_id=group_id,
                group_access_hash=handle.access_hash,
                sender_uid=sender_uid,
                load_more_state=state,
                timeout=settings.rpc_timeout,
            )

        # Bale's current sender filter returns nothing for a valid sender, and
        # the text search cannot enumerate a person's messages. When the first
        # search page is empty, continue with the reliable history scan.
        if method == "search" and pages == 0 and collected == 0 and page.raw_entries == 0:
            logger.warning(
                "Sender search returned no messages; switching to history scan; group=%d",
                group_id,
            )
            method = "history"
            state = None
            before_date = None
            checkpoint.update_group(
                username, group_id, method_used="history",
                load_more_state=None, before_date=None,
            )
            continue

        fresh = [
            message for message in page.messages
            if int(message.get("rid", 0) or 0) not in seen
        ]
        append_messages(raw_path, fresh)
        seen.update(int(message.get("rid", 0) or 0) for message in fresh)
        collected += len(fresh)
        scanned += page.raw_entries
        pages += 1
        empty_streak = 0 if fresh else empty_streak + 1
        if page.reported_total:
            reported_total = page.reported_total
        if method == "history":
            before_date = page.before_date
        else:
            state = page.next_state

        truncated = bool(record.get("truncated"))
        if settings.max_messages and collected >= settings.max_messages:
            truncated = True
        if pages >= settings.max_pages:
            truncated = True
        if settings.empty_page_limit and empty_streak >= settings.empty_page_limit:
            truncated = True

        checkpoint.update_group(
            username, group_id,
            status="in_progress",
            collected=collected,
            reported_total=reported_total,
            pages=pages,
            scanned=scanned,
            method_used=method,
            load_more_state=encode_state(state) if method == "search" else None,
            before_date=before_date if method == "history" else None,
            truncated=truncated,
        )
        logger.info(
            "Page collected; group=%d page=%d new=%d total=%d scanned=%d reported=%d skipped=%d raw=%d oldest=%s",
            group_id, pages, len(fresh), collected, scanned, reported_total,
            page.skipped, page.raw_entries, _iso_date(before_date),
        )
        if pages % 25 == 0:
            logger.info(
                "Scan progress; group=%d pages=%d scanned=%d collected=%d oldest=%s",
                group_id, pages, scanned, collected, _iso_date(before_date),
            )

        if truncated:
            if settings.empty_page_limit and empty_streak >= settings.empty_page_limit:
                logger.warning(
                    "No new messages in %d consecutive pages; stopping; group=%d scanned=%d collected=%d",
                    empty_streak, group_id, scanned, collected,
                )
            else:
                logger.warning(
                    "Collection stopped at a configured cap; group=%d pages=%d total=%d",
                    group_id, pages, collected,
                )
            return
        if method == "history":
            if not page.before_date:
                return
        elif not page.next_state:
            return
        if page.raw_entries == 0:
            # Defensive: a cursor without new entries would otherwise loop.
            logger.warning("Empty page with a cursor; stopping group=%d", group_id)
            return
        if settings.request_delay:
            await asyncio.sleep(settings.request_delay)
