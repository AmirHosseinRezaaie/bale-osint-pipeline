"""Command-line interface for Phase 03: batch message collection."""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .auth import login
from .checkpoint import Checkpoint, CheckpointError, CheckpointLock
from .collector import collect_targets
from .config import (
    ENV_FILE,
    MAX_HISTORY_PAGE_SIZE,
    REDACTION_RULES,
    TOKEN_FILE,
    Settings,
    load_token,
)
from .input_loader import InputFileError, Phase2Input, load_phase2_json
from .logging_setup import configure_logging
from .service import (
    CollectionError,
    diagnose_search,
    ensure_group_handle,
    normalize_username,
    resolve_target,
    sample_content_variants,
)
from .storage import (
    build_target_payload,
    purge_outputs,
    target_json_path,
    write_target_json,
)
from .users_loader import load_users_file, merge_usernames, phase2_usernames


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="collection",
        description="Collect public messages of one target, a users file, or a whole Phase 02 export.",
    )
    parser.add_argument("target", nargs="?", help="Bale username, for example @sample_user_01")
    parser.add_argument("--input", help="Phase 02 common_groups.json; defaults to INPUT_FILE")
    parser.add_argument("--users-file", help="TXT/CSV/XLSX file with one username per row (no limit)")
    parser.add_argument("--all", action="store_true", help="Queue every user from the Phase 02 export")
    parser.add_argument("--group", action="append", default=[], help="Restrict to a group id (repeatable)")
    parser.add_argument("--method", choices=("search", "history"), help="Primary collection strategy")
    parser.add_argument("--no-fallback-history", action="store_true",
                        help="Do not switch to the other method when the primary one yields nothing")
    parser.add_argument("--page-size", type=int, help="Messages per history request (max 40)")
    parser.add_argument("--max-pages", type=int,
                        help="Page cap per group; 0 means no cap")
    parser.add_argument("--max-messages", type=int, help="Message cap per group; 0 means no cap")
    parser.add_argument("--from-date", help="Start scanning at this UTC date (YYYY-MM-DD)")
    parser.add_argument("--since-date", help="Stop scanning at this UTC date (YYYY-MM-DD)")
    parser.add_argument("--empty-page-limit", type=int,
                        help="Stop a group after N consecutive pages without new messages (0 = never)")
    parser.add_argument("--timeout", type=float, help="RPC timeout in seconds")
    parser.add_argument("--delay", type=float, help="Delay between pages in seconds")
    parser.add_argument("--refresh", action="store_true",
                        help="Re-check successful targets/groups and append only new messages")
    parser.add_argument("--watch", action="store_true",
                        help="Keep retrying unresolved targets until everything is collected")
    parser.add_argument("--cycles", type=int, help="Maximum watch cycles; 0 means endless")
    parser.add_argument("--cycle-delay", type=float, help="Seconds between watch cycles")
    parser.add_argument("--allow-input-change", action="store_true",
                        help="Accept a changed Phase 02 export without resetting the checkpoint")
    parser.add_argument("--reset-checkpoint", action="store_true", help="Start over and replace the checkpoint")
    parser.add_argument("--redact", help="Comma list of phone,mention,url applied to exports")
    parser.add_argument("--purge", action="store_true", help="Delete old exports/raw files and exit")
    parser.add_argument("--older-than", type=int, help="Retention window in days for --purge")
    parser.add_argument("--list-groups", action="store_true", help="Only list a single target's mutual groups")
    parser.add_argument("--search-diagnostics", action="store_true",
                        help="Probe Bale search filters and print counts only (requires one --group)")
    parser.add_argument("--probe-text", help="Optional known phrase for --search-diagnostics")
    parser.add_argument("--content-diagnostics", action="store_true",
                        help="Sample history pages and count content variants (no text saved)")
    parser.add_argument("--sample-pages", type=int, default=3, help="Pages to sample for --content-diagnostics")
    parser.add_argument("--login", action="store_true", help="Sign in to the Phase 3 Bale account")
    parser.add_argument("--phone", help="International phone number for sign-in")
    parser.add_argument("--no-save", action="store_true", help="Keep the login token in memory only")
    parser.add_argument("--json-out", help="Only for a single target: write the merged JSON to this path")
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging")
    return parser


