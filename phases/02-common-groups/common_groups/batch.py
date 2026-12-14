"""Sequential batch processing with safe logs and per-record checkpoints."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from .checkpoint import Checkpoint
from .service import CommonGroupsError, find_common_groups, is_numeric_identifier

# A normal username that Bale cannot match is a permanent rejection.
PERMANENT_REJECTION_CODES = {"user_not_found", "ambiguous_user"}
# Lookups that carry no final answer and are worth retrying in this run.
TRANSIENT_LOOKUP_CODES = {"empty_user_lookup", "empty_mutual_groups", "missing_access_hash"}


def _rpc_error_code(exc: Exception) -> str:
    name = type(exc).__name__.casefold()
    message = str(exc).casefold()
    if isinstance(exc, TimeoutError) or "timeout" in name or "deadline" in name:
        return "rpc_timeout"
    if any(marker in name or marker in message for marker in ("unauthenticated", "permissiondenied", "permission denied", "authentication")):
        return "auth_error"
    if isinstance(exc, (ConnectionError, OSError)) or any(token in name for token in ("unavailable", "connection", "transport")):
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


async def process_batch(
    client: Any,
    checkpoint: Checkpoint,
    logger: logging.Logger,
    *,
    timeout: float,
    request_delay: float,
    max_retries: int,
    retry_backoff: float,
) -> dict[str, int]:
    records = checkpoint.payload["records"]
    total = len(records)

    for index, record in enumerate(records):
        row = int(record["row_number"])
        if record.get("status") == "rejected":
            logger.warning("Input rejected; row=%d code=%s", row, record.get("reason_code"))
            continue
        if record.get("status") == "duplicate":
            logger.info("Duplicate skipped; row=%d first_row=%s", row, record.get("duplicate_of"))
            continue

    pending = checkpoint.pending_indices()
    completed_before = total - len(pending)
    logger.info("Batch started; total=%d resolved=%d pending=%d", total, completed_before, len(pending))

    for sequence, index in enumerate(pending, 1):
        record = records[index]
        row = int(record["row_number"])
        username = str(record["username"])
        attempts = int(record.get("attempts", 0))
        run_attempt = 0
        stop_batch = False
        logger.info("Target started; progress=%d/%d row=%d", sequence, len(pending), row)

        while True:
            attempts += 1
            run_attempt += 1
            checkpoint.update_record(
                index,
                status="in_progress",
                reason_code=None,
                attempts=attempts,
                result=None,
            )
            try:
                result = await find_common_groups(client, username, timeout=timeout)
                checkpoint.update_record(
                    index,
                    status="success",
                    reason_code=None,
                    attempts=attempts,
                    result=result,
                )
                logger.info(
                    "Target done; row=%d groups=%d attempts=%d",
                    row, result["count"], attempts,
                )
                break
            except CommonGroupsError as exc:
                reason = exc.code
                # Bale intermittently returns an empty or ambiguous search result
                # for phone-number handles. Those rows must stay retryable
                # instead of being rejected permanently.
                numeric = is_numeric_identifier(username)
                transient = reason in TRANSIENT_LOOKUP_CODES or (numeric and reason == "ambiguous_user")
                permanent = reason in PERMANENT_REJECTION_CODES and not (
                    numeric and reason == "ambiguous_user"
                )
                if permanent:
                    checkpoint.update_record(index, status="rejected", reason_code=reason, attempts=attempts, result=None)
                    logger.warning("Target rejected; row=%d code=%s", row, reason)
                elif transient and run_attempt <= max_retries:
                    delay = retry_backoff * (2 ** max(0, run_attempt - 1))
                    logger.warning(
                        "Transient lookup result; row=%d code=%s attempt=%d/%d wait=%.1fs",
                        row, reason, run_attempt, max_retries + 1, delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                else:
                    checkpoint.update_record(index, status="failed", reason_code=reason, attempts=attempts, result=None)
                    logger.error("Target failed; row=%d code=%s", row, reason)
                break
            except Exception as exc:  # noqa: BLE001 - per-target isolation is intentional
                reason = _rpc_error_code(exc)
                if _is_retryable(exc) and run_attempt <= max_retries:
                    delay = retry_backoff * (2 ** max(0, run_attempt - 1))
                    logger.warning(
                        "Temporary RPC error; row=%d code=%s attempt=%d/%d wait=%.1fs",
                        row, reason, run_attempt, max_retries + 1, delay,
                    )
                    await asyncio.sleep(delay)
                    if reason == "connection_error":
                        # A dropped transport can be recovered without losing the batch checkpoint.
                        try:
                            await client.close()
                            await client.connect()
                            logger.info("Connection restored; row=%d", row)
                        except Exception as reconnect_exc:  # noqa: BLE001 - retry loop will classify next call
                            logger.warning("Reconnect failed; type=%s", type(reconnect_exc).__name__)
                    continue
                checkpoint.update_record(index, status="failed", reason_code=reason, attempts=attempts, result=None)
                logger.error("Target failed; row=%d code=%s type=%s", row, reason, type(exc).__name__)
                if reason == "auth_error":
                    logger.critical("Batch paused: authentication failed; remaining targets are pending")
                    stop_batch = True
                break

        if stop_batch:
            break
        if request_delay:
            await asyncio.sleep(request_delay)

    summary = checkpoint.summary()
    logger.info(
        "Batch finished; total=%d success=%d rejected=%d duplicate=%d failed=%d pending=%d",
        total, summary.get("success", 0), summary.get("rejected", 0),
        summary.get("duplicate", 0), summary.get("failed", 0), summary.get("pending", 0),
    )
    return summary
