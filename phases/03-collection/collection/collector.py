"""Resilient multi-target collection with method fallback and exports."""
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
    method_json_path,
    raw_messages_path,
    read_messages,
    target_json_path,
    target_jsonl_path,
    write_target_json,
    write_target_jsonl,
)

TRANSIENT_CODES = {
    "empty_search_page",
    "empty_user_lookup",
    "rate_limited",
    "rpc_timeout",
    "connection_error",
}
NON_FALLBACK_CODES = {"not_member", "group_unavailable", "target_unresolved"}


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


def method_sequence(settings: Settings) -> list[str]:
    """Primary method first; the other one follows when fallback is enabled."""
    primary = settings.method
    if not settings.fallback:
        return [primary]
    secondary = "history" if primary == "search" else "search"
    return [primary, secondary]


def _write_outputs(
    checkpoint: Checkpoint,
    settings: Settings,
    logger: logging.Logger,
    username: str,
    run_id: str | None,
) -> None:
    """Refresh the merged, JSONL and per-method exports for one target."""
    target = checkpoint.target(username)
    groups = checkpoint.groups(username)
    merged = build_target_payload(
        target, groups, settings.raw_dir,
        method=None, redact=settings.redact, run_id=run_id,
    )
    write_target_json(target_json_path(settings.output_dir, username), merged)
    write_target_jsonl(
        target_jsonl_path(settings.output_dir, username), groups, settings.raw_dir,
        username, redact=settings.redact,
    )
    for method in ("search", "history"):
        payload = build_target_payload(
            target, groups, settings.raw_dir,
            method=method, redact=settings.redact, run_id=run_id,
        )
        if payload["totals"]["messages"]:
            write_target_json(method_json_path(settings.output_dir, username, method), payload)
    logger.info(
        "Outputs refreshed; messages=%d groups=%d", merged["totals"]["messages"], merged["totals"]["groups"],
    )