def _parse_date(value: str) -> int:
    try:
        moment = datetime.strptime(value.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise CollectionError("Dates must use the YYYY-MM-DD format.") from exc
    return int(moment.timestamp() * 1000)


def _parse_redaction(value: str) -> tuple[str, ...]:
    rules = tuple(item.strip().lower() for item in value.split(",") if item.strip())
    unknown = [rule for rule in rules if rule not in REDACTION_RULES]
    if unknown:
        raise CollectionError(f"--redact supports only: {', '.join(REDACTION_RULES)}")
    return tuple(dict.fromkeys(rules))


def _apply_overrides(settings: Settings, args: argparse.Namespace) -> Settings:
    if args.page_size is not None and not 1 <= args.page_size <= 500:
        raise CollectionError("--page-size must be between 1 and 500.")
    if args.max_pages is not None and args.max_pages < 0:
        raise CollectionError("--max-pages must be zero (no cap) or positive.")
    if args.max_messages is not None and args.max_messages < 0:
        raise CollectionError("--max-messages must be zero or positive.")
    if args.empty_page_limit is not None and args.empty_page_limit < 0:
        raise CollectionError("--empty-page-limit must be zero or positive.")
    if args.timeout is not None and args.timeout <= 0:
        raise CollectionError("--timeout must be greater than zero.")
    if args.delay is not None and args.delay < 0:
        raise CollectionError("--delay must be zero or positive.")
    if args.cycles is not None and args.cycles < 0:
        raise CollectionError("--cycles must be zero (endless) or positive.")
    if args.cycle_delay is not None and args.cycle_delay < 0:
        raise CollectionError("--cycle-delay must be zero or positive.")
    for flag, value in (("from-date", args.from_date), ("since-date", args.since_date)):
        if value is not None and not value.strip():
            raise CollectionError(f"--{flag} must be a YYYY-MM-DD date.")

    changes: dict[str, Any] = {}
    if args.method:
        changes["method"] = args.method
    if args.page_size is not None:
        changes["page_size"] = min(args.page_size, MAX_HISTORY_PAGE_SIZE)
    if args.max_pages is not None:
        changes["max_pages"] = args.max_pages
    if args.max_messages is not None:
        changes["max_messages"] = args.max_messages
    if args.empty_page_limit is not None:
        changes["empty_page_limit"] = args.empty_page_limit
    if args.timeout is not None:
        changes["rpc_timeout"] = args.timeout
    if args.delay is not None:
        changes["request_delay"] = args.delay
    if args.from_date is not None:
        changes["from_date"] = _parse_date(args.from_date)
    if args.since_date is not None:
        changes["since_date"] = _parse_date(args.since_date)
    if args.no_fallback_history:
        changes["fallback"] = False
    if args.refresh:
        changes["refresh"] = True
    if args.watch:
        changes["watch"] = True
    if args.cycles is not None:
        changes["max_cycles"] = args.cycles
    if args.cycle_delay is not None:
        changes["cycle_delay"] = args.cycle_delay
    if args.allow_input_change:
        changes["allow_input_change"] = True
    if args.redact is not None:
        changes["redact"] = _parse_redaction(args.redact)
    if args.older_than is not None:
        if args.older_than < 0:
            raise CollectionError("--older-than must be zero or positive.")
        changes["retention_days"] = args.older_than

    updated = replace(settings, **changes) if changes else settings
    if updated.from_date and updated.since_date and updated.from_date <= updated.since_date:
        raise CollectionError("--from-date must be newer than --since-date.")
    return updated


def _build_queue(source: Phase2Input, args: argparse.Namespace) -> tuple[list[str], int]:
    """Return the ordered, deduplicated queue plus the rejected-row count."""
    groups: list[list[str]] = []
    rejected = 0
    if args.target:
        groups.append([normalize_username(args.target)])
    if args.users_file:
        loaded = load_users_file(Path(args.users_file))
        groups.append(loaded.usernames)
        rejected += len(loaded.rejected)
    if args.all:
        groups.append(phase2_usernames(source))
    usernames = merge_usernames(*groups)
    if not usernames:
        raise CollectionError("Provide a target, --users-file, or --all.")
    return usernames, rejected


async def _run_batch(
    *,
    source: Phase2Input,
    checkpoint_path: Path,
    usernames: list[str],
    token: str,
    settings: Settings,
    logger: Any,
    run_id: str,
    users_file: str | None,
    reset_checkpoint: bool,
) -> tuple[dict[str, Any], Checkpoint]:
    with CheckpointLock(checkpoint_path):
        checkpoint = Checkpoint.open(
            checkpoint_path, source, usernames,
            resume=settings.resume and not reset_checkpoint,
            allow_input_change=settings.allow_input_change,
            refresh=settings.refresh,
            users_file=users_file,
            run_id=run_id,
        )
        logger.info(
            "Checkpoint ready; targets=%d pending=%d summary=%s",
            len(checkpoint.targets()), len(checkpoint.pending_targets()),
            checkpoint.global_summary(),
        )
        from bale import BaleClient

        client = BaleClient(token)
        try:
            logger.info("Connecting to Bale for collection")
            await client.connect()
            logger.info("Bale connection established")
            cycles = 0
            while True:
                cycles += 1
                logger.info("Cycle started; number=%d pending_targets=%d", cycles, len(checkpoint.pending_targets()))
                summary = await collect_targets(
                    client, checkpoint, logger, settings, usernames, run_id=run_id,
                )
                pending = checkpoint.pending_targets()
                if not pending:
                    break
                if not settings.watch:
                    logger.warning("Unresolved targets remain; rerun or use --watch")
                    break
                if settings.max_cycles and cycles >= settings.max_cycles:
                    logger.warning("Reached --cycles limit; stopping with %d pending", len(pending))
                    break
                logger.info(
                    "Waiting %.1fs before the next cycle; pending=%d",
                    settings.cycle_delay, len(pending),
                )
                await asyncio.sleep(settings.cycle_delay)
                if not client.is_connected():
                    logger.info("Reconnecting to Bale")
                    await client.connect()
        finally:
            await client.close()
    return summary, checkpoint


async def _run_search_diagnostics(
    *, token: str, target: str, group: Any, timeout: float, logger: Any,
    probe_text: str | None = None,
) -> list[dict[str, int | str | bool]]:
    from bale import BaleClient

    client = BaleClient(token)
    try:
        logger.info("Connecting to Bale for search diagnostics")
        await client.connect()
        resolved = await resolve_target(client, target, timeout=timeout, group_hints=[int(group.group_id)])
        handle = await ensure_group_handle(
            client, int(group.group_id), int(group.access_hash or 0), timeout=timeout,
        )
        if handle.is_member is False:
            raise CollectionError("The account is not a member of the selected group.", "not_member")
        return await diagnose_search(
            client, group_id=int(group.group_id), group_access_hash=handle.access_hash,
            sender_uid=resolved.uid, probe_text=probe_text, timeout=timeout,
        )
    finally:
        await client.close()


async def _run_content_diagnostics(
    *, token: str, target: str, group: Any, pages: int, timeout: float, logger: Any,
) -> dict[str, int]:
    from bale import BaleClient

    client = BaleClient(token)
    try:
        logger.info("Connecting to Bale for content diagnostics")
        await client.connect()
        handle = await ensure_group_handle(
            client, int(group.group_id), int(group.access_hash or 0), timeout=timeout,
        )
        return await sample_content_variants(
            client, group_id=int(group.group_id), group_access_hash=handle.access_hash,
            pages=pages, timeout=timeout,
        )
    finally:
        await client.close()


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    token: str | None = None
    try:
        if args.phone and not args.login:
            raise CollectionError("--phone requires --login.")
        if args.no_save and not args.login:
            raise CollectionError("--no-save requires --login.")
        if args.list_groups and args.reset_checkpoint:
            raise CollectionError("--list-groups does not use a checkpoint.")
        if args.search_diagnostics and args.reset_checkpoint:
            raise CollectionError("--search-diagnostics does not use a checkpoint.")
        if args.probe_text and not args.search_diagnostics:
            raise CollectionError("--probe-text requires --search-diagnostics.")
        if args.json_out and (args.users_file or args.all):
            raise CollectionError("--json-out is only available for a single target.")

        settings = _apply_overrides(Settings.from_environment(), args)
        logger = configure_logging(
            settings.log_file,
            "DEBUG" if args.verbose else settings.log_level,
            settings.log_max_bytes,
            settings.log_backup_count,
        )
        run_id = uuid.uuid4().hex[:10]
        logger.info("Run started; run_id=%s", run_id)

        if args.purge:
            days = settings.retention_days
            if days <= 0:
                raise CollectionError("--purge requires --older-than (or RETENTION_DAYS).")
            deleted = purge_outputs(settings.output_dir, settings.raw_dir, days)
            print(f"Purged {len(deleted)} file(s) older than {days} day(s).")
            return 0

        if args.login:
            token = login(args.phone, save=not args.no_save)
            logger.info("Independent Bale login completed; token_saved=%s", not args.no_save)
            if not args.target and not args.users_file and not args.all:
                print(
                    "Login successful. Token saved for this phase."
                    if not args.no_save else
                    "Login successful. Token was not saved."
                )
                return 0

        input_path = Path(args.input).expanduser() if args.input else settings.input_file
        source = load_phase2_json(input_path)
        if args.group:
            wanted = {int(value) for value in args.group}
            source = source.restrict_to(wanted)

        usernames, rejected = _build_queue(source, args)
        if rejected:
            logger.warning("Users file rows rejected; count=%d", rejected)

        if args.list_groups:
            if len(usernames) != 1:
                raise CollectionError("--list-groups requires exactly one target.")
            target = normalize_username(usernames[0])
            groups = source.groups_for(target) if source.has_user(target) else []
            print(f"Target: @{target}")
            print(f"Mutual groups: {len(groups)}")
            for index, group in enumerate(groups, 1):
                suffix = " (not a member)" if group.is_member is False else ""
                print(f"{index}. {group.label}  id={group.group_id}{suffix}")
            return 0

        if args.content_diagnostics:
            if len(usernames) != 1 or not args.group:
                raise CollectionError("--content-diagnostics requires one target and one --group.")
            target = normalize_username(usernames[0])
            if not source.has_user(target):
                raise InputFileError("Target was not found in the Phase 02 export.")
            groups = [group for group in source.groups_for(target) if group.group_id in {int(v) for v in args.group}]
            if not groups:
                raise InputFileError("None of the requested group ids belong to this target.")
            token = token or load_token()
            if not token:
                raise CollectionError("Phase 3 token not found. Run: python -m collection --login")
            counts = asyncio.run(_run_content_diagnostics(
                token=token, target=target, group=groups[0],
                pages=args.sample_pages, timeout=settings.rpc_timeout, logger=logger,
            ))
            print("Content diagnostics (counts only; no message content is saved):")
            for key, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
                print(f"  {key}: {count}")
            return 0

        if args.search_diagnostics:
            if len(usernames) != 1 or len(args.group) != 1:
                raise CollectionError("--search-diagnostics requires one target and exactly one --group.")
            target = normalize_username(usernames[0])
            if not source.has_user(target):
                raise InputFileError("Target was not found in the Phase 02 export.")
            group = next(
                (item for item in source.groups_for(target) if item.group_id == int(args.group[0])), None,
            )
            if group is None:
                raise InputFileError("The requested group id does not belong to this target.")
            token = token or load_token()
            if not token:
                raise CollectionError("Phase 3 token not found. Run: python -m collection --login")
            rows = asyncio.run(_run_search_diagnostics(
                token=token, target=target, group=group,
                timeout=settings.rpc_timeout, logger=logger, probe_text=args.probe_text,
            ))
            print("Search diagnostics (counts only; no message content is saved):")
            for row in rows:
                print(
                    "  {variant}: raw={raw} reported={reported_total} "
                    "sender={sender_matches} group={group_matches} "
                    "sender+group={sender_and_group_matches} cursor={has_cursor}".format(**row)
                )
            return 0

        checkpoint_path = settings.checkpoint_file.resolve()
        protected = {
            ENV_FILE.resolve(),
            TOKEN_FILE.resolve(),
            settings.log_file.resolve(),
            input_path.resolve(),
        }
        if checkpoint_path in protected:
            raise CollectionError("The checkpoint path must not overwrite the input, environment, token or log file.")
        if args.json_out:
            output_override = Path(args.json_out).expanduser().resolve()
            if output_override in protected or output_override == checkpoint_path:
                raise CollectionError("The output path must not overwrite the input, environment, token or log file.")

        token = token or load_token()
        if not token:
            raise CollectionError("Phase 3 token not found. Run: python -m collection --login")

        print(f"Queued targets: {len(usernames)}")
        if rejected:
            print(f"Rejected users-file rows: {rejected}")
        logger.info("Queue ready; targets=%d rejected_rows=%d", len(usernames), rejected)

        summary, checkpoint = asyncio.run(_run_batch(
            source=source,
            checkpoint_path=checkpoint_path,
            usernames=usernames,
            token=token,
            settings=settings,
            logger=logger,
            run_id=run_id,
            users_file=Path(args.users_file).name if args.users_file else None,
            reset_checkpoint=args.reset_checkpoint,
        ))

        if args.json_out:
            target = normalize_username(usernames[0])
            payload = build_target_payload(
                checkpoint.target(target), checkpoint.groups(target), settings.raw_dir,
                method=None, redact=settings.redact, run_id=run_id,
            )
            custom = write_target_json(Path(args.json_out).expanduser(), payload)
            print(f"JSON: {custom}")

        print("Collection summary:")
        print(f"  targets:    {summary['targets']}")
        print(f"  successful: {summary['success']}")
        print(f"  failed:     {summary['failed']}")
        print(f"  pending:    {summary['pending']}")
        print(f"  skipped:    {summary['skipped']}")
        print(f"  messages:   {summary['messages']}")
        print(f"Outputs: {settings.output_dir / 'messages'}")
        print(f"Checkpoint: {checkpoint_path}")
        if summary["failed"] or summary["pending"]:
            logger.warning("Collection incomplete; rerun or use --watch")
            return 2
        logger.info("Run completed; run_id=%s", run_id)
        return 0
    except KeyboardInterrupt:
        print("Run interrupted by user.", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI boundary intentionally redacts RPC details
        logger = logging.getLogger("bale_collection")
        if logger.handlers:
            logger.error("Run failed; error_type=%s", type(exc).__name__)
        if isinstance(exc, (CollectionError, CheckpointError, InputFileError, ValueError)):
            message = str(exc)
        else:
            message = f"Unexpected error ({type(exc).__name__}). Sensitive details were omitted."
        print(f"ERROR: {message}", file=sys.stderr)
        return 1
