"""Command-line interface for Phase 03: one person's messages."""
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
from .collector import collect_target
from .config import ENV_FILE, MAX_HISTORY_PAGE_SIZE, TOKEN_FILE, Settings, load_token
from .input_loader import InputFileError, load_phase2_json
from .logging_setup import configure_logging
from .service import (
    CollectionError,
    diagnose_search,
    ensure_group_handle,
    normalize_username,
    resolve_target,
)
from .storage import target_json_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="collection",
        description="Collect one person's public messages from their mutual groups.",
    )
    parser.add_argument("target", nargs="?", help="Bale username, for example @sample_user_01")
    parser.add_argument("--input", help="Phase 02 common_groups.json; defaults to INPUT_FILE")
    parser.add_argument(
        "--group", action="append", default=[],
        help="Restrict to a group id (repeatable). Default: every mutual group",
    )
    parser.add_argument("--method", choices=("search", "history"), help="Collection strategy")
    parser.add_argument("--page-size", type=int, help="Messages per request")
    parser.add_argument(
        "--max-pages", type=int,
        help="Page cap per group; 0 means no cap (crawl the whole visible history)",
    )
    parser.add_argument("--max-messages", type=int, help="Safety cap on messages per group")
    parser.add_argument(
        "--from-date",
        help="Start scanning at this UTC date (YYYY-MM-DD); newer messages are skipped",
    )
    parser.add_argument(
        "--since-date",
        help="Stop scanning at this UTC date (YYYY-MM-DD); older messages are ignored",
    )
    parser.add_argument(
        "--empty-page-limit",
        type=int,
        help="Stop a group after this many consecutive pages without new messages (0 = never)",
    )
    parser.add_argument("--timeout", type=float, help="RPC timeout in seconds")
    parser.add_argument("--login", action="store_true", help="Sign in to the Phase 3 Bale account")
    parser.add_argument("--phone", help="International phone number for sign-in")
    parser.add_argument("--no-save", action="store_true", help="Keep the login token in memory only")
    parser.add_argument("--reset-checkpoint", action="store_true", help="Start over and replace the checkpoint")
    parser.add_argument("--list-groups", action="store_true", help="Only list the target's mutual groups")
    parser.add_argument(
        "--search-diagnostics", action="store_true",
        help="Probe Bale sender/group search filters and print counts only (requires one --group)",
    )
    parser.add_argument(
        "--probe-text",
        help="Optional known word/phrase to compare text-assisted search filters during diagnostics",
    )
    parser.add_argument("--json-out", help="Write the target JSON to this path")
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging")
    return parser