async def collect_targets(
    client: Any,
    checkpoint: Checkpoint,
    logger: logging.Logger,
    settings: Settings,
    usernames: list[str],
    *,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Run one collection cycle over every requested target.

    A failure is isolated to its target/group; the cycle always reaches the end
    so a permanent run can retry only the unresolved work.
    """
    auth_error = False
    processed = 0
    for username in usernames:
        try:
            target = checkpoint.target(username)
        except CheckpointError:
            continue
        status = str(target.get("status") or "pending")
        if status == "skipped":
            continue
        if status == "success" and not settings.refresh:
            continue
        processed += 1
        logger.info("Target started; progress=%d/%d", processed, len(usernames))
        try:
            await _collect_target(client, checkpoint, logger, settings, username, run_id)
        except CollectionError as exc:
            if exc.code == "auth_error":
                auth_error = True
            checkpoint.update_target(
                username, status="failed", reason_code=exc.code, finished_at=_now(),
            )
            logger.error("Target failed; code=%s", exc.code)
        except Exception as exc:  # noqa: BLE001 - one target must not stop the batch
            code = _rpc_error_code(exc)
            if code == "auth_error":
                auth_error = True
            checkpoint.update_target(
                username, status="failed", reason_code=code, finished_at=_now(),
            )
            logger.error("Target failed; code=%s type=%s", code, type(exc).__name__)
        _write_outputs(checkpoint, settings, logger, username, run_id)
        if auth_error:
            logger.critical("Authentication failed; ending this cycle")
            break

    global_summary = checkpoint.global_summary()
    summary = {
        "targets": len(checkpoint.targets()),
        "success": global_summary.get("success", 0),
        "failed": global_summary.get("failed", 0),
        "pending": global_summary.get("pending", 0) + global_summary.get("in_progress", 0),
        "skipped": global_summary.get("skipped", 0),
        "messages": sum(int(group.get("collected", 0) or 0) for target in checkpoint.targets()
                        for group in target.get("groups", [])),
        "auth_error": auth_error,
    }
    logger.info(
        "Cycle finished; targets=%d success=%d failed=%d pending=%d skipped=%d messages=%d",
        summary["targets"], summary["success"], summary["failed"], summary["pending"],
        summary["skipped"], summary["messages"],
    )
    return summary


async def _collect_target(
    client: Any,
    checkpoint: Checkpoint,
    logger: logging.Logger,
    settings: Settings,
    username: str,
    run_id: str | None,
) -> None:
    target = checkpoint.target(username)
    group_hints = [int(group.get("group_id", 0) or 0) for group in checkpoint.groups(username)]

    if not target.get("uid"):
        logger.info("Resolving target profile")
        resolved = await resolve_target(
            client, username, timeout=settings.rpc_timeout, group_hints=group_hints,
        )
        checkpoint.update_target(
            username,
            uid=resolved.uid,
            access_hash=resolved.access_hash,
            identifier_type="numeric" if is_numeric_identifier(username) else "username",
            match_method=resolved.method,
            status="in_progress",
            reason_code=None,
            started_at=target.get("started_at") or _now(),
        )
        logger.info("Target resolved; method=%s", resolved.method)

    groups = checkpoint.groups(username)
    if not groups:
        checkpoint.update_target(username, status="skipped", reason_code="no_groups", finished_at=_now())
        return

    checkpoint.update_target(
        username, status="in_progress", reason_code=None,
        started_at=target.get("started_at") or _now(),
    )

    pending = checkpoint.pending_groups(username)
    for index, group in enumerate(pending, 1):
        group_id = int(group.get("group_id", 0) or 0)
        logger.info("Group started; progress=%d/%d group=%d", index, len(pending), group_id)
        await _collect_group(client, checkpoint, logger, settings, username, group_id, run_id)
        _write_outputs(checkpoint, settings, logger, username, run_id)

    groups = checkpoint.groups(username)
    statuses = [str(group.get("status") or "pending") for group in groups]
    if all(status == "success" for status in statuses):
        checkpoint.update_target(
            username, status="success", reason_code=None, finished_at=_now(),
        )
        logger.info("Target done; groups=%d", len(groups))
    elif any(status == "failed" for status in statuses):
        reason = next(
            (group.get("reason_code") for group in groups if group.get("status") == "failed"),
            "group_failed",
        )
        checkpoint.update_target(username, status="failed", reason_code=reason, finished_at=_now())
        logger.warning("Target incomplete; failed_groups=%d", statuses.count("failed"))
    else:
        checkpoint.update_target(username, status="pending", reason_code=None)


async def _collect_group(
    client: Any,
    checkpoint: Checkpoint,
    logger: logging.Logger,
    settings: Settings,
    username: str,
    group_id: int,
    run_id: str | None,
) -> None:
    """Collect one group, switching to the fallback method when needed."""
    methods = method_sequence(settings)
    last_reason: str | None = None
    tried = list((checkpoint.group(username, group_id) or {}).get("methods_tried") or [])

    for method in methods:
        if method not in tried:
            tried.append(method)
        attempts = int((checkpoint.group(username, group_id) or {}).get("attempts", 0) or 0)
        run_attempt = 0
        stop_methods = False
        while True:
            attempts += 1
            run_attempt += 1
            record = checkpoint.group(username, group_id) or {}
            switching = record.get("method_used") != method
            checkpoint.update_group(
                username, group_id,
                status="in_progress",
                attempts=attempts,
                methods_tried=tried,
                primary_method=settings.method,
                method_used=method,
                reason_code=None,
                started_at=record.get("started_at") or _now(),
                load_more_state=None if switching else record.get("load_more_state"),
                before_date=None if switching else record.get("before_date"),
            )
            try:
                added = await _collect_group_pages(
                    client, checkpoint, logger, settings,
                    username, group_id, method, run_id,
                )
            except CollectionError as exc:
                reason = exc.code
                last_reason = reason
                if reason == "auth_error":
                    raise
                if reason in TRANSIENT_CODES and run_attempt <= settings.max_retries:
                    delay = settings.retry_backoff * (2 ** max(0, run_attempt - 1))
                    logger.warning(
                        "Transient collection result; group=%d method=%s code=%s attempt=%d/%d wait=%.1fs",
                        group_id, method, reason, run_attempt, settings.max_retries + 1, delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                logger.warning(
                    "Method failed; group=%d method=%s code=%s", group_id, method, reason,
                )
                if reason in NON_FALLBACK_CODES:
                    stop_methods = True
                break
            except Exception as exc:  # noqa: BLE001 - per-group isolation is intentional
                reason = _rpc_error_code(exc)
                last_reason = reason
                if reason == "auth_error":
                    raise
                if _is_retryable(exc) and run_attempt <= settings.max_retries:
                    delay = settings.retry_backoff * (2 ** max(0, run_attempt - 1))
                    logger.warning(
                        "Temporary RPC error; group=%d method=%s code=%s attempt=%d/%d wait=%.1fs",
                        group_id, method, reason, run_attempt, settings.max_retries + 1, delay,
                    )
                    await asyncio.sleep(delay)
                    if reason == "connection_error":
                        try:
                            await client.close()
                            await client.connect()
                            logger.info("Connection restored; group=%d", group_id)
                        except Exception as reconnect_exc:  # noqa: BLE001
                            logger.warning("Reconnect failed; type=%s", type(reconnect_exc).__name__)
                    continue
                logger.warning(
                    "Method failed; group=%d method=%s code=%s type=%s",
                    group_id, method, reason, type(exc).__name__,
                )
                break
            else:
                total = int((checkpoint.group(username, group_id) or {}).get("collected", 0) or 0)
                if added > 0 or method == methods[-1] or not settings.fallback:
                    checkpoint.update_group(
                        username, group_id,
                        status="success",
                        reason_code=None,
                        method_used=method,
                        finished_at=_now(),
                    )
                    logger.info(
                        "Group done; group=%d method=%s messages=%d pages=%d",
                        group_id, method, total,
                        int((checkpoint.group(username, group_id) or {}).get("pages", 0) or 0),
                    )
                    return
                logger.warning(
                    "No messages via %s; trying fallback method; group=%d", method, group_id,
                )
                last_reason = "no_messages"
                break
        if stop_methods:
            break

    checkpoint.update_group(
        username, group_id,
        status="failed",
        reason_code=last_reason or "no_messages",
        finished_at=_now(),
    )
    logger.error("Group failed; group=%d code=%s", group_id, last_reason or "no_messages")


async def _collect_group_pages(
    client: Any,
    checkpoint: Checkpoint,
    logger: logging.Logger,
    settings: Settings,
    username: str,
    group_id: int,
    method: str,
    run_id: str | None,
) -> int:
    """Collect one group with one method, returning how many messages were added."""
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
    sender_hash = int(target.get("access_hash", 0) or 0)
    if sender_uid <= 0:
        raise CollectionError("The target profile was not resolved.", "target_unresolved")

    raw_path = raw_messages_path(settings.raw_dir, username, group_id)
    seen = {int(item.get("rid", 0) or 0) for item in read_messages(raw_path)}

    resuming = int(record.get("pages", 0) or 0) > 0
    state = decode_state(record.get("load_more_state")) if (resuming and method == "search") else None
    before_date = record.get("before_date") if (resuming and method == "history") else None
    if not resuming and method == "history" and settings.from_date:
        before_date = int(settings.from_date)
    stop_at = 0
    if settings.refresh and method == "history" and record.get("newest_date"):
        # Incremental crawl: stop once the previously known newest message is reached.
        stop_at = int(record.get("newest_date") or 0)
        before_date = None

    pages = int(record.get("pages", 0) or 0)
    collected = int(record.get("collected", 0) or 0)
    reported_total = int(record.get("reported_total", 0) or 0)
    scanned = int(record.get("scanned", 0) or 0)
    newest = int(record.get("newest_date", 0) or 0)
    oldest = int(record.get("oldest_date", 0) or 0)
    empty_streak = 0
    added_total = 0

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
                sender_access_hash=sender_hash,
                group_username=str(record.get("username") or handle.username or ""),
                group_type=int(record.get("group_type", 0) or 0),
                link_template=settings.message_link_template,
                private_link_template=settings.private_message_link_template,
            )
        else:
            page = await search_page(
                client,
                group_id=group_id,
                group_access_hash=handle.access_hash,
                sender_uid=sender_uid,
                load_more_state=state,
                timeout=settings.rpc_timeout,
                from_date=settings.from_date,
                since_date=settings.since_date,
                sender_access_hash=sender_hash,
                group_username=str(record.get("username") or handle.username or ""),
                group_type=int(record.get("group_type", 0) or 0),
                link_template=settings.message_link_template,
                private_link_template=settings.private_message_link_template,
            )

        fresh = [
            message for message in page.messages
            if int(message.get("rid", 0) or 0) not in seen
        ]
        append_messages(raw_path, fresh)
        seen.update(int(message.get("rid", 0) or 0) for message in fresh)
        added_total += len(fresh)
        collected += len(fresh)
        scanned += page.raw_entries
        pages += 1
        empty_streak = 0 if fresh else empty_streak + 1
        for message in fresh:
            date_value = int(message.get("date", 0) or 0)
            if date_value:
                newest = max(newest, date_value)
                oldest = date_value if not oldest else min(oldest, date_value)
        if page.reported_total:
            reported_total = page.reported_total
        if method == "history":
            before_date = page.before_date
        else:
            state = page.next_state

        truncated = bool(record.get("truncated"))
        if settings.max_messages and collected >= settings.max_messages:
            truncated = True
        if settings.max_pages and pages >= settings.max_pages:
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
            newest_date=newest or None,
            oldest_date=oldest or None,
            load_more_state=encode_state(state) if method == "search" else None,
            before_date=before_date if method == "history" else None,
            truncated=truncated,
        )
        logger.info(
            "Page collected; group=%d method=%s page=%d new=%d total=%d scanned=%d oldest=%s",
            group_id, method, pages, len(fresh), collected, scanned,
            _iso_date(page.oldest_date or before_date),
        )
        if pages % 25 == 0:
            logger.info(
                "Scan progress; group=%d method=%s pages=%d scanned=%d collected=%d oldest=%s",
                group_id, method, pages, scanned, collected, _iso_date(oldest),
            )

        if truncated:
            logger.warning(
                "Collection stopped at a configured cap; group=%d pages=%d total=%d",
                group_id, pages, collected,
            )
            return added_total
        if method == "history":
            if not page.before_date:
                return added_total
            if stop_at and page.oldest_date and page.oldest_date <= stop_at:
                logger.info("Incremental crawl reached the previous newest message; group=%d", group_id)
                return added_total
        else:
            if not page.next_state:
                return added_total
            if settings.since_date and page.oldest_date and page.oldest_date < int(settings.since_date):
                return added_total
        if page.raw_entries == 0:
            logger.warning("Empty page with a cursor; stopping group=%d", group_id)
            return added_total
        if settings.request_delay:
            await asyncio.sleep(settings.request_delay)