def _parse_since_date(value: str) -> int:
    try:
        moment = datetime.strptime(value.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise CollectionError("--since-date must be a YYYY-MM-DD date.") from exc
    return int(moment.timestamp() * 1000)


def _apply_overrides(settings: Settings, args: argparse.Namespace) -> Settings:
    if args.page_size is not None and not 1 <= args.page_size <= 500:
        raise CollectionError("--page-size must be between 1 and 500.")
    if args.max_pages is not None and args.max_pages < 0:
        raise CollectionError("--max-pages must be zero (no cap) or positive.")
    if args.max_messages is not None and args.max_messages < 0:
        raise CollectionError("--max-messages must be zero or positive.")
    if args.timeout is not None and args.timeout <= 0:
        raise CollectionError("--timeout must be greater than zero.")
    if args.since_date is not None and not args.since_date.strip():
        raise CollectionError("--since-date must be a YYYY-MM-DD date.")
    if args.from_date is not None and not args.from_date.strip():
        raise CollectionError("--from-date must be a YYYY-MM-DD date.")
    if args.empty_page_limit is not None and args.empty_page_limit < 0:
        raise CollectionError("--empty-page-limit must be zero or positive.")

    changes: dict[str, Any] = {}
    if args.method:
        changes["method"] = args.method
    if args.page_size is not None:
        # Keep compatibility with existing invocations while honoring Bale's
        # documented/observed LoadHistory response cap.
        changes["page_size"] = min(args.page_size, MAX_HISTORY_PAGE_SIZE)
    if args.max_pages is not None:
        changes["max_pages"] = args.max_pages
    if args.max_messages is not None:
        changes["max_messages"] = args.max_messages
    if args.timeout is not None:
        changes["rpc_timeout"] = args.timeout
    if args.from_date is not None:
        changes["from_date"] = _parse_since_date(args.from_date)
    if args.since_date is not None:
        changes["since_date"] = _parse_since_date(args.since_date)
    if args.empty_page_limit is not None:
        changes["empty_page_limit"] = args.empty_page_limit
    updated = replace(settings, **changes) if changes else settings
    if updated.from_date and updated.since_date and updated.from_date <= updated.since_date:
        raise CollectionError("--from-date must be newer than --since-date.")
    return updated


async def _run_collection(
    *,
    input_path: Path,
    checkpoint_path: Path,
    output_path: Path,
    token: str,
    settings: Settings,
    logger: Any,
    target: str,
    reset_checkpoint: bool,
) -> tuple[dict[str, Any], Path]:
    source = load_phase2_json(input_path)
    with CheckpointLock(checkpoint_path):
        checkpoint = Checkpoint.open(
            checkpoint_path, source, target,
            resume=settings.resume and not reset_checkpoint,
        )
        logger.info(
            "Checkpoint ready; resume=%s groups=%d summary=%s",
            settings.resume and not reset_checkpoint,
            len(checkpoint.groups(target)),
            checkpoint.summary(target),
        )
        from bale import BaleClient

        client = BaleClient(token)
        try:
            logger.info("Connecting to Bale for collection")
            await client.connect()
            logger.info("Bale connection established")
            summary = await collect_target(
                client, checkpoint, logger, settings, target, output_path=output_path,
            )
        finally:
            await client.close()
    return summary, output_path


async def _run_search_diagnostics(
    *, token: str, target: str, group: Any, timeout: float, logger: Any,
    probe_text: str | None = None,
) -> list[dict[str, int | str | bool]]:
    """Probe read-only search variants without writing messages or checkpoints."""
    from bale import BaleClient

    client = BaleClient(token)
    try:
        logger.info("Connecting to Bale for search diagnostics")
        await client.connect()
        resolved = await resolve_target(
            client, target, timeout=timeout, group_hints=[int(group.group_id)],
        )
        handle = await ensure_group_handle(
            client, int(group.group_id), int(group.access_hash or 0), timeout=timeout,
        )
        if handle.is_member is False:
            raise CollectionError("The account is not a member of the selected group.", "not_member")
        return await diagnose_search(
            client,
            group_id=int(group.group_id),
            group_access_hash=handle.access_hash,
            sender_uid=resolved.uid,
            probe_text=probe_text,
            timeout=timeout,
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

        settings = _apply_overrides(Settings.from_environment(), args)
        logger = configure_logging(
            settings.log_file,
            "DEBUG" if args.verbose else settings.log_level,
            settings.log_max_bytes,
            settings.log_backup_count,
        )
        run_id = uuid.uuid4().hex[:10]
        logger.info("Run started; run_id=%s", run_id)

        if args.login:
            token = login(args.phone, save=not args.no_save)
            logger.info("Independent Bale login completed; token_saved=%s", not args.no_save)
            if not args.target:
                print(
                    "Login successful. Token saved for this phase."
                    if not args.no_save else
                    "Login successful. Token was not saved."
                )
                return 0

        if not args.target:
            raise CollectionError("A target username is required, or use --login.")

        input_path = Path(args.input).expanduser() if args.input else settings.input_file
        source = load_phase2_json(input_path)
        target = normalize_username(args.target)
        if not source.has_user(target):
            raise InputFileError(
                "Target was not found in the Phase 02 export. "
                "Add it to Phase 02 and run that phase first."
            )
        groups = source.groups_for(target)
        if args.group:
            wanted = {int(value) for value in args.group}
            groups = [group for group in groups if group.group_id in wanted]
            if not groups:
                raise InputFileError("None of the requested group ids belong to this target.")
            source = source.restrict_to(wanted)

        print(f"Target: @{target}")
        print(f"Mutual groups: {len(groups)}")
        for index, group in enumerate(groups, 1):
            suffix = " (not a member)" if group.is_member is False else ""
            print(f"{index}. {group.label}  id={group.group_id}{suffix}")
        if args.list_groups:
            return 0

        if args.search_diagnostics:
            if len(groups) != 1:
                raise CollectionError("--search-diagnostics requires exactly one --group.")
            token = token or load_token()
            if not token:
                raise CollectionError("Phase 3 token not found. Run: python -m collection --login")
            rows = asyncio.run(_run_search_diagnostics(
                token=token,
                target=target,
                group=groups[0],
                timeout=settings.rpc_timeout,
                logger=logger,
                probe_text=args.probe_text,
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
        output_path = (
            Path(args.json_out).expanduser().resolve()
            if args.json_out else target_json_path(settings.output_dir, target)
        )
        protected = {
            ENV_FILE.resolve(),
            TOKEN_FILE.resolve(),
            settings.log_file.resolve(),
            input_path.resolve(),
        }
        for label, path in (("checkpoint", checkpoint_path), ("output", output_path)):
            if path in protected:
                raise CollectionError(
                    f"The {label} path must not overwrite the input, environment, token or log file."
                )

        token = token or load_token()
        if not token:
            raise CollectionError("Phase 3 token not found. Run: python -m collection --login")

        summary, output_path = asyncio.run(_run_collection(
            input_path=input_path,
            checkpoint_path=checkpoint_path,
            output_path=output_path,
            token=token,
            settings=settings,
            logger=logger,
            target=target,
            reset_checkpoint=args.reset_checkpoint,
        ))

        print("Collection summary:")
        print(f"  groups:     {summary['groups']}")
        print(f"  successful: {summary['success']}")
        print(f"  failed:     {summary['failed']}")
        print(f"  pending:    {summary['pending']}")
        print(f"  truncated:  {summary['truncated']}")
        print(f"  messages:   {summary['messages']}")
        print(f"Output: {output_path}")
        print(f"Checkpoint: {checkpoint_path}")
        if summary["failed"] or summary["pending"] or summary["truncated"]:
            logger.warning("Collection incomplete; rerun to resume or widen the date window")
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
